//! Post-configuration slot observations. Never grants power or starts the ADC.
//! J3 measurements include U25 and its input-side loads. Aggregate other
//! slot rails separately. Use maxima over the same uninterrupted interval.

/// 2.55 kohm +/-0.1%, 25 ppm/K over 100 K. Lower edge of the
/// MAX17613A current-limit band, rounded down to whole milliamperes.
pub const LOAD_CEILING_MA: u32 = (4_500_000_u64 * 965 * 10_000 / (2550 * 1001 * 10_025)) as u32;

#[derive(Clone, Copy)]
pub struct Window {
    pub min_mv: u32,
    pub max_mv: u32,
    pub peak_ma: u32,
    pub abs_slew_ma_per_us: u32,
    pub other_mw: u32,
    pub dig_pg_held: bool,
}

impl Window {
    // All terms are upper bounds. Divide only after the mV*mA product.
    // Even u32::MAX squared plus 999 fits u64, as does the final sum.
    pub fn upper_mw(self) -> u64 {
        let uw = u64::from(self.max_mv) * u64::from(self.peak_ma);
        uw.div_ceil(1000) + u64::from(self.other_mw)
    }

    pub fn within_limits(self) -> bool {
        self.dig_pg_held
            && 11_040 <= self.min_mv
            && self.min_mv <= self.max_mv
            && self.max_mv <= 12_960
            && self.peak_ma > 0
            && self.peak_ma <= LOAD_CEILING_MA
            && self.peak_ma <= 2100
            && self.abs_slew_ma_per_us <= 100
            && self.upper_mw() <= 25_000
    }
}
