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
        "board":"SpaceLibre-IFD","variant":"CN","sample_format":1, "stage":"design", "hardware_run":false,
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

// HMC7044B Fig. 44. Continuous-time external RC model, no sampled-loop
// delay or on-chip pole. G = Icp * Kvco / N with Kvco expressed in Hz/V.
fn pll2() -> Value {
    fn response(r: f64, c1: f64, c2: f64, i: f64, kv: f64) -> (f64, f64) {
        let a = r * c2;
        let b = a * c1 / (c1 + c2);
        let g = i * kv / (118.0 * (c1 + c2));
        let residual = |w: f64| {
            let x = w * w;
            g * g * (1.0 + a * a * x) - x * x * (1.0 + b * b * x)
        };
        // Fixed engineering corners, bracket checked before bisection.
        let (mut lo, mut hi) = (1.0, 1.0e7);
        assert!(residual(lo) > 0.0 && residual(hi) < 0.0);
        for _ in 0..55 {
            let w = (lo + hi) * 0.5;
            if residual(w) > 0.0 {
                lo = w;
            } else {
                hi = w;
            }
        }
        let w = (lo + hi) * 0.5;
        (
            w / std::f64::consts::TAU,
            ((w * a).atan() - (w * b).atan()).to_degrees(),
        )
    }
    let nominal = response(560.0, 680e-12, 22e-9, 2.56e-3, 37.5e6);
    let mut hz = [f64::INFINITY, 0.0_f64];
    let mut deg = hz;
    for bits in 0..32 {
        let scale = |bit: u32, tol: f64| {
            if bits & (1 << bit) == 0 {
                1.0 - tol
            } else {
                1.0 + tol
            }
        };
        let (f, pm) = response(
            560.0 * scale(0, 0.01),
            680e-12 * scale(1, 0.05),
            22e-9 * scale(2, 0.10),
            2.56e-3 * scale(3, 0.25),
            if bits & 16 == 0 { 35e6 } else { 40e6 },
        );
        hz = [hz[0].min(f), hz[1].max(f)];
        deg = [deg[0].min(pm), deg[1].max(pm)];
    }
    json!({"model":"external_rc_only","corner_count":32,
        "nominal_crossover_Hz":nominal.0,"nominal_margin_deg":nominal.1,
        "corner_crossover_Hz":hz,"corner_margin_deg":deg})
}

pub fn adi(m: Mode, slot: u8) -> Option<Value> {
    use spacelibre_lnb::ifd_adi as hw;
    let p = hw::plan(m, slot)?;
    let le = p.ftw.to_le_bytes();
    Some(json!({
        "board":"SpaceLibre-IFD", "variant":"ADI","stage":"design",
        "hardware_run":false, "stream_authorized":false, "manufacturing_released":false,"pll2":pll2(),
        "lnb_revision":if m == Mode::V1 {"V1"} else {"V2"}, "slot":slot,
        "rf_center_Hz":p.rf_hz, "lo_Hz":p.lo_hz, "if_center_Hz":p.if_hz,
        "alias_signed_Hz":-(p.image_hz as i64), "image_center_Hz":p.image_hz,
        "ref_Hz":REF_HZ, "adc_Sps":hw::ADC_HZ, "decimation":hw::DECIMATION,
        "ftw_hex":format!("0x{:012X}",p.ftw),"ftw_0316_to_031b":&le[..6],
        "nco_error_Hz_ratio":[p.nco_error,hw::PHASE as i64],
        "iq_Sps":hw::IQ_HZ, "lmfsk":[hw::LANES,2,2,1,32],
        "lane_bps":hw::LINE_RATE, "lmfc_Hz_ratio":[hw::IQ_HZ,32],
        "gt_ref_Hz":hw::LINE_RATE/40, "sysref_Hz_ratio":[hw::ADC_HZ,1024],
        "pcie_gen":3, "pcie_lanes":4, "slif_version":2,"sample_format":2,
        "record_bytes":RECORD,"ticks_per_record":u64::from(PAIRS)*hw::DECIMATION,
        "dma_Bps_ratio":[hw::IQ_HZ*RECORD as u64,PAIRS as u64]
    }))
}
