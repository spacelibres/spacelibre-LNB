//! AD9699 Rev. B review calculations only. No bus operations or start permission.
use crate::ifd::{Mode, REF_HZ};

pub const ADC_HZ: u64 = REF_HZ * 118;
pub const PHASE: u64 = 1 << 48;
pub const DECIMATION: u64 = 8;
pub const LANES: u64 = 2;
pub const IQ_HZ: u64 = ADC_HZ / DECIMATION;
pub const LINE_RATE: u64 = IQ_HZ * 2 * 16 * 10 / (8 * LANES);

#[derive(Debug, PartialEq, Eq)]
pub struct Tuning {
    pub rf_hz: u64,
    pub lo_hz: u64,
    pub if_hz: u64,
    pub image_hz: u64,
    pub ftw: u64,
    /// Signed programmed mixer frequency minus the requested frequency, times 2^48, in Hz.
    pub nco_error: i64,
}

pub fn plan(mode: Mode, slot: u8) -> Option<Tuning> {
    let input = mode.plan(slot)?;
    let image_hz = ADC_HZ - input.if_hz;
    // Fig. 83 mixes by exp(-j theta). Keep the negative-frequency alias of the
    // positive RF spectrum to preserve sideband order throughout zone 2.
    let magnitude = image_hz / REF_HZ;
    let ratio = ADC_HZ / REF_HZ;
    let nearest = (magnitude * PHASE + ratio / 2) / ratio;
    let remainder = (magnitude * PHASE) as i64 - (nearest * ratio) as i64;
    Some(Tuning {
        rf_hz: input.rf_hz,
        lo_hz: input.lo_hz,
        if_hz: input.if_hz,
        image_hz,
        ftw: PHASE - nearest,
        nco_error: remainder * REF_HZ as i64,
    })
}
