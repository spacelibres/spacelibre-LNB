//! Quasi-TEM cross-section conversion. Input full capacitances in fF/m.
use serde_json::{json, Value};

pub fn section(args: &Value) -> Option<Value> {
    let air = args["vacuum_ff_m"].as_u64()?;
    let pcb = args["loaded_ff_m"].as_u64()?;
    if args.as_object()?.len() != 2 || air == 0 || pcb < air || pcb > 10_000_000 {
        return None;
    }
    let eps = pcb as f64 / air as f64;
    let z = 1e15 / (299_792_458.0 * ((air * pcb) as f64).sqrt());
    Some(json!({"z_ohm":z,"eps_eff":eps}))
}
