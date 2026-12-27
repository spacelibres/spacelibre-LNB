//! Integer reference for the proposed FPGA datapath. Not a real-time capture implementation.
use crate::profile;
use spacelibre_lnb::ifd::Mode;
use std::f64::consts::TAU;

const MID: usize = 96;
const N: usize = 2 * MID + 1;
const PERIOD: usize = 59;

pub struct Kernel {
    pub lo: [[i32; 2]; PERIOD],
    pub taps: [i32; N],
}

impl Kernel {
    pub fn build() -> Self {
        let lo = std::array::from_fn(|k| {
            let a = TAU * k as f64 / PERIOD as f64;
            [
                (65536.0 * a.cos()).round() as i32,
                (-65536.0 * a.sin()).round() as i32,
            ]
        });
        // Blackman window, cutoff Fs/8. Force symmetry, zeros and exact DC gain.
        let mut taps = [0; N];
        for d in 1..=MID {
            if d % 4 == 0 {
                continue;
            }
            let a = TAU * d as f64 / (2 * MID) as f64;
            let win = 0.42 + 0.5 * a.cos() + 0.08 * (2.0 * a).cos();
            let x = std::f64::consts::PI * d as f64;
            let h = (131072.0 * win * (x / 4.0).sin() / x).round() as i32;
            taps[MID - d] = h;
            taps[MID + d] = h;
        }
        taps[MID] = 131072 - taps.iter().sum::<i32>();
        Self { lo, taps }
    }
}

fn rounded(x: i64, bits: u32) -> i64 {
    let m = (x.abs() + (1i64 << (bits - 1))) >> bits;
    if x < 0 {
        -m
    } else {
        m
    }
}

pub struct Ddc {
    kernel: Kernel,
    phase: usize,
    step: usize,
    ring: [[i32; 2]; N],
    head: usize,
    count: u64,
    flag_left: usize,
}

impl Ddc {
    pub fn new(mode: Mode) -> Self {
        Self {
            kernel: Kernel::build(),
            phase: 0,
            step: profile::step(mode),
            ring: [[0; 2]; N],
            head: 0,
            count: 0,
            flag_left: 0,
        }
    }

    /// A normalized raw word has the signed code in bits 11:0, overrange in bit 15.
    pub fn push(&mut self, word: u16) -> Result<Option<[u16; 2]>, &'static str> {
        if word & 0x7000 != 0 {
            return Err("raw_reserved");
        }
        if word & 0x8000 != 0 {
            self.flag_left = N;
        }
        let x = i64::from(((word << 4) as i16) >> 4);
        self.ring[self.head] =
            self.kernel.lo[self.phase].map(|v| rounded(x * i64::from(v), 13) as i32);
        self.phase = (self.phase + self.step) % PERIOD;
        self.head = (self.head + 1) % N;
        let flag = self.flag_left != 0;
        self.flag_left = self.flag_left.saturating_sub(1);
        let n = self.count;
        self.count = self.count.checked_add(1).ok_or("counter")?;
        if n < (N - 1) as u64 || n % 4 != 0 {
            return Ok(None);
        }
        let mut sums = [0i64; 2];
        for j in 0..=MID {
            let tap = self.kernel.taps[j];
            if tap == 0 {
                continue;
            }
            let a = self.ring[(self.head + j) % N];
            let b = if j == MID {
                [0; 2]
            } else {
                self.ring[(self.head + N - 1 - j) % N]
            };
            for k in 0..2 {
                sums[k] += i64::from(tap) * i64::from(a[k] + b[k]);
            }
        }
        // Q17 with a factor of two for real-to-complex conversion.
        Ok(Some(sums.map(|s| {
            let y = rounded(s, 16);
            let z = y.clamp(-16384, 16383);
            ((z as u16) << 1) | u16::from(flag || z != y)
        })))
    }
}
