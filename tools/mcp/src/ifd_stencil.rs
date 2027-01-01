//! One aperture. Conservative integer bounds avoid rounding at equality.
//! AN-772 geometry screen only. No assumption about paste, coating or warpage.
use serde_json::{json, Value};

pub(super) fn schema() -> Value {
    let bound = json!({"type":"integer","minimum":1,"maximum":u32::MAX});
    json!({"name":"lnb_ifd_stencil","annotations":{"readOnlyHint":true},
        "description":"Check one stencil opening from conservative geometric bounds. Round area and width down, perimeter and foil thickness up. No manufacturing approval.",
        "inputSchema":{"type":"object","additionalProperties":false,
            "required":["area_um2","perimeter_um","width_um","foil_um"],
            "properties":{"area_um2":bound,"perimeter_um":bound,"width_um":bound,
                "foil_um":{"type":"integer","minimum":1,"maximum":1000}}}})
}

pub(super) fn check(args: &Value) -> Option<Value> {
    let take = |k: &str| {
        args.get(k)?
            .as_u64()
            .filter(|v| (1..=u64::from(u32::MAX)).contains(v))
    };
    let area = take("area_um2")?;
    let perimeter = take("perimeter_um")?;
    let width = take("width_um")?;
    let foil = take("foil_um")?;
    if args.as_object()?.len() != 4 || foil > 1000 {
        return None;
    }
    // Both release ratios have strict lower bounds. Largest product < 2^48.
    let wall = perimeter * foil;
    let area_ok = 50 * area > 33 * wall;
    let aspect_ok = 2 * width > 3 * foil;
    Some(json!({
        "area_ratio":[area,wall],"aspect_ratio":[width,foil],
        "area_ok":area_ok,"aspect_ok":aspect_ok,"geometry_ok":area_ok && aspect_ok,
        "production_approved":false
    }))
}
