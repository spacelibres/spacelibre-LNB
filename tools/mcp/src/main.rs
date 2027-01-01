//! Read-only, line-delimited MCP. No hardware, network, file writes or credentials.
#![forbid(unsafe_code)]
use serde_json::{json, Value};
use spacelibre_lnb::{attenuation_code, locked, Channel, IF_MHZ, VERSION};
use std::io::{self, BufRead, Write};

#[path = "../../model/src/budget.rs"]
mod model;

#[path = "../../iq/src/analysis.rs"]
mod analysis;

mod ifd;
mod ifd_key;
mod ifd_routes;
mod ifd_stencil;
#[path = "../../sdr/src/profile.rs"]
mod profile;
#[path = "../../sdr/src/ddc.rs"]
mod ddc;
mod sdr;
mod ifd_session;
mod ifd_aux;
mod ifd_multiband;
mod receiver;
mod section;
mod thermal;
mod v2;

const PROTOCOL: &str = "2025-06-18";
const TOOLS: [(&str, &str, &str, u8, u8); 10] = [
    ("lnb_v2", "LNB V2 candidate clock and RF plan. Design only, no register writes or hardware", "slot", 1, 8),
    ("lnb_ifd", "IFD plan by LNB revision V1 (legacy default) or V2. No hardware", "slot", 1, 8),
    ("lnb_channel", "Calculate ADMV4640 tuning writes, 25 MHz PFD; no hardware IO", "slot", 1, 8),
    ("lnb_attenuation", "Encode integer attenuation in dB for 0x300", "db", 0, 31),
    ("lnb_lock", "Decode supplied 0x24D status byte; no device read", "status", 0, 255),
    ("lnb_budget", "Design estimates only: loss 0.2/0.4/0.7 dB, each with 21 then 27 dB IC gain", "scenario", 1, 6),
    ("lnb_iq", "Verified CH4/CH6 recording, candidate offsets and V1 simulated interference sensitivity. No hardware.", "slot", 4, 6),
    ("lnb_v1", "Local interlocks: OUT1 OUT2 reserved0 reserved0 EXT_SEL request configured lock, LSB first", "flags", 0, 255),
    ("lnb_thermal", "V1 simulated heating only. 0: copper graph, 1..7: documented power and cooling cases", "scenario", 0, 7),
    ("lnb_wav", "Pinned 1204-17-18.wav relative L+jR analysis. RF center unknown. Local read only", "recording", 1, 1),
];

fn error(id: &Value, code: i32, message: &str) -> Value {
    json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":message}})
}

fn call(params: &Value) -> Option<Value> {
    let name = params["name"].as_str()?;
    if name == "lnb_ifd_multiband" {
        return calculated(ifd_multiband::check(&params["arguments"])?);
    }
    if name == "lnb_ifd_aux" {
        return calculated(ifd_aux::check(&params["arguments"])?);
    }
    if name == "lnb_ifd_session" {
        return calculated(ifd_session::check(&params["arguments"])?);
    }
    if name == "lnb_ifd_boot" {
        let input = params.get("arguments")?.as_object()?;
        if input.len() != 1 { return None; }
        let steps = input.get("steps")?.as_array()?;
        if !(1..=256).contains(&steps.len()) { return None; }
        let mut phase = 0;
        let mut trace = Vec::with_capacity(steps.len());
        for value in steps {
            let word = u16::try_from(value.as_u64()?).ok()?;
            let action = spacelibre_lnb::ifd_boot::transition(phase, word)?;
            phase = (action & 7) as u8;
            trace.push(action);
        }
        return calculated(json!({"trace":trace,"hardware_run":false,
            "stream_authorized":false,"manufacturing_released":false}));
    }
    if name == "lnb_sdr" {
        return calculated(sdr::check(&params["arguments"])?);
    }
    if name == "lnb_ifd_key" {
        return calculated(ifd_key::check(&params["arguments"])?);
    }
    if name == "lnb_ifd_stencil" {
        return calculated(ifd_stencil::check(&params["arguments"])?);
    }
    if name == "lnb_ifd_routes" {
        return calculated(ifd_routes::check(&params["arguments"])?);
    }
    if name == "lnb_receiver" {
        return calculated(receiver::trace(&params["arguments"])?);
    }
    if name == "lnb_continuity" {
        use spacelibre_lnb::continuity::{Block, LockGate, State, Tracker};
        let args = &params["arguments"];
        let rows = args["blocks"].as_array()?;
        if args.as_object()?.len() != 1 || !(1..=128).contains(&rows.len()) {
            return None;
        }
        let mut gate = LockGate::default();
        let mut tracker = Tracker::default();
        let mut trace = Vec::new();
        for row in rows {
            let [first, count, time, epoch, status, flags, phase, advance, bound] =
                row.as_array()?.as_slice()
            else {
                return None;
            };
            let epoch = epoch.as_u64()?;
            let flags = flags.as_u64()?;
            let count = u32::try_from(count.as_u64()?).ok()?;
            if flags > 15 || count == 0 {
                return None;
            }
            let status = if status.is_null() {
                None
            } else {
                Some(u8::try_from(status.as_u64()?).ok()?)
            };
            let ok = gate.observe(
                epoch,
                status,
                flags & 1 != 0,
                flags & 2 != 0,
                flags & 4 != 0,
            );
            let state = tracker.push(
                Block {
                    first: first.as_u64()?,
                    count,
                    time: time.as_u64()?,
                    epoch,
                    phase: phase.as_i64()?,
                    predicted_advance: advance.as_i64()?,
                    bound: u32::try_from(bound.as_u64()?).ok()?,
                },
                ok,
                flags & 8 != 0,
            );
            let slip = if let State::Slip(k) = state {
                Some(k)
            } else {
                None
            };
            let label = if slip.is_some() {
                "Slip".to_string()
            } else {
                format!("{state:?}")
            };
            trace.push(
                json!({"lock_qualified":ok,"state":label,"candidate_cycles":slip,
                "join_previous":state == State::Track}),
            );
        }
        return calculated(json!({"trace":trace,"hardware_run":false}));
    }
    if name == "lnb_section" {
        return calculated(section::section(&params["arguments"])?);
    }
    let index = TOOLS.iter().position(|t| t.0 == name)?;
    let (_, _, key, min, max) = TOOLS[index];
    let args = params["arguments"].as_object()?;
    let n = u8::try_from(args.get(key)?.as_u64()?).ok()?;
    let revision = args.get("lnb_revision").filter(|_| name == "lnb_ifd");
    if args.len() != 1 + usize::from(revision.is_some()) || !(min..=max).contains(&n) {
        return None;
    }
    let result = match name {
        "lnb_v2" => v2::plan(n)?,
        "lnb_ifd" => ifd::plan(n, revision)?,
        "lnb_thermal" => thermal::load(n)?,
        "lnb_wav" => analysis::wav::load().ok()?.meta,
        "lnb_v1" => {
            let s = spacelibre_lnb::v1::interlock(n);
            json!({"rf_req":s.rf_req,"mcu_on":s.mcu_on,"mcu_mute":s.mcu_mute})
        }
        "lnb_iq" if n != 5 => {
            let Ok(a) = analysis::load(n) else {
                return Some(
                    json!({"content":[{"type":"text","text":"Local data missing or validation failed"}],"isError":true}),
                );
            };
            let data = json!({"kind":"derived","version":VERSION,"result":a.meta,
                "offset_columns":["time_s","peak_offset_Hz","reciprocal_duration_Hz"],
                "offsets":a.track,"fft_bins":a.spectrum.len(),"waterfall_pixels":a.image.len(),
                "simulation_columns":["start_s","injected_Hz","estimated_Hz"],"simulation":a.injected});
            return Some(
                json!({"content":[{"type":"text","text":data.to_string()}],"isError":false}),
            );
        }
        "lnb_channel" => {
            let c = Channel::new(n)?;
            json!({"slot":n,"rf_mid_MHz":c.midpoint_mhz(),"lo_MHz":c.lo_mhz(),
                   "if_MHz":IF_MHZ,"divider":c.divider(),
                   "cold_init":spacelibre_lnb::COLD_INIT,"after_cold_init":spacelibre_lnb::V1_INITIAL_DSA,
                   "before_tuning":spacelibre_lnb::continuity::LOCK_SETUP,"writes":c.tuning_writes()})
        }
        "lnb_attenuation" => json!({"db":n,"code":attenuation_code(n)?}),
        "lnb_lock" => json!({"status":n,"locked":locked(n)}),
        "lnb_budget" => {
            let (loss, g, gain, nf, output) = model::cases().nth(usize::from(n - 1))?;
            json!({"scenario":n,"input_loss_dB":loss,"ic_gain_dB":g,"gain_dB":gain,
                   "nf_dB":nf,"noise_240MHz_dBm":output})
        }
        _ => return None,
    };
    calculated(result)
}

fn calculated(result: Value) -> Option<Value> {
    let data = json!({"kind":"calculated","version":VERSION,"result":result});
    Some(json!({"content":[{"type":"text","text":data.to_string()}],"isError":false}))
}

fn handle(line: &str, phase: &mut u8) -> Option<Value> {
    let Ok(req) = serde_json::from_str::<Value>(line) else {
        return Some(error(&Value::Null, -32700, "Parse error"));
    };
    let id = &req["id"];
    if req["jsonrpc"] != "2.0"
        || !req["method"].is_string()
        || (req.get("id").is_some() && !id.is_string() && !id.is_i64() && !id.is_u64())
    {
        return Some(error(&Value::Null, -32600, "Invalid request"));
    }
    let method = req["method"].as_str()?;
    if id.is_null() {
        if method == "notifications/initialized" && *phase == 1 {
            *phase = 2;
        }
        return None;
    }
    let p = &req["params"];
    let result = match method {
        "initialize" if *phase == 0 && p["protocolVersion"].is_string() => {
            *phase = 1;
            json!({"protocolVersion":PROTOCOL,"capabilities":{"tools":{}},
                   "serverInfo":{"name":"spacelibre-lnb","version":VERSION}})
        }
        "ping" => json!({}),
        _ if *phase != 2 => return Some(error(id, -32002, "Initialize first")),
        "tools/list" => {
            let mut tools: Vec<_> = TOOLS.iter().map(|&(name,description,key,min,max)| {
                let schema = if name == "lnb_iq" { json!({"type":"integer","enum":[4,6]}) }
                    else { json!({"type":"integer","minimum":min,"maximum":max}) };
                let mut properties = json!({(key):schema});
                if name == "lnb_ifd" {
                    properties["lnb_revision"] = json!({"type":"string","enum":["V1","V2"],"default":"V1"});
                }
                json!({
                "name":name, "description":description,"annotations":{"readOnlyHint":true},
                "inputSchema":{"type":"object","required":[key],"additionalProperties":false,
                    "properties":properties}
            })}).collect();
            let cap = json!({"type":"integer","minimum":1,"maximum":10000000});
            tools.push(json!({"name":"lnb_section","annotations":{"readOnlyHint":true},
                "description":"Quasi-TEM impedance from vacuum and loaded full capacitance per metre (fF/m)",
                "inputSchema":{"type":"object","additionalProperties":false,
                    "required":["vacuum_ff_m","loaded_ff_m"],
                    "properties":{"vacuum_ff_m":cap,"loaded_ff_m":cap}}}));
            tools.push(json!({"name":"lnb_continuity","annotations":{"readOnlyHint":true},
                "description":"V1 offline [first,count,time in sample ticks,epoch,status_24d or null,flags 1 mux/2 setup/4 uninterrupted/8 phase valid,unwrapped phase,predicted advance,error bound]. Phase units microcycles. Never edits IQ.",
                "inputSchema":{"type":"object","additionalProperties":false,"required":["blocks"],
                "properties":{"blocks":{"type":"array","minItems":1,"maxItems":128,
                    "items":{"type":"array","minItems":9,"maxItems":9,"items":{"type":["integer","null"]}}}}}}));
            tools.push(sdr::schema());
            tools.push(ifd_key::schema());
            tools.push(ifd_stencil::schema());
            tools.push(ifd_routes::schema());
            tools.push(receiver::schema());
            tools.push(json!({"name":"lnb_ifd_boot","annotations":{"readOnlyHint":true},
                "description":"Replay ADI power, QSPI, PLL, JESD and PCIe interlocks. Offline only. See docs/verification.md.",
                "inputSchema":{"type":"object","additionalProperties":false,"required":["steps"],
                    "properties":{"steps":{"type":"array","minItems":1,"maxItems":256,
                        "items":{"type":"integer","minimum":0,"maximum":511}}}}}));
            tools.push(ifd_session::schema());
            tools.push(ifd_aux::schema());
            tools.push(ifd_multiband::schema());
            json!({"tools":tools})
        }
        "tools/call" => match call(p) {
            Some(result) => result,
            None => return Some(error(id, -32602, "Invalid tool or arguments")),
        },
        _ => return Some(error(id, -32601, "Method not found")),
    };
    Some(json!({"jsonrpc":"2.0","id":id,"result":result}))
}

fn main() -> io::Result<()> {
    let mut phase = 0;
    let mut stdout = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        if let Some(reply) = handle(&line?, &mut phase) {
            writeln!(stdout, "{reply}")?;
            stdout.flush()?;
        }
    }
    Ok(())
}
