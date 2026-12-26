//! A pinned local recording. The stereo interpretation is a hypothesis only.
use super::{hann, json, Analysis, Digest, FftPlanner, Sha256, C, H, N, TAU, VERSION, W};
use std::io::{BufReader, Read};
const HASH: &str = "51f7d7b6e7b48ebeddf8ed82548bcda31ee8fa35925813c40a1611e64f6e3f53";
const FS: f64 = 640000.;
const SAMPLES: usize = 215173152;

pub fn load() -> Result<Analysis, String> {
    let file = std::fs::File::open("data/raw/1204-17-18.wav").map_err(|e| e.to_string())?;
    let mut reader = BufReader::with_capacity(1 << 20, file);
    let mut sha = Sha256::new();
    let mut read = |b: &mut [u8]| -> Result<(), String> {
        reader.read_exact(b).map_err(|e| e.to_string())?;
        sha.update(b);
        Ok(())
    };
    let mut h = [0u8; 44];
    read(&mut h)?;
    let word = |i: usize| u32::from_le_bytes(h[i..i + 4].try_into().unwrap()) as usize;
    if &h[0..4] != b"RIFF"
        || word(4) + 8 != 860692802
        || &h[8..16] != b"WAVEfmt "
        || word(16) != 16
        || word(20) != 0x20001
        || word(24) != FS as usize
        || word(28) != 2560000
        || word(32) != 0x100004
        || &h[36..40] != b"data"
        || word(40) != SAMPLES * 4
    {
        return Err("Unexpected WAV layout or sample format".into());
    }
    let fft = FftPlanner::new().plan_fft_forward(N);
    let mut x = vec![C::default(); N];
    let mut bytes = vec![0; N * 4];
    let win: Vec<_> = (0..N).map(|i| hann(i, N)).collect();
    let norm = FS * win.iter().map(|w| w * w).sum::<f64>();
    let mut spectrum = vec![0.; N];
    let mut image = vec![0.; W * H];
    let mut rows = [0usize; H];
    let mut sums = [0i64; 5];
    let mut clipped = [0usize; 2];
    let tone: Vec<_> = (0..N)
        .map(|i| C::from_polar(1., TAU * 62500. * i as f64 / FS))
        .collect();
    let mut cross = C::default();
    let mut projection = C::default();
    let mut pseudo = C::default();
    let mut track = vec![];
    let mut injected = vec![];
    let mut peak = 0.;
    let mut power = 0.;
    let mut group_peak = 0.;
    let mut block_sum = vec![0.; N];
    for b in 0..SAMPLES.div_ceil(N) {
        let n = N.min(SAMPLES - b * N);
        read(&mut bytes[..4 * n])?;
        for (i, p) in bytes[..4 * n].chunks_exact(4).enumerate() {
            let l = i16::from_le_bytes([p[0], p[1]]) as i64;
            let r = i16::from_le_bytes([p[2], p[3]]) as i64;
            for (s, z) in sums.iter_mut().zip([l, r, l * l, r * r, l * r]) {
                *s += z
            }
            for (s, z) in clipped.iter_mut().zip([l, r]) {
                *s += usize::from(z == 32767 || z == -32768);
            }
            let z = C::new(l as f64, r as f64);
            // 400 cycles per block. A complex rotation cannot change total power.
            let y = z * tone[i];
            projection += z.conj() * tone[i];
            pseudo += z * z;
            power += y.norm_sqr();
            group_peak += z.norm_sqr();
            if i > 0 {
                cross += tone[i] * tone[i - 1].conj() * z.norm_sqr();
            }
            x[i] = z * win[i];
        }
        if n < N {
            break;
        }
        fft.process(&mut x);
        let row = b * H / (SAMPLES / N);
        rows[row] += 1;
        for i in 0..N {
            let p = x[(i + N / 2) % N].norm_sqr() / norm;
            spectrum[i] += p;
            block_sum[i] += p;
            image[row * W + i / (N / W)] += p;
        }
        if b + 1 == SAMPLES / N || (b + 1) * H / (SAMPLES / N) != row {
            let k = block_sum
                .iter()
                .enumerate()
                .max_by(|a, b| a.1.total_cmp(b.1))
                .unwrap()
                .0;
            let start = (b + 1 - rows[row]) * N;
            track.push((
                (start + rows[row] * N / 2) as f64 / FS,
                Some((k as f64 - N as f64 / 2.) * FS / N as f64),
                FS / N as f64,
            ));
            injected.push((start as f64 / FS, 62500., cross.arg() * FS / TAU));
            block_sum.fill(0.);
            cross = C::default();
            peak = f64::max(peak, group_peak / (rows[row] * N) as f64);
            group_peak = 0.;
        }
    }
    let mut tail = [0; 150];
    read(&mut tail)?;
    if reader.read(&mut [0]).map_err(|e| e.to_string())? != 0
        || format!("{:x}", sha.finalize()) != HASH
    {
        return Err("WAV SHA-256 mismatch or trailing data".into());
    }
    for v in &mut spectrum {
        *v /= (SAMPLES / N) as f64
    }
    for (i, v) in image.iter_mut().enumerate() {
        *v /= (rows[i / W] * (N / W)) as f64
    }
    let total = (sums[2] + sums[3]) as f64;
    let count = SAMPLES as f64;
    let a = 0.1 * (total / count).sqrt();
    let peak_bin = spectrum
        .iter()
        .enumerate()
        .max_by(|a, b| a.1.total_cmp(b.1))
        .unwrap()
        .0;
    let meta = json!({"version":VERSION,"source":"1204-17-18.wav","sha256":{"input":HASH},
      "sample_rate_Hz":FS,"duration_s":count/FS,"samples":SAMPLES,"center_Hz":null,
      "interpretation":"relative L+jR only; R+jL reverses frequency sign","df_Hz":FS/N as f64,
      "fft_frames":SAMPLES/N,"unwindowed_tail":SAMPLES%N,"integrated_psd":spectrum.iter().sum::<f64>()*FS/N as f64,
      "peak_Hz":(peak_bin as f64-N as f64/2.)*FS/N as f64,
      "pcm_sums_l_r_ll_rr_lr":sums,"endpoint_counts":clipped,"peak_row_power_ratio":peak*count/total,
      "relative_simulation":{"shift_Hz":62500,"translated_ratio":power/total,
          "cw_Hz":62500,"cw_amplitude_rms":0.1,"cw_ratio":1.+(count*a*a+2.*a*projection.re)/total,
          "image_amplitude":0.1,"image_ratio":1.01+0.2*pseudo.re/total}});
    Ok(Analysis {
        meta,
        spectrum,
        image,
        track,
        injected,
    })
}
