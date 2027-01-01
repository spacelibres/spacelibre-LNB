//! Offline RF selector and AD9699 register fields, no SPI or MMIO.
use serde_json::{json, Value};
use spacelibre_lnb::ifd_adi::ADC_HZ;
use spacelibre_lnb::ifd_clock::{termination_grid, Op, Plan, Sample, DEADLINE_US};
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
    let [start, end, address, byte] = v.as_array()?.as_slice() else {
        return None;
    };
    Some(Sample {
        start_us: start.as_u64()?,
        end_us: end.as_u64()?,
        address: if address.is_null() {
            None
        } else {
            Some(u16::try_from(address.as_u64()?).ok()?)
        },
        byte: u8::try_from(byte.as_u64()?).ok()?,
    })
}

fn clock(plan: &Plan, trace: Option<&Value>) -> Option<Value> {
    let mut rows = Vec::new();
    plan.walk(|step| {
        let (op, addr) = match step.op {
            Op::Program(a) => ("program_read", Some(a)),
            Op::Read(a) => ("read", Some(a)),
            Op::Pins => ("pins", None),
        };
        rows.push(json!([op, addr, step.mask, step.value, step.delay_us]));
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
    Some(
        json!({"steps":rows, "deadline_us":DEADLINE_US, "trace_ok":accepted,
        "first_failed_index":failed_index, "expansion_enabled":false,
        "sysref":"continuous_lvds","power_verified":false,"termination_verified":false,
        "adc_rx":{"SR_ADC":"R102","SYNCB":"R103","side":"bottom","nominal_ohm":100,
        "typical_input_ohm":18000,"resistive_gamma_grid":termination_grid()}}),
    )
}

pub fn check(args: &Value) -> Option<Value> {
    let a = args.as_object()?;
    if a.keys().any(|k| {
        !matches!(
            k.as_str(),
            "source" | "centers_hz" | "headers" | "rx_word" | "clock_trace"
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
    let u5 = clock(&plan, a.get("clock_trace"))?;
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
        "chip_mode_low6":b.mode,"chip_decimation_low4":b.chip_decimation,
        "ticks_per_sample":b.decimation,"iq_hz":[ADC_HZ,b.decimation],
        "jesd":{"L":2,"M":2*b.count,"F":2*b.count,"S":1,"K":32,"HD":0,"NP":16,
            "lane_bits_per_second":b.lane_rate()},
        "gt_ref_divider":b.gt_divider,"sysref_divider":plan.sysref_divider(),"clock":u5,
        "payload_bytes_per_second":b.bytes_per_second(),
        "requires_new_epoch":true,"external_preselector":source==Source::External,
        "hardware_run":false,"stream_authorized":false,"manufacturing_released":false}),
    )
}

pub fn schema() -> Value {
    json!({"name":"lnb_ifd_multiband","annotations":{"readOnlyHint":true},
    "description":"Calculate AD9699 J1 or J4 plan for 1, 2 or 4 centers in Hz. Optionally verify SLIF 3 headers or unpack two aligned JESD RX beats. Rates are [numerator,denominator]. No hardware or sync authorization.",
    "inputSchema":{"type":"object","additionalProperties":false,
    "required":["source","centers_hz"],"properties":{
      "source":{"type":"string","enum":["J1","J4"]},
      "clock_trace":{"type":"array","minItems":1,"maxItems":160,
        "description":"One observation per clock.steps entry [op,address,mask,value,min_wait_us]. Times since RESET release. Null address for lock + 2*phase pins.",
        "items":{"type":"array","minItems":4,"maxItems":4,
          "description":"[start_us,end_us,address_or_null,observed_byte]",
          "prefixItems":[{"type":"integer","minimum":0},{"type":"integer","minimum":0},
          {"type":["integer","null"],"minimum":0,"maximum":65535},{"type":"integer","minimum":0,"maximum":255}]}},
      "rx_word":{"type":"array","minItems":16,"maxItems":16,"items":{"type":"integer","minimum":0,"maximum":255}},
      "headers":{"type":"array","minItems":1,"maxItems":8,"items":{"type":"array","minItems":64,"maxItems":64,
        "items":{"type":"integer","minimum":0,"maximum":255}}},
      "centers_hz":{"type":"array","uniqueItems":true,
        "oneOf":[{"minItems":1,"maxItems":1},{"minItems":2,"maxItems":2},{"minItems":4,"maxItems":4}],
        "items":{"type":"integer","minimum":1,"maximum":ADC_HZ-1}}}}})
}
