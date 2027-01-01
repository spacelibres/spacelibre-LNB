//! Offline RF selector and AD9699 register fields, no SPI or MMIO.
use serde_json::{json, Value};
use spacelibre_lnb::ifd_adc as adc;
use spacelibre_lnb::ifd_adi::ADC_HZ;
use spacelibre_lnb::ifd_clock::{self as u5, termination_grid, Op, Plan, Sample, DEADLINE_US};
use spacelibre_lnb::ifd_entry::{
    charge_upper_us, damped_upper_uv, surge_upper_uv, Window, LIMIT_MA, LOAD_CEILING_MA, RECOVERY_MV,
    REGULATOR_MAX_MV, SERIES_MOHM, SETI_OHM, SLOT_MAX_MV, TIMER_PF, TIMER_US, TRIP_MV,
};
use spacelibre_lnb::ifd_multiband::{bank, Source};
use spacelibre_lnb::ifd_transport::{Block, Layout};
use spacelibre_lnb::sdr::{HEADER, RECORD};

fn bytes<const N: usize>(v: &Value) -> Option<[u8; N]> {
    let values = v.as_array()?;
    if values.len() != N {
        return None;
    }
    let mut result = [0; N];
    for (d, x) in result.iter_mut().zip(values) {
        *d = u8::try_from(x.as_u64()?).ok()?;
    }
    Some(result)
}

fn sample(v: &Value) -> Option<Sample> {
    let [start, end, op, address, byte] = v.as_array()?.as_slice() else {
        return None;
    };
    let addr = || u16::try_from(address.as_u64()?).ok().filter(|a| *a < 8192);
    Some(Sample {
        start_us: start.as_u64()?,
        end_us: end.as_u64()?,
        action: match op.as_str()? {
            "cold_write" => Op::ColdWrite(addr()?),
            "read" => Op::Read(addr()?),
            "program_read" => Op::Program(addr()?),
            "pins" if address.is_null() => Op::Pins,
            "sleep" if address.is_null() => Op::Sleep,
            _ => return None,
        },
        byte: u8::try_from(byte.as_u64()?).ok()?,
    })
}

fn ramp(trace: Option<&Value>) -> Option<Value> {
    let mut ok = None;
    let mut failed = None;
    let mut release = None;
    if let Some(trace) = trace {
        let rows = trace.as_array()?;
        if !(1..=256).contains(&rows.len()) {
            return None;
        }
        let mut intervals = Vec::with_capacity(rows.len());
        for row in rows {
            let [time, flags, low, high, clk_low, clk_high] = row.as_array()?.as_slice() else {
                return None;
            };
            intervals.push(u5::Interval {
                elapsed_us: time.as_u64()?,
                flags: u8::try_from(flags.as_u64()?).ok()?,
                min_uv: [
                    u32::try_from(low.as_u64()?).ok()?,
                    u32::try_from(clk_low.as_u64()?).ok()?,
                ],
                max_uv: [
                    u32::try_from(high.as_u64()?).ok()?,
                    u32::try_from(clk_high.as_u64()?).ok()?,
                ],
            });
        }
        failed = u5::qualify(&intervals).err();
        ok = Some(failed.is_none());
        if failed.is_none() {
            release = Some(intervals.last()?.elapsed_us);
        }
    }
    Some(
        json!({"trace_ok":ok,"first_failed_index":failed,"proposed_release_us":release,
          "pg_hold_us":u5::PG_HOLD_US,"stable_us":u5::STABLE_US,"deadline_us":u5::RAMP_LIMIT_US,
          "u5_all_functions_pin_max_ma":u5::MAX_MA,
          "u5_sum_of_separate_maxima_ma":u5::MAX_MA.iter().sum::<u16>(),
          "u19_vco_pin_max_ma":u5::MAX_MA[0],"u8_ch3_other_pin_sum_ma":u5::OTHER_MAX_MA,
          "u8_ch3_nameplate_ma":u5::CH3_NAMEPLATE_MA,"u8_ch3_subtotal_ua":u5::CH3_SUBTOTAL_UA,
          "u8_ch3_total_max_ma":null,"ramp_format":2,
          "u19_rated_ma":u5::OUTPUT_MA,"four_output_worst_case_ma":null,
          "hardware_reset_released":false}),
    )
}

fn clock(plan: &Plan, trace: Option<&Value>) -> Option<Value> {
    let mut rows = Vec::new();
    let mut timing = Vec::new();
    plan.walk(|step| {
        let (op, addr) = match step.op {
            Op::ColdWrite(a) => ("cold_write", Some(a)),
            Op::Program(a) => ("program_read", Some(a)),
            Op::Read(a) => ("read", Some(a)),
            Op::Pins => ("pins", None),
            Op::Sleep => ("sleep", None),
        };
        rows.push(json!([op, addr, step.mask, step.value, step.delay_us]));
        timing.push([step.min_duration_us(), step.latest_us]);
        Ok::<(), ()>(())
    })
    .ok()?;
    let mut accepted = None;
    let mut failed_index = None;
    if let Some(trace) = trace {
        let data = trace.as_array()?;
        if data.len() != rows.len() {
            return None;
        }
        let observations: Vec<_> = data.iter().map(sample).collect::<Option<_>>()?;
        let mut prev = 0;
        let mut it = observations.into_iter().enumerate();
        accepted = Some(
            plan.walk(|step| {
                let (i, s) = it.next().ok_or(())?;
                let end = s.end_us;
                if !step.accepts(s, prev) {
                    failed_index = Some(i);
                    return Err(());
                }
                prev = end;
                Ok(())
            })
            .is_ok(),
        );
    }
    Some(json!({"steps":rows, "timing_us":timing, "trace_format":4,
        "pll1_requested":false,
        "sleep_feedback_on_fpga":false, "wake_guard_us":20,
        "deadline_us":DEADLINE_US, "trace_ok":accepted,
        "first_failed_index":failed_index, "expansion_enabled":false,
        "sysref":"continuous_lvds","power_verified":false,"termination_verified":false,
        "adc_rx":{"SR_ADC":"R102","SYNCB":"R103","side":"bottom","nominal_ohm":100,
        "typical_input_ohm":18000,"resistive_gamma_grid":termination_grid()}}))
}

fn adc_sample(v: &Value) -> Option<adc::Sample> {
    let [start, end, direction, address, byte] = v.as_array()?.as_slice() else {
        return None;
    };
    let access = match direction.as_str()? {
        "w" => adc::Access::Write,
        "r" => adc::Access::Read,
        _ => return None,
    };
    let address = u16::try_from(address.as_u64()?).ok()?;
    if address > 0x1fff {
        return None;
    }
    Some(adc::Sample {
        start_us: start.as_u64()?,
        end_us: end.as_u64()?,
        access,
        address,
        byte: u8::try_from(byte.as_u64()?).ok()?,
    })
}

fn converter(plan: adc::Plan, args: &Value, clock: &Value) -> Option<Value> {
    let mut steps = Vec::new();
    plan.walk(|step| {
        let op = match step.access {
            adc::Access::Write => "w",
            adc::Access::Read => "r",
        };
        steps.push(match step.rule {
            adc::Rule::Bits(m, v) => json!([op, step.address, m, v, step.wait_us]),
            adc::Rule::Window => json!([op, step.address, null, "table35", step.wait_us]),
        });
        Ok::<(), ()>(())
    })
    .ok()?;
    let mut bus = None;
    let mut failed = None;
    if let Some(log) = args.get("adc_trace") {
        let rows = log.as_array()?;
        if !(1..=256).contains(&rows.len()) {
            return None;
        }
        let end = sample(args.get("clock_trace")?.as_array()?.last()?)?.end_us;
        let observations = rows.iter().map(adc_sample).collect::<Option<Vec<_>>>()?;
        let result = plan.check(&observations, end);
        bus = Some(result.is_ok());
        failed = result.err();
    }
    let expected = plan.ilas();
    let mut ilas = None;
    let mut mismatch = None;
    if let Some(log) = args.get("ilas") {
        let [a, b] = log.as_array()?.as_slice() else {
            return None;
        };
        let received = [bytes::<14>(a)?, bytes::<14>(b)?];
        for (lane, (actual, want)) in received.iter().zip(expected).enumerate() {
            if let Some(i) = actual.iter().zip(want).position(|(&x, y)| x != y) {
                mismatch = Some([lane, i]);
                break;
            }
        }
        ilas = Some(mismatch.is_none());
    }
    let checks = [clock["trace_ok"].as_bool(), bus, ilas];
    let chain = if checks.contains(&Some(false)) {
        Some(false)
    } else if checks.contains(&None) {
        None
    } else {
        Some(true)
    };
    Some(json!({
        "steps":steps, "min_frame_us":adc::FRAME_US, "deadline_us":adc::DEADLINE_US,
        "trace_ok":bus, "first_failed_index":failed, "expected_ilas":expected,
        "ilas_ok":ilas, "first_bad_lane_octet":mismatch,
        "clock_adc_ilas_match":chain, "power_down_mask":252,
        "identity_confirmed":false,"reset_values_confirmed":false,
        "physical_sync_verified":false,"hardware_run":false
    }))
}

fn field(v: &Value) -> Option<u32> {
    u32::try_from(v.as_u64()?).ok()
}

fn slot_window(row: &Value) -> Option<Window> {
    let [low, high, peak, slew, other, held] = row.as_array()?.as_slice() else {
        return None;
    };
    Some(Window {
        min_mv: field(low)?,
        max_mv: field(high)?,
        peak_ma: field(peak)?,
        abs_slew_ma_per_us: field(slew)?,
        other_mw: field(other)?,
        dig_pg_held: held.as_bool()?,
    })
}

pub fn check(args: &Value) -> Option<Value> {
    let a = args.as_object()?;
    if a.keys().any(|k| {
        !matches!(
            k.as_str(),
            "source"
                | "centers_hz"
                | "headers"
                | "rx_word"
                | "clock_trace"
                | "adc_trace"
                | "ilas"
                | "ramp_trace"
                | "slot_window"
                | "surge_bounds"
                | "series_case"
                | "charge_case"
        )
    }) {
        return None;
    }
    let source = match a.get("source")?.as_str()? {
        "J1" => Source::Lnb,
        "J4" => Source::External,
        _ => return None,
    };
    let freqs = a.get("centers_hz")?.as_array()?;
    if !matches!(freqs.len(), 1 | 2 | 4) {
        return None;
    }
    let centers: Vec<u64> = freqs.iter().map(Value::as_u64).collect::<Option<_>>()?;
    let b = bank(source, &centers)?;
    let plan = Plan::new(&b)?;
    let mut u5 = clock(&plan, a.get("clock_trace"))?;
    u5["ramp"] = ramp(a.get("ramp_trace"))?;
    let u2 = converter(adc::Plan::new(&b)?, args, &u5)?;
    let startup_match = match (
        u5["ramp"]["trace_ok"].as_bool(),
        u2["clock_adc_ilas_match"].as_bool(),
    ) {
        (Some(false), _) | (_, Some(false)) => Some(false),
        (Some(true), Some(true)) => Some(true),
        _ => None,
    };
    let window = match a.get("slot_window") {
        Some(row) => Some(slot_window(row)?),
        None => None,
    };
    let charge = match a.get("charge_case") {
        Some(row) => {
            let [total, load, ramp] = row.as_array()?.as_slice() else {
                return None;
            };
            Some(charge_upper_us(field(total)?, field(load)?, field(ramp)?)?)
        }
        None => None,
    };
    let damped = match a.get("series_case") {
        Some(row) => {
            let [start, peak, ns, bus, local, extra] = row.as_array()?.as_slice() else {
                return None;
            };
            Some(damped_upper_uv(
                field(start)?,
                field(peak)?,
                field(ns)?,
                field(bus)?,
                field(local)?,
                field(extra)?,
            )?)
        }
        None => None,
    };
    let peak_uv = match a.get("surge_bounds") {
        Some(row) => {
            let [slew, delay, extra] = row.as_array()?.as_slice() else {
                return None;
            };
            Some(surge_upper_uv(field(slew)?, field(delay)?, field(extra)?)?)
        }
        None => None,
    };
    let slot_ok = window.map(Window::within_limits);
    let power_chain_match = match (slot_ok, startup_match) {
        (Some(false), _) | (_, Some(false)) => Some(false),
        (Some(true), Some(true)) => Some(true),
        _ => None,
    };
    let layout = Layout::new(centers.len())?;
    let mut transport = json!({"version":3,"record_bytes":RECORD,
        "frames_per_record":layout.frames(),"ticks_per_record":layout.frames()*layout.stride(),
        "dma_bytes_per_second":[ADC_HZ*RECORD as u64,layout.frames()*layout.stride()],
        "host_byte_from_rx":layout.permutation(),"headers_checked":0});
    if let Some(rx) = a.get("rx_word") {
        transport["iq_bytes"] = json!(layout.unpack(&bytes(rx)?));
    }
    if let Some(rows) = a.get("headers") {
        let rows = rows.as_array()?;
        if !(1..=8).contains(&rows.len()) {
            return None;
        }
        let mut prev = None;
        for v in rows {
            let s = Block::read(&bytes::<HEADER>(v)?).ok()?;
            if s.id.source != source
                || s.id.layout != layout
                || !s.id.centers[..layout.count()]
                    .iter()
                    .copied()
                    .map(u64::from)
                    .eq(centers.iter().copied())
                || prev.is_some_and(|p| !s.follows(p))
            {
                return None;
            }
            prev = Some(s);
        }
        let last = prev?;
        transport["headers_checked"] = json!(rows.len());
        transport["epoch"] = json!(last.id.epoch);
        transport["last_block_tick"] = json!(last.tick);
        if source == Source::Lnb {
            transport["slot"] = json!(last.id.slot);
            transport["lnb_revision"] = json!(format!("V{}", last.id.revision));
        }
    }
    let channels: Vec<Value> = centers
        .iter()
        .enumerate()
        .map(|(i, hz)| {
            let address = 0x310 + 32 * i;
            json!({"index":i,"center_hz":hz,"ftw_le":&b.words[i].to_le_bytes()[..6],
            "control_address":address,"control_low7":b.filter,"ftw_address":address+6})
        })
        .collect();
    Some(
        json!({"sel_lnb":b.source==Source::Lnb,"ddcs":channels,"slif3":transport,
        "startup_match":startup_match,
        "entry":{"switch":"MAX17613AATP+T","load_ceiling_ma":LOAD_CEILING_MA,
            "seti_ohm":SETI_OHM,"current_limit_ma":LIMIT_MA,"series_mohm":SERIES_MOHM,
            "c220_pf":TIMER_PF,"timer_us":TIMER_US,
            "charge_upper_us":charge,"charge_before_timer":charge.map(|t| t<TIMER_US[0]),
            "damped_upper_uv":damped,
            "damped_below_limit":damped.map(|p| p<u64::from(REGULATOR_MAX_MV)*1000),
            "trip_mv":TRIP_MV,"recovery_mv":RECOVERY_MV,
            "normal_margin_mv":TRIP_MV[0]-SLOT_MAX_MV,
            "regulator_margin_mv":REGULATOR_MAX_MV-TRIP_MV[1],
            "surge_upper_uv":peak_uv,
            "surge_below_limit":peak_uv.map(|p| p<u64::from(REGULATOR_MAX_MV)*1000),
            "upper_mw":window.map(Window::upper_mw),"window_ok":slot_ok,
            "power_chain_match":power_chain_match,"inrush_verified":false},
        "chip_mode_low6":b.mode,"chip_decimation_low4":b.chip_decimation,
        "ticks_per_sample":b.decimation,"iq_hz":[ADC_HZ,b.decimation],
        "jesd":{"L":2,"M":2*b.count,"F":2*b.count,"S":1,"K":32,"HD":0,"NP":16,
            "lane_bits_per_second":b.lane_rate()},
        "gt_ref_divider":b.gt_divider,"sysref_divider":plan.sysref_divider(),"clock":u5,"adc":u2,
        "payload_bytes_per_second":b.bytes_per_second(),
        "requires_new_epoch":true,"external_preselector":source==Source::External,
        "hardware_run":false,"stream_authorized":false,"manufacturing_released":false}),
    )
}

pub fn schema() -> Value {
    json!({"name":"lnb_ifd_multiband","annotations":{"readOnlyHint":true},
    "description":"Calculate AD9699 J1 or J4 plan for 1, 2 or 4 centers in Hz. Check clock, ADC transactions, two ILAS lanes, SLIF 3 headers or unpack two aligned JESD RX beats. Rates are [numerator,denominator]. No hardware or sync authorization.",
    "inputSchema":{"type":"object","additionalProperties":false,
    "required":["source","centers_hz"],"properties":{
      "charge_case":{"type":"array","minItems":3,"maxItems":3,
        "description":"U25 startup model only [C219 plus bus upper uF, peak mA linear to 5 V then flat, delay to guaranteed charge current us]. Assumes 400 mV reset, 1736 mA net supply before load. No startup or stream authorization.",
        "prefixItems":[{"type":"integer","minimum":1,"maximum":1000},
          {"type":"integer","minimum":0,"maximum":1735},{"type":"integer","minimum":0,"maximum":u32::MAX}]},
      "series_case":{"type":"array","minItems":6,"maxItems":6,
        "description":"Isolated pulse model only [initial mV, SW_OUT maximum mV, full pulse ns, bus minimum uF, C219 maximum uF, other overshoot uV]. Include charge sharing. No authorization.",
        "prefixItems":[{"type":"integer","minimum":0,"maximum":60000},{"type":"integer","minimum":0,"maximum":60000},
            {"type":"integer","minimum":1,"maximum":u32::MAX},{"type":"integer","minimum":1,"maximum":1000},
            {"type":"integer","minimum":1,"maximum":1000},{"type":"integer","minimum":0,"maximum":u32::MAX}]},
      "surge_bounds":{"type":"array","minItems":3,"maxItems":3,
        "description":"Conditional design calculation only [positive slew mV/us, total isolation delay ns including sensing, extra overshoot and errors uV]. Upper bounds, not slot observations. Does not grant operation.",
        "prefixItems":[{"type":"integer","minimum":1,"maximum":u32::MAX},
          {"type":"integer","minimum":1,"maximum":u32::MAX},{"type":"integer","minimum":0,"maximum":u32::MAX}]},
      "slot_window":{"type":"array","minItems":6,"maxItems":6,
        "description":"One post-DIG_PG interval at J3 [12V min mV, max mV, peak mA, max absolute slew mA/us, other slot rails peak mW, DIG_PG held high boolean]. Include uncertainty. Does not check initial inrush.",
        "prefixItems":[{"type":"integer","minimum":0,"maximum":u32::MAX},
          {"type":"integer","minimum":0,"maximum":u32::MAX},{"type":"integer","minimum":0,"maximum":u32::MAX},
          {"type":"integer","minimum":0,"maximum":u32::MAX},{"type":"integer","minimum":0,"maximum":u32::MAX},
          {"type":"boolean"}]},
      "source":{"type":"string","enum":["J1","J4"]},
      "adc_trace":{"type":"array","minItems":1,"maxItems":256,
        "description":"Requires clock_trace. ADC events [start_us,end_us,r or w,address,byte] on the U5 timebase. Plan rows [r or w,address,mask,expected,min_wait_us]. Table35 is a status range.",
        "items":{"type":"array","minItems":5,"maxItems":5,
          "prefixItems":[{"type":"integer","minimum":0},{"type":"integer","minimum":0},
          {"enum":["r","w"]},{"type":"integer","minimum":0,"maximum":8191},
          {"type":"integer","minimum":0,"maximum":255}]}},
      "ilas":{"type":"array","minItems":2,"maxItems":2,
        "description":"Two independent 14-byte JESD204B ILAS configuration fields, physical lanes 0 then 1.",
        "items":{"type":"array","minItems":14,"maxItems":14,
          "items":{"type":"integer","minimum":0,"maximum":255}}},
      "ramp_trace":{"type":"array","minItems":1,"maxItems":256,
        "description":"Format 2 [end_us from ANALOG_EN,flags,VCO_min_uV,VCO_max_uV,CLK_min_uV,CLK_max_uV]. Observe U5.10 and the envelope across VCC2..9 separately. Bits 0..7: grant, DIG_PG, enable, reference, asserted RESET, no fault, bus ready, ANA_PG. Start at zero with PG low.",
        "items":{"type":"array","minItems":6,"maxItems":6,
          "prefixItems":[{"type":"integer","minimum":0},{"type":"integer","minimum":0,"maximum":255},
          {"type":"integer","minimum":0,"maximum":u32::MAX},{"type":"integer","minimum":0,"maximum":u32::MAX},
          {"type":"integer","minimum":0,"maximum":u32::MAX},{"type":"integer","minimum":0,"maximum":u32::MAX}]}},
      "clock_trace":{"type":"array","minItems":1,"maxItems":160,
        "description":"Format 4. From U5 RESET release, require PLL1 off before and after wake and before unmute. Sleep is observed F_CLK_WAKE + 2*GPIO3 (external probe, null address). Cold writes are captured on the bus. For program_read record the final readback. Pins are lock + 2*phase.",
        "items":{"type":"array","minItems":5,"maxItems":5,
          "description":"[start_us,end_us,operation,address_or_null,observed_byte]",
          "prefixItems":[{"type":"integer","minimum":0},{"type":"integer","minimum":0},
          {"enum":["cold_write","program_read","read","pins","sleep"]},
          {"type":["integer","null"],"minimum":0,"maximum":8191},{"type":"integer","minimum":0,"maximum":255}]}},
      "rx_word":{"type":"array","minItems":16,"maxItems":16,"items":{"type":"integer","minimum":0,"maximum":255}},
      "headers":{"type":"array","minItems":1,"maxItems":8,"items":{"type":"array","minItems":64,"maxItems":64,
        "items":{"type":"integer","minimum":0,"maximum":255}}},
      "centers_hz":{"type":"array","uniqueItems":true,
        "oneOf":[{"minItems":1,"maxItems":1},{"minItems":2,"maxItems":2},{"minItems":4,"maxItems":4}],
        "items":{"type":"integer","minimum":1,"maximum":ADC_HZ-1}}}}})
}
