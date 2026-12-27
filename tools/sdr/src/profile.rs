//! FPGA reference design. All rates and buffer capacities are engineering targets.
use serde_json::{json, Value};
use spacelibre_lnb::ifd::{Mode, ADC_SPS, REF_HZ};
use spacelibre_lnb::sdr::{HEADER, IQ_SPS, PAIRS, PAYLOAD, RECORD, TICKS};

pub fn mode(s: &str) -> Option<Mode> {
    match s {
        "V1" => Some(Mode::V1),
        "V2" => Some(Mode::V2),
        _ => None,
    }
}

pub fn step(m: Mode) -> usize {
    match m {
        Mode::V1 => 20,
        Mode::V2 => 21,
    }
}

pub fn profile(m: Mode, slot: u8) -> Option<Value> {
    let p = m.plan(slot)?;
    let bytes = u64::from(IQ_SPS) * RECORD as u64;
    Some(json!({
        "board":"SpaceLibre-IFD", "stage":"design", "hardware_run":false,
        "origin_verified":false, "stream_authorized":false, "slot":slot,
        "lnb_revision":if m == Mode::V1 {"V1"} else {"V2"},
        "rf_center_Hz":p.rf_hz, "lo_Hz":p.lo_hz, "if_center_Hz":p.if_hz,
        "ref_Hz":REF_HZ, "adc_Sps":ADC_SPS, "fpga_clock_Hz":ADC_SPS/8,
        "raw_lanes_target":8, "raw_lane_bps":ADC_SPS*5/2, "input_words_per_cycle":8,
        "nco_negative_ratio":[step(m),59], "fir_taps":193, "delay_ticks":96,
        "iq_Sps":IQ_SPS, "output_pairs_per_cycle":2,
        "pcie_gen":3, "pcie_lanes":4, "slif_version":2, "header_bytes":HEADER,
        "pairs":PAIRS, "payload_bytes":PAYLOAD, "record_bytes":RECORD,
        "ticks_per_record":TICKS, "dma_Bps_ratio":[bytes,PAIRS],
        "ring_records":1_073_741_824usize/RECORD,
        "fifo_payload_bytes":262144, "fifo_hold_seconds_ratio":[262144,ADC_SPS],
    }))
}
