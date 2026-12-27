//! IFD receive profiles. These describe nominal clocks, not a device driver.
use crate::{Channel, IF_MHZ};

pub const MHZ: u64 = 1_000_000;
pub const REF_HZ: u64 = 25 * MHZ;
pub const ADC_SPS: u64 = 59 * REF_HZ;
pub const PHASE: u64 = 1 << 32;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    V1,
    V2,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Plan {
    pub preset: u8,
    pub rf_hz: u64,
    pub lo_hz: u64,
    pub if_hz: u64,
    pub alias_hz: u64,
    pub nco_word: u32,
    /// Nominal residual in Hz multiplied by PHASE.
    pub error_num: i64,
}

impl Mode {
    /// Select by upstream hardware revision, independently of the Ku slot.
    pub fn plan(self, slot: u8) -> Option<Plan> {
        let rf_hz = u64::from(Channel::new(slot)?.midpoint_mhz()) * MHZ;
        let (preset, if_hz) = match self {
            Self::V1 => (0, u64::from(IF_MHZ) * MHZ),
            Self::V2 => (1, 2000 * MHZ),
        };
        let lo_hz = rf_hz - if_hz;
        let alias_hz = if_hz - ADC_SPS;
        // Third Nyquist zone. Wrap the negative shift for the positive exponential
        // of the TI reference design (SLAS969D, section 7.3.6.2.4).
        let target = (ADC_SPS - alias_hz) * PHASE;
        let word = (target + ADC_SPS / 2) / ADC_SPS;
        Some(Plan {
            preset,
            rf_hz,
            lo_hz,
            if_hz,
            alias_hz,
            nco_word: u32::try_from(word).ok()?,
            error_num: (word * ADC_SPS) as i64 - target as i64,
        })
    }
}
