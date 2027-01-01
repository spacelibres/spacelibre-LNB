//! Slot observations and a separate design envelope. Never grants power or starts the ADC.
//! J3 measurements include U25 and its input-side loads. Aggregate other
//! slot rails separately. Use maxima over the same uninterrupted interval.

/// The current setting and previously validated software ceiling are separate.
/// R110 = 2.49 kohm, 0.1% initial, 25 ppm/K over 100 K. Round outwards.
pub const SETI_OHM: u32 = 2490;
pub const LIMIT_MA: [u32; 2] = [
    (4_500_000_u64 * 965 * 10_000 / (SETI_OHM as u64 * 1001 * 10_025)) as u32,
    (4_500_000_u64 * 1035 * 10_000).div_ceil(SETI_OHM as u64 * 999 * 9975) as u32,
];
pub const LOAD_CEILING_MA: u32 = 1696;
const _: () = assert!(LOAD_CEILING_MA < LIMIT_MA[0] && LIMIT_MA[1] < 2100);
pub const SERIES_MOHM: [u32; 2] = [324, 336];

/// C220, C0G ±2%, 30 ppm/K over 100 K. TSTART in us, rounded out.
pub const TIMER_PF: u64 = 39_000;
pub const TIMER_US: [u64; 2] = [
    TIMER_PF * 98 * 997 * 1425 / (100 * 1000 * 5500),
    (TIMER_PF * 102 * 1003 * 1575).div_ceil(100 * 1000 * 4500),
];
// Conditional model only. Reserve 1 mA for leakage. While VIN - SW_OUT
// exceeds 400 mV, even a 230 milliohm switch allows the chosen floor.
const CHARGE_MA: u32 = LIMIT_MA[0] - 1;
const RESET_GAP_MV: u32 = 400;
const _: () = assert!(LIMIT_MA[0] * 230 <= RESET_GAP_MV * 1000);

/// Time to first timer reset, assuming a load bounded by
/// load_ma * min(VIN12_F / 5 V, 1). The charge-weighted mean voltage
/// lies between VIN12_F and SW_OUT. Bound each band's load at its top.
/// ramp_us covers the entire interval until guaranteed source current.
/// Not valid for arbitrary constant-power loads or fast current trips.
pub fn charge_upper_us(total_uf: u32, load_ma: u32, ramp_us: u32) -> Option<u64> {
    if !(1..=1000).contains(&total_uf) || load_ma >= CHARGE_MA {
        return None;
    }
    let mut elapsed = u64::from(ramp_us);
    for band in 1..=6 {
        let width_mv = if band == 6 {
            SLOT_MAX_MV - RESET_GAP_MV - 5000
        } else {
            1000
        };
        let demand_ma = (load_ma * band.min(5)).div_ceil(5);
        let budget_ma = CHARGE_MA - demand_ma;
        elapsed += u64::from((total_uf * width_mv).div_ceil(budget_ma));
    }
    Some(elapsed)
}

/// Upper bus voltage for one bounded SW_OUT pulse. At isolation, only C219
/// may keep feeding the bus. The 16 equal substeps use 1-x <= exp(-x).
/// Use the entire pulse, not just the time from OVLO trip to disconnect.
/// This ideal RC screen is independent of the observed power-chain gate.
pub fn damped_upper_uv(
    initial_mv: u32,
    pulse_mv: u32,
    duration_ns: u32,
    bus_min_uf: u32,
    local_max_uf: u32,
    extra_uv: u32,
) -> Option<u64> {
    if initial_mv > pulse_mv
        || pulse_mv > 60_000
        || duration_ns == 0
        || !(1..=1000).contains(&bus_min_uf)
        || !(1..=1000).contains(&local_max_uf)
    {
        return None;
    }
    let peak = u64::from(pulse_mv) * 1000;
    let mut bus = u64::from(initial_mv) * 1000;
    let bulk = u64::from(bus_min_uf);
    let local = u64::from(local_max_uf);
    let scale = 16 * u64::from(SERIES_MOHM[0]) * bulk;
    let step = u64::from(duration_ns).min(scale);
    for _ in 0..16 {
        bus += ((peak - bus) * step).div_ceil(scale);
    }
    let tail = ((peak - bus) * local).div_ceil(bulk + local);
    Some(bus + tail + u64::from(extra_uv))
}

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
