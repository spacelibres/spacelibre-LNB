//! SpaceLibre-IFD mode comparison, with legacy slot-only queries kept on V1.
use serde_json::{json, Value};
use spacelibre_lnb::ifd::{Mode, ADC_SPS as FS, MHZ, PHASE, REF_HZ as REF};

const IQ: u64 = FS / 4;
const HALF_SLOT: u64 = 125 * MHZ;
const PROTECTED: u64 = IQ * 4 / 5;
const PAYLOAD: u64 = IQ * 4;

pub(super) fn plan(slot: u8, revision: Option<&Value>) -> Option<Value> {
    let mode = match revision {
        None => Mode::V1,
        Some(r) => match r.as_str()? {
            "V1" => Mode::V1,
            "V2" => Mode::V2,
            _ => return None,
        },
    };
    let p = mode.plan(slot)?;
    let band = |center| [center - HALF_SLOT, center, center + HALF_SLOT];
    let mut result = json!({
        "board": "SpaceLibre-IFD", "stage": "design", "hardware_run": false,
        "slot": slot, "rf_Hz": band(p.rf_hz), "lo_Hz": p.lo_hz,
        "if_Hz": band(p.if_hz), "test_Hz": [p.if_hz - 120 * MHZ, p.if_hz + 120 * MHZ],
        // Published grid hypothesis only, not an RF measurement or a tuning correction.
        "model_grid_offset_Hz_ratio": [234375, 2],
        "model_iq_per_frame_ratio": [IQ, 750],
        "ref_Hz": REF, "adc_Sps": FS, "alias_Hz": band(p.alias_hz),
        "fs_over_4_clearance_Hz": p.alias_hz - HALF_SLOT - FS / 4,
        "nco_word": p.nco_word, "residual_Hz_ratio": [p.error_num, PHASE as i64],
        "iq_Sps": IQ, "protected_Hz": PROTECTED,
        "edge_margin_Hz": PROTECTED / 2 - HALF_SLOT,
        "jesd_lanes": 4, "jesd_lane_bps": PAYLOAD * 10 / 4,
        "pcie_gen": 3, "pcie_lanes": 4,
        "pcie_encoding_ceiling_Bps_floor": 8_000_000_000_u64 * 4 * 128 / (130 * 8),
        "payload_Bps": PAYLOAD, "payload_B_per_min": PAYLOAD * 60
    });
    if let Some(r) = revision {
        result["lnb_revision"] = r.clone();
        result["nco_preset"] = json!(p.preset);
    }
    Some(result)
}
