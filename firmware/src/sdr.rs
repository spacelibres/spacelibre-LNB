//! SLIF format 2. No hardware access. A valid header alone never authorizes streaming.
use crate::ifd::{Mode, ADC_SPS};

pub const HEADER: usize = 64;
pub const PAIRS: u32 = 16384;
pub const IQ_SPS: u32 = (ADC_SPS / 4) as u32;
pub const PAYLOAD: usize = PAIRS as usize * 4;
pub const RECORD: usize = HEADER + PAYLOAD;
pub const TICKS: u64 = PAIRS as u64 * 4;

#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub struct Stamp {
    pub mode: Mode,
    pub slot: u8,
    pub epoch: u64,
    pub seq: u64,
    pub first: u64,
    pub ticks: u64,
    pub synchronized: bool,
    pub format: u8,
}

impl Stamp {
    /// Accept only complete, healthy science or isolated diagnostic headers.
    /// The caller must still verify payload length and stop on any failure.
    pub fn read(h: &[u8; HEADER]) -> Result<Self, &'static str> {
        let u64_at = |i: usize| u64::from_le_bytes(core::array::from_fn(|j| h[i + j]));
        let u32_at = |i: usize| u32::from_le_bytes(core::array::from_fn(|j| h[i + j]));
        if &h[..8] != b"SLIF\x02\x00\x40\x00" || !matches!(h[54], 1 | 2) || h[55] != 0 {
            return Err("format");
        }
        let mode = match h[53] {
            1 => Mode::V1,
            2 => Mode::V2,
            _ => return Err("revision"),
        };
        if !(1..=8).contains(&h[52]) || u64_at(8) == 0 {
            return Err("identity");
        }
        if u32_at(40) != PAIRS || u32_at(48) != IQ_SPS {
            return Err("geometry");
        }
        let synchronized = match u32_at(44) {
            0x0f => false,
            0x1f => true,
            _ => return Err("status"),
        };
        if u64_at(56) != 0 {
            return Err("loss");
        }
        let result = Self {
            mode,
            slot: h[52],
            epoch: u64_at(8),
            seq: u64_at(16),
            first: u64_at(24),
            ticks: u64_at(32),
            synchronized,
            format: h[54],
        };
        if result.first.checked_add(u64::from(PAIRS) - 1).is_none()
            || result
                .ticks
                .checked_add(result.stride() * (u64::from(PAIRS) - 1))
                .is_none()
        {
            return Err("wrap");
        }
        Ok(result)
    }

    pub const fn stride(self) -> u64 {
        if self.format == 2 {
            crate::ifd_adi::DECIMATION
        } else {
            4
        }
    }

    /// One file covers one uninterrupted epoch. The origin may be a mid-run cut.
    pub fn follows(self, prev: Self) -> bool {
        self.format == prev.format
            && self.mode == prev.mode
            && self.slot == prev.slot
            && self.epoch == prev.epoch
            && self.synchronized == prev.synchronized
            && prev.seq.checked_add(1) == Some(self.seq)
            && prev.first.checked_add(u64::from(PAIRS)) == Some(self.first)
            && prev.ticks.checked_add(self.stride() * u64::from(PAIRS)) == Some(self.ticks)
    }
}
