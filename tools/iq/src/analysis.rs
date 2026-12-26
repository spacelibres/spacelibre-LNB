//! Offline, two-sided complex-baseband analysis. No RF or hardware access.
use rustfft::{num_complex::Complex64 as C, FftPlanner};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use spacelibre_lnb::{Channel, IF_MHZ, VERSION};
use std::{f64::consts::TAU, fs, path::Path};
#[path = "stress.rs"]
mod stress;
#[path = "wav.rs"]
pub mod wav;

pub const N: usize = 4096;
const LONG: usize = 262144;
pub const W: usize = 1024;
pub const H: usize = 256;

pub struct Analysis {
    pub meta: Value,
    pub spectrum: Vec<f64>,
    pub image: Vec<f64>,
    pub track: Vec<(f64, Option<f64>, f64)>,
    pub injected: Vec<(f64, f64, f64)>,
}

pub fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

pub fn load(slot: u8) -> Result<Analysis, String> {
    let (id, file, hash, rate, center, kind, count) = match slot {
        4 => (
            "ucsd-0708de99",
            "snip_z5.2_2026-02-23T06-15-07-991608.cfile",
            "30fe9450f3bc17633b35ef5cb2b579eb9a47d41981989aebccd356a8f89a61c0",
            50_000_000,
            11575000000.0,
            "<f4",
            5_000_000,
        ),
        6 => (
            "ut-qin-250-257",
            "exemplar250-257.bin",
            "c69e82022d45173cdcaf1a5fdc8a2b864e2d61e85ae819af54b16002044adae3",
            250_000_000,
            12075117197.1668,
            "<i2",
            12_500_000,
        ),
        _ => return Err("expected slot 4 or 6".into()),
    };
    let dir = Path::new("data/raw").join(id);
    let m: Value =
        serde_json::from_slice(&fs::read(dir.join("manifest.json")).map_err(|e| e.to_string())?)
            .map_err(|e| e.to_string())?;
    let hz = m["center_Hz"]
        .as_f64()
        .or_else(|| m["center_Hz"].as_str()?.parse().ok());
    if m["kind"] != "third_party_recording"
        || m["payload"] != file
        || m["id"] != id
        || m["files"][file]["sha256"] != hash
        || m["sample_rate_Hz"] != rate
        || m["project_slot"] != slot
        || m["expected"] != count
        || m["dtype"] != kind
        || m["iq_order"] != "IQ"
        || hz != Some(center)
    {
        return Err("recording metadata mismatch".into());
    }
    let bytes = fs::read(dir.join(file)).map_err(|e| e.to_string())?;
    if m["files"][file]["bytes"] != bytes.len() || digest(&bytes) != hash {
        return Err("recording integrity failure".into());
    }
    let mut raw = Vec::with_capacity(count as usize);
    let mut result = decode(&bytes, kind, rate as f64, center, slot, Some(&mut raw))?;
    let shift = result.meta["simulation"]["residual_Hz"]
        .as_f64()
        .ok_or("no shift")?;
    result.meta["a4_replay"] = stress::run(&raw, rate as f64, center, shift, IF_MHZ as f64 * 1e6)?;
    result.meta["source_id"] = json!(id);
    result.meta["source_sha256"] = json!(hash);
    result.meta["source_kind"] = json!("third_party_recording");
    Ok(result)
}

fn hann(i: usize, len: usize) -> f64 {
    0.5 - 0.5 * (TAU * i as f64 / len as f64).cos()
}

pub fn decode(
    bytes: &[u8],
    kind: &str,
    fs: f64,
    fc: f64,
    slot: u8,
    mut raw: Option<&mut Vec<C>>,
) -> Result<Analysis, String> {
    let stride = match kind {
        "<i2" => 4,
        "<f4" => 8,
        _ => return Err("invalid dtype".into()),
    };
    let count = bytes.len() / stride;
    if bytes.len() % stride != 0 || count < N || count > 12_500_000 {
        return Err("invalid sample count or truncated IQ".into());
    }
    let ch = Channel::new(slot).ok_or("invalid slot")?;
    let shift = fc - ch.midpoint_mhz() as f64 * 1e6;
    if !fc.is_finite() || !fs.is_finite() || fs <= 0. || shift.abs() >= fs / 2. {
        return Err("invalid sample rate or tuning".into());
    }
    let mut fft = FftPlanner::<f64>::new();
    let fast = fft.plan_fft_forward(N);
    let slow = fft.plan_fft_forward(LONG);
    let mut avg = vec![0.; N];
    let mut image = vec![0.; W * H];
    let mut row_energy = vec![0.; H];
    let mut track = Vec::new();
    let mut injected = Vec::new();
    let mut short = vec![C::default(); N];
    let mut long = vec![C::default(); LONG];
    let mut energy = 0.;
    let mut raw_energy = 0.;
    let mut mixed_energy = 0.;
    let mut translated_phase = C::default();
    let mut previous = C::default();
    let mut weighted = 0.;
    let mut decoded = 0;
    let mut frames = 0;
    let mut covered = 0;
    let window: Vec<_> = (0..N).map(|i| hann(i, N)).collect();
    // Preserve the original RF center for PSD. Model an ideal translation to
    // complex IF referenced to 1975 MHz separately, with continuous phase.
    for block in bytes.chunks(LONG * stride) {
        let len = block.len() / stride;
        // Independent, known-reference bench scenario. The original samples
        // stay untouched. The phase is restarted at each test interval.
        let test_hz = [-62500., 0., 62500.][(decoded / LONG) % 3];
        let mut last = C::default();
        let mut cross = C::default();
        long.fill(C::default());
        for (j, pair) in block.chunks_exact(stride).enumerate() {
            let scalar = |p: &[u8]| {
                if stride == 4 {
                    i16::from_le_bytes([p[0], p[1]]) as f64
                } else {
                    f32::from_le_bytes(p[..4].try_into().unwrap()) as f64
                }
            };
            let x = C::new(scalar(pair), scalar(&pair[stride / 2..]));
            if !x.is_finite() {
                return Err("nonfinite IQ".into());
            }
            if let Some(samples) = raw.as_mut() {
                samples.push(x)
            }
            raw_energy += x.norm_sqr();
            let mixed = x * C::from_polar(1., TAU * shift * (decoded + j) as f64 / fs);
            mixed_energy += mixed.norm_sqr();
            let relative = mixed * x.conj();
            translated_phase += relative * previous.conj();
            previous = relative;
            let simulated = mixed * C::from_polar(1., TAU * test_hz * j as f64 / fs);
            let relative_test = simulated * x.conj();
            cross += relative_test * last.conj();
            last = relative_test;
            long[j] = x;
        }
        if cross.norm_sqr() > 0. {
            let estimate = cross.arg() * fs / TAU - shift;
            if (estimate - test_hz).abs() > 0.01 {
                return Err("injected offset check failed".into());
            }
            injected.push((decoded as f64 / fs, test_hz, estimate));
        }
        for chunk in long[..len].chunks(N) {
            short.fill(C::default());
            let mut e = 0.;
            for (i, x) in chunk.iter().enumerate() {
                let w = if chunk.len() == 1 { 1. } else { window[i] };
                short[i] = x * w;
                weighted += short[i].norm_sqr();
                e += w * w;
            }
            let row = frames * H / count.div_ceil(N);
            frames += 1;
            covered += chunk.len();
            row_energy[row] += e;
            energy += e;
            fast.process(&mut short);
            for (k, y) in short.iter().enumerate() {
                let bin = (k + N / 2) % N;
                let p = y.norm_sqr();
                avg[bin] += p;
                image[row * W + bin / (N / W)] += p;
            }
        }
        // Separate high-resolution periodogram for candidate offsets. No
        // continuity or identity is assumed between observations.
        if len >= N {
            for (i, x) in long[..len].iter_mut().enumerate() {
                *x *= hann(i, len);
            }
            slow.process(&mut long);
            let step = fs / LONG as f64;
            let radius = (150000. / step).floor().min((LONG / 2 - 1) as f64) as isize;
            let mut best = (0., None);
            for k in -radius..=radius {
                let v = long[k.rem_euclid(LONG as isize) as usize].norm_sqr();
                if v > best.0 {
                    best = (v, Some(k as f64 * step));
                }
            }
            track.push((
                (decoded as f64 + len as f64 / 2.) / fs,
                best.1,
                fs / len as f64,
            ));
        }
        decoded += len;
    }
    if raw_energy == 0. || weighted == 0. {
        return Err("no usable signal power".into());
    }
    for v in &mut avg {
        *v /= fs * energy;
    }
    for (r, row) in image.chunks_mut(W).enumerate() {
        if row_energy[r] > 0. {
            for v in row {
                *v /= fs * row_energy[r] * (N / W) as f64;
            }
        }
    }
    let df = fs / N as f64;
    let total: f64 = avg.iter().sum();
    let in_band: f64 = avg
        .iter()
        .enumerate()
        .filter(|(i, _)| ((*i as f64 - N as f64 / 2.) * df + shift).abs() <= 120e6)
        .map(|(_, p)| *p)
        .sum();
    let quantile = |fraction: f64| {
        let mut acc = 0.;
        avg.iter()
            .position(|v| {
                acc += v;
                acc >= fraction * total
            })
            .unwrap_or(N - 1)
    };
    let (a, b) = (quantile(0.005), quantile(0.995));
    let parseval = (total * df / (weighted / energy) - 1.).abs();
    let gain_error = (mixed_energy / raw_energy - 1.).abs();
    if !(parseval < 1e-9 && gain_error < 1e-9 && covered == count) {
        return Err("power or coverage check failed".into());
    }
    let checked = if translated_phase.norm_sqr() > 0. {
        Some(translated_phase.arg() * fs / TAU)
    } else {
        None
    };
    if checked.is_some_and(|x| (x - shift).abs() > 0.01) {
        return Err("mixer phase check failed".into());
    }
    let meta = json!({
        "schema":1,"version":VERSION,"slot":slot,"sample_rate_Hz":fs,"center_Hz":fc,
        "dtype":kind,"samples":count,"duration_s":count as f64/fs,
        "frames":frames,"fft":N,"df_Hz":df,"tail_zero_pad":frames*N-count,
        "window":"periodic Hann, hop 4096 (unit weight for singleton tail)","psd_units":"native squared / Hz",
        "integrated_psd":total*df,"parseval_rel_error":parseval,
        "obw99_Hz":(b-a+1) as f64*df,"lower_bin":a,"upper_bin":b,
        "obw_scope":"capture including noise, not transmitter bandwidth",
        "track_fft":LONG,"track_grid_Hz":fs/LONG as f64,"track_search_Hz":150000,
        "track_tail_skipped":if count%LONG<N {count%LONG} else {0},
        "doppler_Hz":null,"reason":"no independent calibrated carrier reference",
        "simulation":{"kind":"ideal complex translation","project_lo_Hz":ch.lo_mhz() as u64*1000000,
        "if_reference_Hz":IF_MHZ as u64*1000000,"residual_Hz":shift,"energy_rel_error":gain_error,
        "checked_shift_Hz":checked,"injection_blocks":injected.len(),
        "unobservable_blocks":count.div_ceil(LONG)-injected.len(),
        "ideal_240MHz_observed_power_fraction":in_band/total,
        "full_240MHz_covered":fs/2. >= 120e6+shift.abs()}
    });
    Ok(Analysis {
        meta,
        spectrum: avg,
        image,
        track,
        injected,
    })
}
