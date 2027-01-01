//! PCIe x4 J3, in the straight part of the slot. The finger pitch across
//! the key is fixed at 3 mm. A positive offset moves the slot to the right.
use serde_json::{json, Value};

pub(super) fn schema() -> Value {
    let width = json!({"type":"integer", "minimum":1, "maximum":3000});
    json!({"name":"lnb_ifd_key", "annotations":{"readOnlyHint":true},
        "description":"J3 edge gaps in nm at fixed 3000 um centres. Positive offset moves the slot towards finger 12. Geometry only, never a DFM release.",
        "inputSchema":{"type":"object","additionalProperties":false,
            "required":["left_um","right_um","slot_um","offset_um"],
            "properties":{"left_um":width, "right_um":width, "slot_um":width,
                "offset_um":{"type":"integer","minimum":-1500,"maximum":1500}}}})
}

pub(super) fn check(args: &Value) -> Option<Value> {
    let width = |k: &str| args.get(k)?.as_i64().filter(|n| (1..=3000).contains(n));
    let (left, right, slot) = (width("left_um")?, width("right_um")?, width("slot_um")?);
    let offset = args.get("offset_um")?.as_i64()?;
    if args.as_object()?.len() != 4 || !(-1500..=1500).contains(&offset) {
        return None;
    }
    // Signed half-micron increments retain odd widths and negative overlap.
    let a = (3000 - slot - left + 2 * offset) * 500;
    let b = (3000 - slot - right - 2 * offset) * 500;
    let gap = a.min(b);
    Some(json!({
        "left_nm":a, "right_nm":b, "minimum_nm":gap,
        "widths_in_range":(1840..=1960).contains(&slot)
            && [left,right].iter().all(|v| (650..=750).contains(v)),
        "at_least_200um":gap >= 200_000, "at_least_300um":gap >= 300_000,
        "approved":false
    }))
}
