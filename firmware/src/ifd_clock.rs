//! HMC7044B Rev. 0, cold initialization only. Evidence replay, no bus access.
//! Reset defaults allow three consecutive full writes before any SDATA read.
//! Verify them independently. Later updates require write and readback.
use crate::ifd_aux::{CLOCK_TEST, SDATA_OD};
use crate::ifd_multiband::Bank;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Op {
    ColdWrite(u16),
    Program(u16),
    Read(u16),
    Pins,
    Sleep,
}

#[derive(Clone, Copy)]
pub struct Step {
    pub op: Op,
    pub mask: u8,
    pub value: u8,
    /// Minimum interval after the previous observation, before this action.
    pub delay_us: u32,
    pub latest_us: u64,
}

impl Step {
    fn write(address: u16, mask: u8, value: u8) -> Self {
        Self {
            latest_us: DEADLINE_US,
            op: Op::Program(address),
            mask,
            value,
            delay_us: 0,
        }
    }

    fn read(address: u16, mask: u8, value: u8) -> Self {
        Self {
            latest_us: DEADLINE_US,
            op: Op::Read(address),
            mask,
            value,
            delay_us: 0,
        }
    }

    fn pins(mask: u8, value: u8) -> Self {
        Self {
            latest_us: DEADLINE_US,
            op: Op::Pins,
            mask,
            value,
            delay_us: 0,
        }
    }

    fn after(mut self, delay_us: u32) -> Self {
        self.delay_us = delay_us;
        self
    }

    /// At 1 MHz, include a separate read before any masked update.
    pub fn min_duration_us(&self) -> u64 {
        match self.op {
            Op::ColdWrite(_) | Op::Read(_) => FRAME_US,
            Op::Program(_) if self.mask == 0xff => 2 * FRAME_US,
            Op::Program(_) => 3 * FRAME_US,
            Op::Pins | Op::Sleep => 0,
        }
    }

    pub fn accepts(&self, sample: Sample, previous_end: u64) -> bool {
        let pins = matches!(self.op, Op::Pins | Op::Sleep);
        sample.action == self.op
            && (!pins || sample.byte <= 3)
            && sample.byte & self.mask == self.value
            && sample
                .start_us
                .checked_sub(previous_end)
                .is_some_and(|d| d >= u64::from(self.delay_us))
            && sample
                .end_us
                .checked_sub(sample.start_us)
                .is_some_and(|d| d >= self.min_duration_us())
            && sample.end_us <= self.latest_us
            && sample.end_us <= DEADLINE_US
    }
}

/// Times from hardware reset release, using an independent monotonic clock.
/// Pins = lock + 2*phase. Sleep = F_CLK_WAKE + 2*GPIO3 at the U5 pad.
/// These require independent observations. U6 cannot read back U24.Y.
pub struct Sample {
    pub action: Op,
    pub byte: u8,
    pub start_us: u64,
    pub end_us: u64,
}

/// Watchdog policy, not a guaranteed PLL lock time.
pub const DEADLINE_US: u64 = 100_000;
pub const FRAME_US: u64 = 24;
pub const PG_HOLD_US: u64 = 100_000;
pub const STABLE_US: u64 = 10_000;
pub const RAMP_LIMIT_US: u64 = 200_000;

/// Table 2 maxima in VCC pin-group order, *all circuits* envelope.
/// Not a four-output estimate or a measurement of simultaneous currents.
pub const MAX_MA: [u16; 9] = [225, 250, 37, 500, 125, 80, 80, 500, 500];
pub const OUTPUT_MA: u16 = 1000;
pub const CH3_NAMEPLATE_MA: u16 = 4000;
pub const OTHER_MAX_MA: u16 =
    MAX_MA[1] + MAX_MA[2] + MAX_MA[3] + MAX_MA[4] + MAX_MA[5] + MAX_MA[6] + MAX_MA[7] + MAX_MA[8];
/// ADC analog, driver and SPI supplies via U13, plus AVDD3 via U14.
/// Does not include LDO ground current, level translators, pulls or startup.
pub const CH3_SUBTOTAL_UA: u32 = OTHER_MAX_MA as u32 * 1000 + 483_900 + 33_500 + 996 + 62_570;

/// A recorded interval ending at elapsed_us from ANALOG_EN. Voltage
/// extrema cover U5.10 (index 0) and the envelope across U5 VCC2..9
/// (index 1) independently, including uncertainty over the whole interval.
/// Flags 0..6 are slot grant, digital PG, analog enable, reference, RESET
/// asserted, no latched fault, and preloaded bus controls. Bit 7 is ANA_PG.
/// U6 has no local rail ADC. Never synthesize these extrema from ANA_PG.
pub struct Interval {
    pub elapsed_us: u64,
    pub flags: u8,
    pub min_uv: [u32; 2],
    pub max_uv: [u32; 2],
}

/// The last interval ends at the proposed RESET release. Fail closed at
/// the first bad index. Intervals before PG must show a fresh low level.
pub fn qualify(rail: &[Interval]) -> Result<(), usize> {
    let mut pg = None;
    let mut last = 0;
    let mut stable_since = None;
    let mut ready = [false; 2];
    for (i, x) in rail.iter().enumerate() {
        if (i == 0 && (x.elapsed_us != 0 || x.flags != 0x7f))
            || (i > 0 && x.elapsed_us <= last)
            || x.elapsed_us > RAMP_LIMIT_US
            || x.flags & 0x7f != 0x7f
        {
            return Err(i);
        }
        for (k, valid) in ready.iter_mut().enumerate() {
            if x.min_uv[k] > x.max_uv[k] || x.max_uv[k] > 3_465_000 {
                return Err(i);
            }
            let in_range = x.min_uv[k] >= 3_135_000;
            if *valid && !in_range {
                return Err(i);
            }
            *valid = in_range;
        }
        if pg.is_some() && ready == [true; 2] {
            stable_since.get_or_insert(last);
        }
        if x.flags & 0x80 != 0 {
            pg.get_or_insert(x.elapsed_us);
        } else if pg.is_some() {
            return Err(i);
        }
        last = x.elapsed_us;
    }
    if !pg.is_some_and(|edge| last - edge >= PG_HOLD_US)
        || !stable_since.is_some_and(|edge| last - edge >= STABLE_US)
    {
        return Err(rail.len());
    }
    Ok(())
}

/// Differential, purely resistive sensitivity points [Z0, Rt, numerator,
/// denominator] for Gamma at the ADC. The 18 kOhm parallel load is typical.
/// No pad, via, capacitive, package or frequency-dependent model.
pub fn termination_grid() -> [[i32; 4]; 9] {
    let mut rows = [[0; 4]; 9];
    for (i, row) in rows.iter_mut().enumerate() {
        let z = [90, 100, 110][i / 3];
        let r = [99, 100, 101][i % 3];
        let a = 18_000 * r;
        let b = z * (18_000 + r);
        *row = [z, r, a - b, a + b];
    }
    rows
}

pub struct Plan {
    sysref: u16,
    gt: u16,
}

impl Plan {
    pub fn new(b: &Bank) -> Option<Self> {
        match (b.count, b.decimation, b.gt_divider) {
            (1, 8, 16) | (2, 16, 16) | (4, 24, 12) => Some(Self {
                sysref: 128 * u16::from(b.decimation),
                gt: u16::from(b.gt_divider),
            }),
            _ => None,
        }
    }

    pub fn sysref_divider(&self) -> u16 {
        self.sysref
    }

    /// Stops on the first rejected observation. Stay muted until the final
    /// phase/lock and channel checks. Caller must reset U5 on any failure.
    pub fn walk<E>(&self, mut step: impl FnMut(Step) -> Result<(), E>) -> Result<(), E> {
        let w = Step::write;
        let r = Step::read;
        let sleep = |value| Step {
            op: Op::Sleep,
            ..Step::pins(3, value)
        };
        // Capture at t=0, without delaying the first bus transaction.
        step(Step {
            latest_us: 0,
            ..sleep(2)
        })?;
        // After a qualified hard reset these reserved bits are zero. Stop
        // all seven pairs first. Mute alone leaves the dividers running.
        // No SDATA read until open-drain mode has been explicitly written.
        for (address, value, latest_us) in [(4, 0, 32), (1, 8, 64), (0x54, SDATA_OD, 96)] {
            step(Step {
                op: Op::ColdWrite(address),
                mask: 0xff,
                value,
                delay_us: 0,
                latest_us,
            })?;
        }
        for (address, mask, value) in [(4, 0x7f, 0), (1, 0xdf, 8), (0x54, 3, SDATA_OD)] {
            step(Step {
                latest_us: 192,
                ..r(address, mask, value)
            })?;
        }
        // UG-2356: SPI remains active during GPIO3 sleep. Keep GPI3
        // enabled even after waking up. Never drive this pad from GPO3.
        step(r(0x48, 0x1f, 9))?;
        step(r(0x52, 1, 0))?;
        for i in 0..14 {
            step(w(0xc8 + 10 * i, 0xef, 0))?;
        }
        // U5.32 has no PLL1 loop. SPI stays accessible in GPIO3 sleep
        // (UG-2356). Apply Table 76 and verify PLL1 off before waking.
        for (address, value) in [(0x9f, 0x4d), (0xa0, 0xdf), (0xa5, 6), (0xa8, 6), (0xb0, 4)] {
            step(w(address, 0xff, value))?;
        }
        step(w(3, 1, 0))?;
        step(r(4, 0x7f, 0))?;
        step(sleep(2))?;
        // Observe the request and actual low level, then wait a board
        // guard interval. This is not a guaranteed internal wake time.
        step(sleep(1))?;
        step(r(0x48, 0x1f, 9).after(20))?;
        step(r(0x52, 1, 0))?;
        step(r(3, 1, 0))?;
        // Table 23. Both the legacy part and B initially identify as 045201.
        for change in 0..=1 {
            if change == 1 {
                step(w(7, 1, 1))?;
            }
            step(r(0x78, 0xff, 1 + 2 * change))?;
            step(r(0x79, 0xff, 0x52))?;
            step(r(0x7a, 0xff, 4))?;
        }
        for a in [0x46, 0x47, 0x49] {
            step(w(a, 1, 0))?;
        }
        for a in [0x50, 0x51, 0x53] {
            step(w(a, 1, 0))?;
        }
        step(w(5, 0xff, 0))?;
        for a in 0x0a..=0x0d {
            step(w(a, 1, 0))?;
        }
        step(w(0x0e, 0x1f, 5))?;
        for a in 0x39..=0x3b {
            step(w(a, 1, 0))?;
        }
        step(w(3, 0x3f, 0x2e))?;
        step(w(0x32, 1, 1))?;
        step(w(0x33, 0xff, 1))?;
        step(w(0x34, 15, 0))?;
        step(w(0x35, 0xff, 118))?;
        step(w(0x36, 0xff, 0))?;
        step(w(0x37, 15, 15))?;
        // Table 59: no N-pulse for LVDS. Use continuous, async + reseed.
        step(w(0x5a, 7, 7))?;
        step(w(0x5b, 7, 2))?;
        let [lo, hi] = self.sysref.to_le_bytes();
        step(w(0x5c, 0xff, lo))?;
        step(w(0x5d, 15, hi))?;
        // All 14 were disabled while asleep. Configure only the four in use.
        for i in 0..4 {
            let base = 0xc8 + i * 10;
            let [lo, hi] = [1, self.sysref, self.gt, self.sysref][i as usize].to_le_bytes();
            step(w(base + 1, 0xff, lo))?;
            step(w(base + 2, 15, hi))?;
            step(w(base + 3, 31, 0))?;
            step(w(base + 4, 31, 0))?;
            step(w(base + 7, 3, 0))?;
            step(w(base + 8, 0xfb, if i == 0 { 1 } else { 0x10 }))?;
            step(w(base, 0xef, 0xc1))?;
        }
        for ([a, b], pins) in CLOCK_TEST.into_iter().zip([2, 1, 0]) {
            step(w(0x50, 0xff, a))?;
            step(w(0x51, 0xff, b))?;
            if pins != 0 {
                step(Step::pins(3, pins))?;
            }
        }
        step(sleep(1))?;
        step(w(4, 0x7f, 3))?;
        step(w(1, 0xdf, 10).after(10_000))?;
        step(w(1, 0xdf, 8))?;
        // Autotune must finish, then require both lock sources and the
        // SYSREF FSM done state (Table 29) before requesting a reseed.
        step(r(0x8e, 0x80, 0))?;
        step(r(0x7d, 1, 1))?;
        step(Step::pins(1, 1))?;
        step(r(0x91, 0x1f, 2))?;
        step(w(1, 0xdf, 0x88))?;
        step(w(1, 0xdf, 8))?;
        let wait = (6 * u32::from(self.sysref)).div_ceil(2950);
        step(r(0x91, 0x1f, 2).after(wait))?;
        step(r(0x7d, 0x17, 5))?;
        step(Step::pins(3, 3))?;
        step(r(4, 0x7f, 3))?;
        for i in 0..14 {
            step(r(0xc8 + i * 10, 0xef, if i < 4 { 0xc1 } else { 0 }))?;
        }
        step(r(0x48, 0x1f, 9))?;
        step(r(0x52, 1, 0))?;
        step(r(3, 0x3f, 0x2e))?;
        step(sleep(1))?;
        step(w(1, 0xdf, 0))?;
        step(r(0x7d, 0x17, 5))?;
        step(Step::pins(3, 3))
    }
}
