//! Fixed SpaceLibre-IFD design point, not a hardware or register interface.
use serde_json::{json, Value};
use spacelibre_lnb::{Channel, IF_MHZ};

const MHZ: u64 = 1_000_000;
const REF: u64 = 25 * MHZ;
const FS: u64 = 59 * REF;
const IQ: u64 = FS / 4;
const IF: u64 = IF_MHZ as u64 * MHZ;
const HALF_SLOT: u64 = 125 * MHZ;
const PROTECTED: u64 = IQ * 4 / 5;
const PAYLOAD: u64 = IQ * 4;
const PHASE: u64 = 1 << 32;

// Zone 3 is upright. TI SLAS969D eqs. 2–3 use a positive exponential.
// Round the wrapped negative frequency once. Products fit in u64 at this fixed rate.
const ALIAS: u64 = IF - FS;
const MIX: u64 = FS - ALIAS;
const WORD: u64 = (MIX * PHASE + FS / 2) / FS;
const ERROR_NUM: i64 = (WORD * FS) as i64 - (MIX * PHASE) as i64;

pub(super) fn plan(slot: u8) -> Option<Value> {
    let channel = Channel::new(slot)?;
    let rf = u64::from(channel.midpoint_mhz()) * MHZ;
    let band = |center| [center - HALF_SLOT, center, center + HALF_SLOT];
    Some(json!({
        "board": "SpaceLibre-IFD", "stage": "design", "hardware_run": false,
        "slot": slot, "rf_Hz": band(rf), "lo_Hz": u64::from(channel.lo_mhz()) * MHZ,
        "if_Hz": band(IF), "test_Hz": [IF - 120 * MHZ, IF + 120 * MHZ],
        // Published grid hypothesis only, not an RF measurement or a tuning correction.
        "model_grid_offset_Hz_ratio": [234375, 2],
        "model_iq_per_frame_ratio": [IQ, 750],
        "ref_Hz": REF, "adc_Sps": FS, "alias_Hz": band(ALIAS),
        "fs_over_4_clearance_Hz": ALIAS - HALF_SLOT - FS / 4,
        "nco_word": WORD, "residual_Hz_ratio": [ERROR_NUM, PHASE as i64],
        "iq_Sps": IQ, "protected_Hz": PROTECTED,
        "edge_margin_Hz": PROTECTED / 2 - HALF_SLOT,
        "jesd_lanes": 4, "jesd_lane_bps": PAYLOAD * 10 / 4,
        "pcie_gen": 3, "pcie_lanes": 4,
        "pcie_encoding_ceiling_Bps_floor": 8_000_000_000_u64 * 4 * 128 / (130 * 8),
        "payload_Bps": PAYLOAD, "payload_B_per_min": PAYLOAD * 60
    }))
}
