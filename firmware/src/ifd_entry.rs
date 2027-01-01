//! Slot observations and a separate design envelope. Never grants power or starts the ADC.
//! J3 measurements include U25 and its input-side loads. Aggregate other
//! slot rails separately. Use maxima over the same uninterrupted interval.

/// 2.55 kohm +/-0.1%, 25 ppm/K over 100 K. Lower edge of the
/// MAX17613A current-limit band, rounded down to whole milliamperes.
pub const LOAD_CEILING_MA: u32 = (4_500_000_u64 * 965 * 10_000 / (2550 * 1001 * 10_025)) as u32;

// R107/R108, ±0.1% initial, ±25 ppm/K over 100 K. In kΩ, 100 nA
// of leakage contributes 0.1 mV per kΩ. Round outward only at the end.
const fn ovlo_mv(sense_mv: u128, high: bool) -> u32 {
    const LOW: u128 = 999 * 9_975;
    const HIGH: u128 = 1001 * 10_025;
    const DEN: u128 = 10 * 1000 * 10_000;
    let top = 470 * if high { HIGH } else { LOW };
    let bottom = 59 * if high { LOW } else { HIGH };
    let base = sense_mv * (top + bottom) * DEN;
    let leak = top * bottom;
    let divisor = bottom * DEN;
    if high {
        (base + leak).div_ceil(divisor) as u32
    } else {
        ((base - leak) / divisor) as u32
    }
}

pub const TRIP_MV: [u32; 2] = [ovlo_mv(1470, false), ovlo_mv(1530, true)];
pub const RECOVERY_MV: [u32; 2] = [ovlo_mv(1420, false), ovlo_mv(1480, true)];
pub const REGULATOR_MAX_MV: u32 = 14_000;
pub const SLOT_MAX_MV: u32 = 12_960;

/// Conditional bound at the module pins. Include sensing lag and residual
/// conduction in total_ns, and ringing and all additional error in extra_uv.
/// Not valid for an unbounded step or a source that can backfeed the output.
pub fn surge_upper_uv(slew_mv_per_us: u32, total_ns: u32, extra_uv: u32) -> Option<u64> {
    if slew_mv_per_us == 0 || total_ns == 0 {
        return None;
    }
    let rise = u64::from(slew_mv_per_us) * u64::from(total_ns);
    Some(u64::from(TRIP_MV[1]) * 1000 + rise + u64::from(extra_uv))
}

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
            && self.max_mv <= SLOT_MAX_MV
            && self.peak_ma > 0
            && self.peak_ma <= LOAD_CEILING_MA
            && self.peak_ma <= 2100
            && self.abs_slew_ma_per_us <= 100
            && self.upper_mw() <= 25_000
    }
}
