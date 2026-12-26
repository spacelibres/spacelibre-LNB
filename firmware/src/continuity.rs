//! A4 lock qualification and receiver block continuity. No register I/O.
use crate::locked;

/// ADMV4640 Rev B tables 14 and 29. Verify both before trusting MUXOUT.
pub const LOCK_SETUP: [(u16, u8); 2] = [(0x103, 1), (0x24e, 1)];

#[derive(Default)]
pub struct LockGate {
    previous: Option<u64>,
}

impl LockGate {
    /// Call on every scheduled observation. Invalidate on each retune, missed
    /// observation, power/ownership change or latched MUXOUT low edge.
    pub fn observe(
        &mut self,
        epoch: u64,
        status: Option<u8>,
        mux_high: bool,
        setup_verified: bool,
        uninterrupted: bool,
    ) -> bool {
        let good = status.is_some_and(locked) && mux_high && setup_verified && uninterrupted;
        let qualified = good && self.previous == Some(epoch);
        self.previous = good.then_some(epoch);
        qualified
    }
}

/// Counter and timestamp are independent, expressed in ADC sample periods.
/// Phase is accumulated (unwrapped) at the first sample, in microcycles.
pub struct Block {
    pub first: u64,
    pub count: u32,
    pub time: u64,
    pub epoch: u64,
    pub phase: i64,
    pub predicted_advance: i64,
    pub bound: u32,
}

#[derive(Debug, PartialEq, Eq)]
pub enum State {
    Invalid,
    Acquire,
    Gap,
    Uncertain,
    Slip(i64),
    Track,
}

#[derive(Default)]
pub struct Tracker {
    anchor: Option<(u64, u64, u64, i64)>,
}

impl Tracker {
    /// A break never splices or modifies samples. A slip is only a candidate.
    pub fn push(&mut self, b: Block, qualified: bool, phase_valid: bool) -> State {
        let old = self.anchor.take();
        let n = u64::from(b.count);
        let (Some(end), Some(next)) = (b.first.checked_add(n), b.time.checked_add(n)) else {
            return State::Invalid;
        };
        if !qualified || !phase_valid || n == 0 {
            return State::Invalid;
        }
        self.anchor = Some((end, next, b.epoch, b.phase));
        let Some((first, time, epoch, phase)) = old else {
            return State::Acquire;
        };
        if epoch != b.epoch {
            return State::Acquire;
        }
        if first != b.first || time != b.time {
            return State::Gap;
        }
        let delta = i128::from(b.phase) - i128::from(phase) - i128::from(b.predicted_advance);
        let k = (delta + 500_000).div_euclid(1_000_000);
        if b.bound >= 500_000 || (delta - k * 1_000_000).abs() > i128::from(b.bound) {
            self.anchor = None;
            State::Uncertain
        } else if k != 0 {
            self.anchor = None;
            // Three i64 operands divided by one million always fit in i64.
            State::Slip(k as i64)
        } else {
            State::Track
        }
    }
}
