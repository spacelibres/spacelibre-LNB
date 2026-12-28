//! Bounded replay only. No files, device handles or register writes.
use serde_json::{json, Value};
use spacelibre_lnb::ifd_session::Session;
use spacelibre_lnb::sdr::HEADER;

pub fn check(args: &Value) -> Option<Value> {
    let a = args.as_object()?;
    if a.len() != 5 {
        return None;
    }
    let mut session = Session::new(
        crate::profile::mode(a.get("lnb_revision")?.as_str()?)?,
        u8::try_from(a.get("slot")?.as_u64()?).ok()?,
        a.get("epoch")?.as_u64()?,
        a.get("timeout_ticks")?.as_u64()?,
    )?;
    let steps = a.get("steps")?.as_array()?;
    if !(1..=256).contains(&steps.len()) {
        return None;
    }
    let mut trace = Vec::with_capacity(steps.len());
    let mut first_fault = None;
    let mut headers = 0;
    for (i, sample) in steps.iter().enumerate() {
        let row = sample.as_object()?;
        if row.len() != 4 {
            return None;
        }
        let tick = row.get("tick")?.as_u64()?;
        let word = u16::try_from(row.get("word")?.as_u64()?).ok()?;
        if word > 511 {
            return None;
        }
        let health = u8::try_from(row.get("health")?.as_u64()?).ok()?;
        let mut raw = [0; HEADER];
        let header = match row.get("header")? {
            Value::Null => None,
            Value::Array(bytes) if bytes.len() == HEADER => {
                for (out, byte) in raw.iter_mut().zip(bytes) {
                    *out = u8::try_from(byte.as_u64()?).ok()?;
                }
                Some(&raw)
            }
            _ => return None,
        };
        match session.observe(tick, word, health, header) {
            Ok(action) => {
                if header.is_some() {
                    headers += 1;
                }
                trace.push(action);
            }
            Err(reason) => {
                first_fault.get_or_insert_with(|| json!({"index":i,"tick":tick,"reason":reason}));
                // Same safe output encoding as boot phase 7.
                trace.push(spacelibre_lnb::ifd_boot::transition(7, 256)?);
            }
        }
    }
    Some(
        json!({"trace":trace,"first_fault":first_fault,"valid_header_count":headers,
        "hardware_run":false,"payload_checked":false,"stream_authorized":false,
        "manufacturing_released":false}),
    )
}

pub fn schema() -> Value {
    let positive = json!({"type":"integer","minimum":1,"maximum":u64::MAX});
    let row = json!({"type":"object","additionalProperties":false,
    "required":["tick","word","health","header"],"properties":{
        "tick":{"type":"integer","minimum":0,"maximum":u64::MAX},
        "word":{"type":"integer","minimum":0,"maximum":511},
        "health":{"type":"integer","minimum":0,"maximum":255},
        "header":{"type":["array","null"],"minItems":64,"maxItems":64,
            "items":{"type":"integer","minimum":0,"maximum":255}}
    }});
    json!({"name":"lnb_ifd_session","annotations":{"readOnlyHint":true},
        "description":"Replay one ADI diagnostic epoch. Health bits from LSB: reset released, PCIe ready, grant, thermal OK, LO, sampling clock, continuity, DMA space. See docs/verification.md. No hardware.",
        "inputSchema":{"type":"object","additionalProperties":false,
            "required":["slot","lnb_revision","epoch","timeout_ticks","steps"],
            "properties":{"slot":{"type":"integer","minimum":1,"maximum":8},
                "lnb_revision":{"type":"string","enum":["V1","V2"]},
                "epoch":positive,"timeout_ticks":positive,
                "steps":{"type":"array","minItems":1,"maxItems":256,"items":row}}}})
}
