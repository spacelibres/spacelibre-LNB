//! Offline profile for one physical AD9699 and two JESD204B lanes.
//! Frequencies and lane rates are exact ratios. No hardware writes.
use crate::ifd_adi::{ADC_HZ, PHASE};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Source {
    Lnb,
    External,
}

pub struct Bank {
    pub source: Source,
    pub count: u8,
    pub decimation: u8,
    pub mode: u8,
    pub chip_decimation: u8,
    pub filter: u8,
    pub gt_divider: u8,
    pub words: [u64; 4],
}

/// Real input. Only zones 1 and 2 are in the numerical contract.
/// Neither the RF switch nor the wideband jack provides anti-alias filtering.
pub fn bank(source: Source, centers: &[u64]) -> Option<Bank> {
    let (decimation, mode, chip_decimation, filter, gt_divider) = match centers.len() {
        1 => (8, 1, 3, 1, 16),
        2 => (16, 2, 4, 2, 16),
        4 => (24, 3, 11, 6, 12),
        _ => return None,
    };
    let mut words = [0; 4];
    for (i, &hz) in centers.iter().enumerate() {
        if hz == 0
            || hz >= ADC_HZ
            || hz == ADC_HZ / 2
            || source == Source::Lnb && !(1_850_000_000..=2_125_000_000).contains(&hz)
            || centers[..i].iter().any(|&f| f == hz || f == ADC_HZ - hz)
        {
            return None;
        }
        // Rounding a positive real frequency modulo Fs yields the signed
        // negative-frequency code in zone 2, with no floating point step.
        let scaled = (hz as u128) * (PHASE as u128) + (ADC_HZ / 2) as u128;
        words[i] = (scaled / ADC_HZ as u128) as u64;
    }
    Some(Bank {
        source,
        count: centers.len() as u8,
        decimation,
        mode,
        chip_decimation,
        filter,
        gt_divider,
        words,
    })
}

impl Bank {
    /// Number of serial bits per second per lane, including 8b/10b.
    pub fn lane_rate(&self) -> [u64; 2] {
        [
            ADC_HZ * 20 * u64::from(self.count),
            u64::from(self.decimation),
        ]
    }

    /// Payload only, no framing or DMA overhead.
    pub fn bytes_per_second(&self) -> [u64; 2] {
        [
            ADC_HZ * 4 * u64::from(self.count),
            u64::from(self.decimation),
        ]
    }
}
