//! A4 covered trace sensitivity + ideal mixer. Relative power only.
use super::{digest, json, FftPlanner, Value, C, N, TAU};
use std::{fs, path::Path};
#[path = "active.rs"]
mod active;

const CASES: [&str; 9] = [
    "control", "cw", "comb", "sweep", "burst", "noise", "image", "lo_pm", "combined",
];
const BOARD: &str = "83c9771035aedd2562a97fdcd79e2d24e22b37799f816f0b0ecb20e72563c921";

// Ideal lossless ABCD with 50 ohm terminations, covered trace only.
fn launch(f: f64, mm: f64) -> f64 {
    let (t, d) = (TAU * f * mm * 1e-3 * 3.3042800163632644_f64.sqrt() / 299792458.).sin_cos();
    let w = 46.91706660311216;
    let re = 2. * d;
    let im = (w / 50. + 50. / w) * t;
    4. / (re * re + im * im)
}

pub(super) fn run(raw: &[C], fs_hz: f64, fc: f64, shift: f64, if_hz: f64) -> Result<Value, String> {
    let root = Path::new("hardware/lnb-v1/pcb");
    let pcb =
        fs::read(root.join("SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2")).map_err(|e| e.to_string())?;
    if digest(&pcb) != BOARD {
        return Err("A4 board changed; re-extract geometry".into());
    }
    let power = fs::read_to_string(root.join("A4-review/simulation/adm7170.csv"))
        .map_err(|e| e.to_string())?;
    let section =
        fs::read(root.join("A4-review/simulation/section.csv")).map_err(|e| e.to_string())?;
    let section_hash = digest(&section);
    if section_hash != "97527aa99ebf2bf8f5c94c171ca838eea8c5922ffa4a29ed0d953b4e8fef08eb"
        || digest(power.as_bytes())
            != "4612795d16514f73b32f4c6a6eb0ec8817719464e1d27c8eb39812fda226f9fd"
    {
        return Err("A4 simulation inputs changed; verify power and sections before replay".into());
    }
    let mut lines = power.lines();
    let keys: Vec<_> = lines.next().ok_or("missing header")?.split(',').collect();
    let values: Vec<_> = lines
        .find(|l| l.starts_with("nominal,"))
        .ok_or("no nominal simulation")?
        .split(',')
        .collect();
    let read = |k: &str| -> Result<f64, String> {
        keys.iter()
            .position(|&s| s == k)
            .and_then(|i| values.get(i))
            .and_then(|v| v.parse::<f64>().ok())
            .filter(|v| v.is_finite())
            .ok_or_else(|| format!("invalid nominal field {k}"))
    };
    let start = read("t_vco")?.max(read("t_rx")?).max(read("t_cp")?);
    if !(0.0..0.02489).contains(&start)
        || !(3.295..=3.305).contains(&read("vco_avg")?)
        || !(3.295..=3.305).contains(&read("cp_avg")?)
        || !(3.295..=3.305).contains(&read("rx_avg")?)
        || !(0.0..0.786).contains(&read("inrush")?)
    {
        return Err("nominal simulation outside replay conditions".into());
    }
    let rms = (raw.iter().map(|x| x.norm_sqr()).sum::<f64>() / raw.len() as f64).sqrt();
    if !(rms > 0. && rms.is_finite()) {
        return Err("invalid recording RMS".into());
    }
    let weights: Vec<_> = (0..N)
        .map(|k| {
            let f = (if k < N / 2 {
                k as f64
            } else {
                k as f64 - N as f64
            }) * fs_hz
                / N as f64;
            if (f + shift).abs() > 120e6 {
                0.
            } else {
                launch(fc + f, 2.381) * launch(if_hz + shift + f, 6.951)
            }
        })
        .collect();
    let fft = FftPlanner::<f64>::new().plan_fft_forward(N);
    let mut blocks = vec![vec![C::default(); N]; CASES.len()];
    let mut energy = [0.; CASES.len()];
    let mut delta = [0.; CASES.len()];
    let mut seed = 0x0041_3401u32;
    let mut sample = || {
        seed = 1664525u32.wrapping_mul(seed).wrapping_add(1013904223);
        seed as f64 / 2147483648. - 1.
    };
    let mut input = 0.;
    let mut pass = 0.;
    let mut runs = active::Run::cases();
    for (frame, chunk) in raw.chunks(N).enumerate() {
        for b in &mut blocks {
            b.fill(C::default())
        }
        for (i, &v) in chunk.iter().enumerate() {
            let n = frame * N + i;
            let t = n as f64 / fs_hz;
            let x = v / rms;
            let tone = |f: f64| C::from_polar(1., TAU * f * t);
            let cw = tone(3e6) * 0.5;
            let comb = (tone(-11e6) + tone(-7e6) + tone(9e6) + tone(15e6)) * 0.2;
            let u = (n % (fs_hz as usize / 1000)) as f64 / fs_hz;
            let sweep = C::from_polar(0.7, TAU * u * (-18e6 + 18e9 * u));
            let burst = if n % (fs_hz as usize / 10000) < fs_hz as usize / 500000 {
                tone(-5e6) * 4.
            } else {
                C::default()
            };
            let noise = C::new(sample(), sample()) * 0.25;
            let image = x.conj() * 0.1;
            let phase = C::from_polar(1., 0.12 * (TAU * 100e3 * t).sin());
            let all = [
                x,
                x + cw,
                x + comb,
                x + sweep,
                x + burst,
                x + noise,
                x + image,
                x * phase,
                (x + cw + comb + sweep + burst + noise + image) * phase,
            ];
            let relative = [x.norm_sqr(), all[8].norm_sqr()];
            for case in &mut runs {
                case.push(relative);
            }
            let win = if chunk.len() == 1 {
                1.
            } else {
                super::hann(i, N)
            };
            for (b, y) in blocks.iter_mut().zip(all) {
                b[i] = y * win
            }
        }
        for b in &mut blocks {
            fft.process(b)
        }
        for (k, &w) in weights.iter().enumerate() {
            let base = blocks[0][k];
            input += base.norm_sqr();
            if w > 0. {
                pass += base.norm_sqr()
            }
            for (j, b) in blocks.iter().enumerate() {
                energy[j] += w * b[k].norm_sqr();
                delta[j] += w * (b[k] - base).norm_sqr();
            }
        }
    }
    if !(energy[0] > 0.
        && energy[0] <= pass
        && pass <= input
        && energy.iter().chain(&delta).all(|e| e.is_finite()))
    {
        return Err("invalid A4 energy budget".into());
    }
    let cases: Vec<_> = CASES
        .iter()
        .enumerate()
        .map(|(j, name)| {
            json!({"case":name,"out_over_control":energy[j]/energy[0],
               "error_over_control":delta[j]/energy[0]})
        })
        .collect();
    Ok(json!({
        "kind":"simulation","model":"A4-3313-MHF7S-L1-traces-only",
        "connector_modeled":false,"trace_mm":[2.381,6.951],
        "pcb_sha256":BOARD,"power_sha256":digest(power.as_bytes()),"section_sha256":section_hash,
        "nominal_crossing_s":start,"sample_count":raw.len(),"capture_pass_fraction":pass/input,
        "passive_transfer":energy[0]/pass,"cases":cases,
        "status":"MODEL_ONLY","hardware_run":false,"release":false,
        "nonlinear":{"kind":"simulation","reference":"assumed U1 input, FL1 loss 2 dB, U2 minimum attenuation",
            "columns":["control","combined"],"source_sha256":digest(include_bytes!("active.rs")),
            "replay":runs.iter().map(active::Run::report).collect::<Vec<_>>(),"two_tone":active::tones()},
        "seed":0x0041_3401u32,"analysis_sha256":digest(include_bytes!("analysis.rs")),
        "stress_sha256":digest(include_bytes!("stress.rs"))
    }))
}
