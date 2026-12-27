//! Bounded, in-memory checks for the SDR digital reference. No filesystem access.
use crate::{ddc::Ddc, profile};
use serde_json::{json, Value};
use spacelibre_lnb::sdr::{Stamp, HEADER};

pub fn check(args: &Value) -> Option<Value> {
    let a = args.as_object()?;
    if a.keys().any(|k| {
        !matches!(
            k.as_str(),
            "lnb_revision" | "slot" | "raw_words" | "headers" | "variant"
        )
    }) {
        return None;
    }
    let mode = profile::mode(a.get("lnb_revision")?.as_str()?)?;
    let slot = u8::try_from(a.get("slot")?.as_u64()?).ok()?;
    let (format, mut plan) = match a.get("variant") {
        None => (1, profile::profile(mode, slot)?),
        Some(v) if v.as_str()? == "CN" => (1, profile::profile(mode, slot)?),
        Some(v) if v.as_str()? == "ADI" && !a.contains_key("raw_words") => {
            (2, profile::adi(mode, slot)?)
        }
        _ => return None,
    };
    if let Some(input) = a.get("raw_words") {
        let words = input.as_array()?;
        if !(193..=1024).contains(&words.len()) {
            return None;
        }
        let mut converter = Ddc::new(mode);
        let mut iq = Vec::new();
        for word in words {
            let raw = u16::try_from(word.as_u64()?).ok()?;
            if let Some(pair) = converter.push(raw).ok()? {
                iq.push(pair);
            }
        }
        plan["offline_iqw_u16"] = json!(iq);
    }
    if let Some(input) = a.get("headers") {
        let headers = input.as_array()?;
        if !(1..=8).contains(&headers.len()) {
            return None;
        }
        let mut previous = None;
        for h in headers {
            let bytes = h.as_array()?;
            if bytes.len() != HEADER {
                return None;
            }
            let mut raw = [0; HEADER];
            for (out, byte) in raw.iter_mut().zip(bytes) {
                *out = u8::try_from(byte.as_u64()?).ok()?;
            }
            let stamp = Stamp::read(&raw).ok()?;
            if stamp.format != format
                || stamp.mode != mode
                || stamp.slot != slot
                || previous.is_some_and(|p| !stamp.follows(p))
            {
                return None;
            }
            previous = Some(stamp);
        }
        plan["valid_header_count"] = json!(headers.len());
        plan["payload_checked"] = json!(false);
    }
    Some(plan)
}

pub fn schema() -> Value {
    json!({"name":"lnb_sdr","annotations":{"readOnlyHint":true},
        "description":"Specify ADI for the primary receiver. Legacy CN alone accepts raw_words. Read-only SLIF2 headers.",
        "inputSchema":{"type":"object","additionalProperties":false,
            "required":["slot","lnb_revision"],"properties":{
                "variant":{"type":"string","enum":["ADI","CN"],"default":"CN"},
                "slot":{"type":"integer","minimum":1,"maximum":8},
                "lnb_revision":{"type":"string","enum":["V1","V2"]},
                "raw_words":{"type":"array","minItems":193,"maxItems":1024,
                    "items":{"type":"integer","minimum":0,"maximum":65535}},
                "headers":{"type":"array","minItems":1,"maxItems":8,
                    "items":{"type":"array","minItems":64,"maxItems":64,
                        "items":{"type":"integer","minimum":0,"maximum":255}}}}}})
}
