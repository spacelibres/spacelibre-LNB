//! Deterministic register double for supervisor tests. No access to physical I/O.
use serde_json::{json, Value};
use spacelibre_lnb::clock::{Counter, Snapshot};
use spacelibre_lnb::continuity::{Block, State};
use spacelibre_lnb::receiver::{Board, Command, Inputs, Limits, Receiver, Registers};
use std::collections::BTreeMap;

pub fn schema() -> Value {
    json!({"name":"lnb_receiver","annotations":{"readOnlyHint":true},
    "description":"Simulate A4, no hardware. limits_us: startup,lock,settle,max_gap. Steps: time_us,op,slot,reserved,flags,24D?,sync_epoch?,fault_code?. clocks: same-length rows of 9 registers and sticky fault, or null. tim2: [wrap_before,CNT,wrap_after,pending_or_lost] per step. Missing evidence inhibits RF. See docs/receiver.md.",
    "inputSchema":{"type":"object","additionalProperties":false,"required":["limits_us","steps"],
        "properties":{"last_epoch":{"type":"integer","minimum":0},"limits_us":{"type":"array","minItems":4,"maxItems":4,"items":{"type":"integer","minimum":1}},
        "tim2":{"type":"array","minItems":1,"maxItems":128,
              "items":{"type":["array","null"],"minItems":4,"maxItems":4,"items":{"type":"integer","minimum":0,"maximum":4294967295u64}}},
        "clocks":{"type":"array","minItems":1,"maxItems":128,
              "items":{"type":["array","null"],"minItems":10,"maxItems":10,"items":{"type":"integer","minimum":0,"maximum":4294967295u64}}},
        "blocks":{"type":"array","minItems":1,"maxItems":128,
              "items":{"type":["array","null"],"minItems":8,"maxItems":8,"items":{"type":"integer"}}},
        "steps":{"type":"array","minItems":1,"maxItems":128,
        "items":{"type":"array","minItems":8,"maxItems":8,"items":{"type":["integer","null"],"minimum":0}}}}}})
}

#[derive(Default)]
struct Model {
    actions: Vec<Value>,
    map: BTreeMap<u16, u8>,
    writes: Vec<(u16, u8)>,
    reads: Vec<(u16, Option<u8>)>,
    inject: Option<u16>,
    status: Option<u8>,
}

impl Board for Model {
    fn permit_samples(&mut self, x: bool) {
        self.actions.push(json!(["allow", x]))
    }
    fn local_mute(&mut self, x: bool) {
        self.actions.push(json!(["mute", x]))
    }
    fn local_rx_on(&mut self, x: bool) {
        self.actions.push(json!(["rx", x]))
    }
    fn clock_open_drain(&mut self, x: bool) {
        self.actions.push(json!(["pull_low", x]))
    }
    fn request_power(&mut self, x: bool) {
        self.actions.push(json!(["power", x]))
    }
    fn arm_capture(&mut self, e: u64) {
        self.actions.push(json!(["arm", e]))
    }
}

impl Registers for Model {
    fn write(&mut self, a: u16, d: u8) -> bool {
        self.writes.push((a, d));
        if self.inject == Some(a | 0x800) {
            return false;
        }
        if (a, d) == (0, 0x99) {
            self.map = BTreeMap::from([
                (4, 0x40),
                (5, 0x46),
                (0x100, 0xdf),
                (0x101, 0xbf),
                (0x102, 0xff),
                (0x20b, 0x01),
                (0x214, 0x48),
                (0x22e, 0x0e),
            ]);
        }
        self.map.insert(a, d);
        true
    }

    fn read(&mut self, a: u16) -> Option<u8> {
        let value = if self.inject == Some(a | 0x1000) {
            None
        } else if a == 0x24d {
            self.status
        } else {
            self.map.get(&a).copied()
        };
        let result = value.map(|x| x ^ u8::from(self.inject == Some(a)));
        self.reads.push((a, result));
        result
    }
}

fn optional<T: TryFrom<u64>>(v: &Value) -> Option<Option<T>> {
    if v.is_null() {
        Some(None)
    } else {
        Some(Some(v.as_u64()?.try_into().ok()?))
    }
}

pub fn trace(args: &Value) -> Option<Value> {
    let [start, lock, settle, gap] = args["limits_us"].as_array()?.as_slice() else {
        return None;
    };
    let rows = args["steps"].as_array()?;
    let blocks = match args.get("blocks") {
        Some(b) if b.as_array()?.len() == rows.len() => Some(b.as_array()?),
        None => None,
        _ => return None,
    };
    let timer = match args.get("tim2") {
        Some(c) if c.as_array()?.len() == rows.len() => Some(c.as_array()?),
        None => None,
        _ => return None,
    };
    let clocks = match args.get("clocks") {
        Some(c) if c.as_array()?.len() == rows.len() => Some(c.as_array()?),
        None => None,
        _ => return None,
    };
    let last = args.get("last_epoch");
    let last_epoch = match last {
        None => 0,
        Some(v) => v.as_u64()?,
    };
    if args.as_object()?.len()
        != 2 + usize::from(timer.is_some())
            + usize::from(clocks.is_some())
            + usize::from(blocks.is_some())
            + usize::from(last.is_some())
        || !(1..=128).contains(&rows.len())
    {
        return None;
    }
    let limit = |v: &Value| v.as_u64().filter(|&x| x > 0);
    let mut rx = Receiver::resume(
        Limits {
            startup_us: limit(start)?,
            lock_us: limit(lock)?,
            settle_us: limit(settle)?,
            max_poll_gap_us: limit(gap)?,
        },
        last_epoch,
    );
    let mut bus = Model::default();
    let mut trace = Vec::new();
    for (index, step) in rows.iter().enumerate() {
        let [time, op, slot, reserved, flags, status, sync, inject] = step.as_array()?.as_slice()
        else {
            return None;
        };
        let byte = |v: &Value| u8::try_from(v.as_u64()?).ok();
        let frame = [1, byte(op)?, byte(slot)?, byte(reserved)?];
        Command::parse(&frame)?;
        let f = flags.as_u64().filter(|&v| v < 16384)?;
        let bit = |b: u32| f & (1u64 << b) != 0;
        let clock = match clocks.map(|c| &c[index]) {
            None | Some(Value::Null) => None,
            Some(row) => {
                let fields = row.as_array()?;
                if fields.len() != 10 {
                    return None;
                }
                let mut registers = [0u32; 9];
                for (r, value) in registers.iter_mut().zip(fields) {
                    *r = value.as_u64()?.try_into().ok()?;
                }
                Some(Snapshot {
                    registers,
                    interrupted: fields[9].as_u64().filter(|&x| x <= 1)? == 1,
                })
            }
        };
        let counter = match timer.map(|c| &c[index]) {
            None | Some(Value::Null) => None,
            Some(r) => {
                let [a, b, c, d] = r.as_array()?.as_slice() else {
                    return None;
                };
                Some(Counter {
                    before: a.as_u64()?.try_into().ok()?,
                    cnt: b.as_u64()?.try_into().ok()?,
                    after: c.as_u64()?.try_into().ok()?,
                    pending_or_lost: d.as_u64().filter(|x| *x <= 1)? == 1,
                })
            }
        };
        let input = Inputs {
            counter,
            clock,
            now_us: time.as_u64()?,
            cc_out1: bit(0),
            cc_out2: bit(1),
            cc_valid: bit(2),
            external: bit(3),
            rails_valid: bit(4),
            reference_valid: bit(5),
            on_applied: bit(6),
            mux_high: bit(7),
            lost_edge: bit(8),
            missed: bit(9),
            if_settled: bit(10),
            adc_locked: bit(11),
            fault: bit(12),
            ref_in_valid: bit(13),
            sync_epoch: optional(sync)?,
        };
        bus.inject = optional(inject)?;
        if bus.inject.is_some_and(|n| n >= 0x1800) {
            return None;
        }
        bus.status = optional(status)?;
        bus.reads.clear();
        bus.writes.clear();
        bus.actions.clear();
        let o = rx.service(&frame, input, &mut bus);
        let block = match blocks.map(|b| &b[index]) {
            None | Some(Value::Null) => Value::Null,
            Some(row) => {
                let [first, count, time, epoch, phase, advance, bound, valid] =
                    row.as_array()?.as_slice()
                else {
                    return None;
                };
                let b = Block {
                    first: first.as_u64()?,
                    count: count.as_u64()?.try_into().ok()?,
                    time: time.as_u64()?,
                    epoch: epoch.as_u64()?,
                    phase: phase.as_i64()?,
                    predicted_advance: advance.as_i64()?,
                    bound: bound.as_u64()?.try_into().ok()?,
                };
                let state = rx.check_block(b, valid.as_u64().filter(|&x| x <= 1)? == 1);
                let cycles = if let State::Slip(n) = state {
                    Some(n)
                } else {
                    None
                };
                json!({"state":if cycles.is_some(){"Slip".to_string()}else{format!("{state:?}")},
                    "candidate_cycles":cycles,"join_previous":state==State::Track})
            }
        };
        trace.push(json!({"tim2_ticks":counter.and_then(Counter::ticks),"mcu_clock_valid":clock.map(Snapshot::valid),"block":block,"phase":format!("{:?}",o.phase),"reason":format!("{:?}",o.reason),
            "epoch":o.epoch,"rf_req":o.rf_req,"on":o.rx_on,"mute":o.mute,"reference_feed":o.reference_feed,"j4_valid":o.j4_valid,
            "accept":o.accept_samples,"status":o.status(),"actions":bus.actions,"reads":bus.reads,"writes":bus.writes}));
    }
    Some(json!({"trace":trace,"hardware_run":false,"model":"register_double"}))
}
