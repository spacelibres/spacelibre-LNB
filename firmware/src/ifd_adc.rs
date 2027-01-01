//! AD9699 Rev. B, cold-start transaction contract for the two routed lanes.
//! No board I/O. A matching trace is diagnostic evidence, never a run permit.
use crate::ifd_multiband::Bank;

/// Policy for replay of 24-bit, 1 MHz single-register transactions. The
/// monotonic timebase is shared with the U5 trace, not derived from SYSREF.
pub const FRAME_US: u64 = 24;
pub const DEADLINE_US: u64 = 100_000;

/// Table 31, in order, after every JESD link restart. Its 0x1262 pulse
/// conflicts with the value column of Table 45. Do not deploy unverified.
pub const RESTART: [(u16, u8); 7] = [
    (0x1228, 0x4f),
    (0x1228, 0x0f),
    (0x1222, 0),
    (0x1222, 4),
    (0x1222, 0),
    (0x1262, 8),
    (0x1262, 0),
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Access {
    Write,
    Read,
}

#[derive(Clone, Copy)]
pub enum Rule {
    Bits(u8, u8),
    Window,
}

pub struct Step {
    pub access: Access,
    pub address: u16,
    pub rule: Rule,
    pub wait_us: u64,
}

pub struct Sample {
    pub start_us: u64,
    pub end_us: u64,
    pub access: Access,
    pub address: u16,
    pub byte: u8,
}

impl Step {
    fn write(address: u16, byte: u8) -> Self {
        Self {
            access: Access::Write,
            address,
            rule: Rule::Bits(255, byte),
            wait_us: 0,
        }
    }

    fn read(address: u16, mask: u8, byte: u8) -> Self {
        Self {
            access: Access::Read,
            address,
            rule: Rule::Bits(mask, byte),
            wait_us: 0,
        }
    }

    fn after(mut self, us: u64) -> Self {
        self.wait_us = us;
        self
    }

    fn accepts(&self, s: &Sample, previous: u64) -> bool {
        if s.access != self.access
            || s.address != self.address
            || !s
                .start_us
                .checked_sub(previous)
                .is_some_and(|d| d >= self.wait_us)
            || !s
                .end_us
                .checked_sub(s.start_us)
                .is_some_and(|d| d >= FRAME_US)
            || s.end_us > DEADLINE_US
        {
            return false;
        }
        match self.rule {
            Rule::Bits(mask, value) => s.byte & mask == value,
            // Table 35. Reject every undocumented setup/hold combination.
            Rule::Window => match (s.byte >> 4, s.byte & 15) {
                (0..=8, 8) | (8, 0 | 9..=15) => true,
                _ => false,
            },
        }
    }
}

/// Immutable after validation, including the exact mixer words for this epoch.
pub struct Plan<'a>(&'a Bank);

impl<'a> Plan<'a> {
    pub fn new(b: &'a Bank) -> Option<Self> {
        match (
            b.count,
            b.mode,
            b.decimation,
            b.chip_decimation,
            b.filter,
            b.gt_divider,
        ) {
            (1, 1, 8, 3, 1, 16) | (2, 2, 16, 4, 2, 16) | (4, 3, 24, 11, 6, 12) => (),
            _ => return None,
        }
        for (i, &word) in b.words.iter().enumerate() {
            if i < b.count as usize {
                if word == 0
                    || word >= 1 << 48
                    || word == 1 << 47
                    || b.words[..i]
                        .iter()
                        .any(|&w| w == word || w + word == 1 << 48)
                {
                    return None;
                }
            } else if word != 0 {
                return None;
            }
        }
        Some(Self(b))
    }

    /// Second multiframe, 14 configuration bytes per physical lane, stripped
    /// of control characters. 0x0573[7:6] = 01 uses the unpacked field sum.
    pub fn ilas(&self) -> [[u8; 14]; 2] {
        let m = self.0.count * 2 - 1;
        [0, 1].map(|lane| {
            let sum = lane + 1 + 1 + m + 31 + m + 1 + 14 + 1 + 15 + 1;
            [0, 0, lane, 0x81, m, 31, m, 0x4e, 0x2f, 0x20, 0, 0, 0, sum]
        })
    }

    /// Call only after clock qualification and PDWN release, with SYNCINB
    /// asserted and U21 isolated. Stop at the first failed transaction.
    pub fn walk<E>(&self, mut emit: impl FnMut(Step) -> Result<(), E>) -> Result<(), E> {
        let w = Step::write;
        let r = Step::read;
        let b = self.0;
        // Read identity before allowing even a reset. Use the part-specific
        // 0xdf row, never the ambiguous 0xe2 reset column as a fallback.
        emit(r(3, 255, 3).after(5000))?;
        for (a, v) in [(12, 0x56), (13, 4), (4, 0xdf), (5, 0)] {
            emit(r(a, 255, v))?;
        }
        emit(w(0, 0x81))?;
        emit(r(0, 0x81, 0).after(5000))?;
        emit(w(0x571, 0x15))?;
        emit(r(0x571, 255, 0x15))?;
        // Stable fields are checked by a separate read. Open bits are
        // written with their reset values (Rev. B, p. 82).
        let set = |out: &mut dyn FnMut(Step) -> Result<(), E>, a, m, v| {
            out(w(a, v))?;
            out(r(a, m, v))
        };
        set(&mut emit, 0x5b0, 255, 0xfc)?;
        for (a, m, v) in [
            (8, 1, 1),
            (2, 3, 0),
            (0x3f, 0x80, 0),
            (0x40, 255, 0x3f),
            (0x41, 255, 0),
            (0x42, 255, 255),
            (0x18a6, 1, 0),
            (0x18e3, 0x40, 0),
            (0x18e6, 255, 0),
            (0x108, 7, 0),
            (0x11c, 3, 3),
            (0x11e, 3, 3),
            (0x11b, 1, 1),
            (0x120, 0x5e, 0),
            (0x1ff, 1, 0),
            (0x550, 15, 0),
        ] {
            emit(r(a, m, v))?;
        }
        set(&mut emit, 0x300, 0x93, 0x10)?; // hold PAWs, immediate updates
        set(&mut emit, 0x200, 0x2f, b.mode)?;
        set(&mut emit, 0x201, 15, b.chip_decimation)?;
        for i in 0..b.count {
            let base = 0x310 + u16::from(i) * 0x20;
            set(&mut emit, base, 0x7f, b.filter)?;
            set(&mut emit, base + 4, 255, 0)?;
            set(&mut emit, base + 5, 15, 0)?;
            for j in 0..6 {
                set(
                    &mut emit,
                    base + 6 + j,
                    255,
                    (b.words[i as usize] >> (8 * j)) as u8,
                )?;
            }
            for j in 0..6 {
                emit(r(base + 13 + j, 255, 0))?; // reset phase offset
            }
            emit(r(base + 23, 1, 0))?; // no test source
        }
        let [lane0, lane1] = self.ilas();
        for (a, m, v) in [
            (0x55a, 15, 1),
            (0x561, 7, 1),
            (0x56e, 0xf0, 0),
            (0x570, 255, 255),
            (0x572, 0xf6, 0),
            (0x573, 255, 0x40),
            (0x578, 31, 0),
            (0x580, 255, 0),
            (0x581, 15, 0),
            (0x583, 31, 0),
            (0x584, 31, 1),
            (0x58b, 0x9f, lane0[3]),
            (0x58c, 255, lane0[4]),
            (0x58d, 31, lane0[5]),
            (0x58e, 255, lane0[6]),
            (0x58f, 0xdf, lane0[7]),
            (0x590, 255, lane0[8]),
            (0x5b2, 0x77, 0x10),
            (0x5bf, 255, 0),
        ] {
            set(&mut emit, a, m, v)?;
        }
        emit(r(0x591, 31, 0))?;
        emit(r(0x592, 0x9f, 0))?;
        emit(r(0x5b0, 255, 0xfc))?;
        // Consecutive writes. Never attempt to read the intervening pulses
        // back as persistent state, or to clear a new loss during capture.
        emit(w(0x571, 0x14))?;
        for (a, v) in RESTART {
            emit(w(a, v))?;
        }
        // One millisecond is a review guard, not a guaranteed lock time.
        emit(r(0x56f, 0x88, 0x80).after(1000))?;
        for (a, m, v) in [
            (0x571, 255, 0x14),
            (0x1228, 255, 15),
            (0x1222, 255, 0),
            (0x1262, 255, 0),
            (0x5b0, 255, 0xfc),
            (0x5b2, 0x77, 0x10),
            (0x5a0, 255, lane0[13]),
            (0x5a1, 255, lane1[13]),
        ] {
            emit(r(a, m, v))?;
        }
        // U5 continues to drive SYSREF. Reset flags with input disabled,
        // verify zero, then arm both LMFC and NCO for a single accepted edge.
        set(&mut emit, 0x121, 15, 0)?;
        set(&mut emit, 0x122, 15, 0)?;
        emit(w(0x120, 0x40))?;
        set(&mut emit, 0x120, 0x5e, 0)?;
        emit(r(0x12a, 255, 0))?;
        set(&mut emit, 0x300, 0x93, 3)?;
        emit(w(0x120, 4))?;
        // At least two nominal SYSREF periods before disabling capture.
        let guard = (256 * u64::from(b.decimation)).div_ceil(2950);
        emit(w(0x120, 0).after(guard))?;
        emit(r(0x120, 0x5e, 0))?;
        emit(r(0x12a, 255, 1))?;
        emit(r(0x300, 0x93, 2))?;
        emit(Step {
            access: Access::Read,
            address: 0x128,
            rule: Rule::Window,
            wait_us: 0,
        })?;
        emit(r(0x11b, 1, 1))?;
        emit(r(0x56f, 0x88, 0x80))
    }

    /// The first mismatched, missing or extra bus event rejects the trace.
    /// Time zero is U5 reset release. Neither an ILAS check nor this result
    /// proves SPI ownership, safe board power, or SYSREF alignment in U6.
    pub fn check(&self, samples: &[Sample], clock_end: u64) -> Result<(), usize> {
        let mut previous = clock_end;
        let mut i = 0;
        self.walk(|step| {
            let s = samples.get(i).ok_or(i)?;
            if !step.accepts(s, previous) {
                return Err(i);
            }
            previous = s.end_us;
            i += 1;
            Ok(())
        })?;
        if i != samples.len() {
            return Err(i);
        }
        Ok(())
    }
}
