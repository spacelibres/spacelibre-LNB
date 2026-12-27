//! Nominal V2 interface constraints. Nothing here is a synthesizer register value.
use serde_json::{json, Value};
use spacelibre_lnb::{Channel, IF_MHZ};

const REF: u64 = 25_000_000;
const DIV: u64 = 15;
const MUL: u64 = 144;
// Multiply before dividing. The divided reference is not an integral number of Hz.
const VCO: u64 = REF * MUL / DIV;
const _: () = assert!(REF * MUL % DIV == 0 && VCO % 4 == 0 && VCO % 5 == 0);

pub(super) fn plan(slot: u8) -> Option<Value> {
    let c = Channel::new(slot)?;
    let lo = u64::from(c.lo_mhz()) * 1_000_000;
    let f = u64::from(IF_MHZ) * 1_000_000;
    let band = |center| [center - 125_000_000, center, center + 125_000_000];
    Some(json!({
        "board": "SpaceLibre-LNB V2", "stage": "architecture", "slot": slot,
        "hardware_run": false, "origin_verified": false, "pcb_released": false,
        "rf_Hz": band(u64::from(c.midpoint_mhz()) * 1_000_000),
        "if_Hz": band(f), "image_Hz": band(lo - f),
        "lo_Hz": lo, "lo_over_ref": lo / REF, "ref_Hz": REF,
        "soc_candidate": "GD32F405RET6", "converter_mpn": Value::Null,
        "pll_vco_Hz": VCO, "cpu_Hz": VCO / 4, "usb_Hz": VCO / 5,
        "j4_18": "always_on_high_z_load", "j4_20": "reserved_high_z"
    }))
}
