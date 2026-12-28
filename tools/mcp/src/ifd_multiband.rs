//! Offline RF selector and AD9699 register fields, no SPI or MMIO.
use serde_json::{json, Value};
use spacelibre_lnb::ifd_adi::ADC_HZ;
use spacelibre_lnb::ifd_multiband::{bank, Source};

pub fn check(args: &Value) -> Option<Value> {
    let a = args.as_object()?;
    if a.len() != 2 {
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
    let channels: Vec<Value> = centers
        .iter()
        .enumerate()
        .map(|(i, hz)| {
            let address = 0x310 + 32 * i;
            json!({"index":i,"center_hz":hz,"ftw_le":&b.words[i].to_le_bytes()[..6],
            "control_address":address,"control_low7":b.filter,"ftw_address":address+6})
        })
        .collect();
    Some(json!({"sel_lnb":b.source==Source::Lnb,"ddcs":channels,
        "chip_mode_low6":b.mode,"chip_decimation_low4":b.chip_decimation,
        "ticks_per_sample":b.decimation,"iq_hz":[ADC_HZ,b.decimation],
        "jesd":{"L":2,"M":2*b.count,"F":2*b.count,"S":1,"K":32,"HD":0,"NP":16,
            "lane_bits_per_second":b.lane_rate()},
        "gt_ref_divider":b.gt_divider,"sysref_divider":128*u16::from(b.decimation),
        "payload_bytes_per_second":b.bytes_per_second(),
        "requires_new_epoch":true,"external_preselector":source==Source::External,
        "hardware_run":false,"stream_authorized":false,"manufacturing_released":false}))
}

pub fn schema() -> Value {
    json!({"name":"lnb_ifd_multiband","annotations":{"readOnlyHint":true},
    "description":"Calculate one AD9699 plan for J1 LNB or J4 external with 1, 2 or 4 centers in Hz. Rates are [numerator,denominator]. No hardware, no RF bandwidth guarantee.",
    "inputSchema":{"type":"object","additionalProperties":false,
    "required":["source","centers_hz"],"properties":{
      "source":{"type":"string","enum":["J1","J4"]},
      "centers_hz":{"type":"array","uniqueItems":true,
        "oneOf":[{"minItems":1,"maxItems":1},{"minItems":2,"maxItems":2},{"minItems":4,"maxItems":4}],
        "items":{"type":"integer","minimum":1,"maximum":ADC_HZ-1}}}}})
}
