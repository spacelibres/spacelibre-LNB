//! A4 local receiver supervisor. All observations come from the board or the
//! acquisition host. Missing measurements must never be replaced with timers.
use crate::{
    a4::interlock,
    continuity::{Block, LockGate, State, Tracker, LOCK_SETUP},
    Channel, A4_INITIAL_DSA, COLD_INIT,
};

/// The adapter owns chip select and SPI bit order. A failed transaction is fatal.
pub trait Registers {
    fn write(&mut self, addr: u16, data: u8) -> bool;
    fn read(&mut self, addr: u16) -> Option<u8>;
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Command {
    Poll,
    Stop,
    Local { slot: u8 },
    External,
}

impl Command {
    /// A single complete USB application payload, not a stream parser.
    pub fn parse(frame: &[u8]) -> Option<Self> {
        match frame {
            [1, 0, 0, 0] => Some(Self::Stop),
            [1, 1, slot @ 1..=8, 0] => Some(Self::Local { slot: *slot }),
            [1, 2, 0, 0] => Some(Self::External),
            [1, 3, 0, 0] => Some(Self::Poll),
            _ => None,
        }
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Inputs {
    pub now_us: u64,
    /// Fresh U7 readback. Never infer this from the external reference flag.
    pub clock: Option<crate::clock::Snapshot>,
    pub counter: Option<crate::clock::Counter>,
    pub cc_out1: bool,
    pub cc_out2: bool,
    pub cc_valid: bool,
    pub external: bool,
    pub rails_valid: bool,
    /// Independent evidence for the always-on G1 / J4 output.
    pub reference_valid: bool,
    /// Fresh confirmation at U2 REF_IN after connecting the internal branch.
    pub ref_in_valid: bool,
    pub on_applied: bool,
    pub mux_high: bool,
    pub lost_edge: bool,
    pub missed: bool,
    pub if_settled: bool,
    pub adc_locked: bool,
    /// A fresh, timestamped start event for this epoch, never a level from a previous run.
    pub sync_epoch: Option<u64>,
    pub fault: bool,
}

#[derive(Clone, Copy, Debug)]
pub struct Limits {
    pub startup_us: u64,
    pub lock_us: u64,
    pub settle_us: u64,
    pub max_poll_gap_us: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Phase {
    Off,
    Power,
    Enable,
    Lock,
    Settle,
    Arm,
    Stream,
    External,
    Fault,
    Feed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Reason {
    None,
    Command,
    Permission,
    Ownership,
    Supply,
    Reference,
    Clock,
    Bus,
    Timeout,
    LockLost,
    Sampling,
    Interruption,
    Inhibit,
    Overflow,
}

#[derive(Clone, Copy, Debug)]
pub struct Output {
    pub phase: Phase,
    pub reason: Reason,
    pub epoch: u64,
    pub slot: u8,
    pub rf_req: bool,
    pub rx_on: bool,
    pub mute: bool,
    /// True means drive CLK_OE_N low. Otherwise release the open drain.
    pub reference_feed: bool,
    /// Observation only. U5.1 is grounded, not controlled by this pin.
    pub j4_valid: bool,
    pub accept_samples: bool,
}

impl Output {
    pub fn status(self) -> [u8; 13] {
        let bits = (self.rf_req as u8)
            | ((self.rx_on as u8) << 1)
            | ((self.mute as u8) << 2)
            | ((self.reference_feed as u8) << 3)
            | ((self.accept_samples as u8) << 4)
            | ((self.j4_valid as u8) << 5);
        let mut out = [0; 13];
        out[..5].copy_from_slice(&[1, self.phase as u8, self.reason as u8, self.slot, bits]);
        out[5..].copy_from_slice(&self.epoch.to_le_bytes());
        out
    }
}

pub struct Receiver {
    limits: Limits,
    phase: Phase,
    reason: Reason,
    epoch: u64,
    slot: u8,
    external: bool,
    since: u64,
    last: Option<u64>,
    gate: LockGate,
    tracker: Tracker,
    block_ready: bool,
}

fn writes(bus: &mut impl Registers, plan: &[(u16, u8)]) -> bool {
    plan.iter().all(|&(a, d)| bus.write(a, d))
}

fn matches(bus: &mut impl Registers, plan: &[(u16, u8)]) -> bool {
    plan.iter().all(|&(a, d)| bus.read(a) == Some(d))
}

// Rev. B, register summary and Tables 11-14, 29. Require the known startup
// profile. Any change to its bias, masks or DSA requires a separate review.
fn profile(bus: &mut impl Registers) -> bool {
    // Bias writes 0x22B through 0x30E. Exclude the two reset commands,
    // the mutable lock policy and the DSA overwritten after cold start.
    matches(bus, &COLD_INIT[3..10])
        && matches(
            bus,
            &[
                (4, 0x40),
                (5, 0x46),
                (0x100, 0xdf),
                (0x101, 0xbf),
                (0x102, 0xff),
                (0x20b, 0x01),
                (0x214, 0x48),
                (0x22e, 0x0e),
                A4_INITIAL_DSA,
            ],
        )
}

impl Receiver {
    /// Start only after old commands and samples have been discarded.
    pub fn new(limits: Limits) -> Self {
        Self::resume(limits, 0)
    }

    /// Restore only the last allocated epoch after a control reset. The host
    /// must persist each new epoch before arming. Never restore lock or power.
    pub fn resume(limits: Limits, last_epoch: u64) -> Self {
        Self {
            limits,
            phase: Phase::Off,
            reason: Reason::None,
            epoch: last_epoch,
            slot: 0,
            external: false,
            since: 0,
            last: None,
            gate: LockGate::default(),
            tracker: Tracker::default(),
            block_ready: false,
        }
    }

    fn fail(&mut self, why: Reason) {
        self.phase = Phase::Fault;
        self.reason = why;
        self.gate = LockGate::default();
    }

    fn enter(&mut self, phase: Phase, now: u64) {
        self.phase = phase;
        self.since = now;
    }

    fn progress(&mut self, cmd: Command, i: Inputs, bus: &mut impl Registers) {
        use Phase::*;
        if cmd == Command::Stop {
            *self = Self {
                epoch: self.epoch,
                ..Self::new(self.limits)
            };
            return;
        }
        if self.phase == Fault || (self.phase == Off && cmd == Command::Poll) {
            return;
        }
        if self.limits.startup_us == 0
            || self.limits.lock_us == 0
            || self.limits.settle_us == 0
            || self.limits.max_poll_gap_us == 0
        {
            return self.fail(Reason::Timeout);
        }
        if i.fault {
            return self.fail(Reason::Inhibit);
        }
        if !i.clock.is_some_and(crate::clock::Snapshot::valid)
            || i.counter.and_then(crate::clock::Counter::micros) != Some(i.now_us)
        {
            return self.fail(Reason::Clock);
        }
        if !i.cc_valid || i.cc_out1 {
            return self.fail(Reason::Permission);
        }
        if i.missed
            || self
                .last
                .is_some_and(|t| i.now_us <= t || i.now_us - t > self.limits.max_poll_gap_us)
        {
            return self.fail(Reason::Interruption);
        }
        self.last = Some(i.now_us);
        if self.phase != Off && self.external != i.external {
            return self.fail(Reason::Ownership);
        }
        if !matches!(self.phase, Off | Power) {
            if !i.rails_valid {
                return self.fail(Reason::Supply);
            }
            if !i.reference_valid || (self.phase != Feed && !i.ref_in_valid) {
                return self.fail(Reason::Reference);
            }
        }
        if self.phase == Stream && i.lost_edge {
            return self.fail(Reason::LockLost);
        }
        // A start event is a pulse. A premature assertion held until Arm
        // cannot authorize capture. Superseded epochs do not grant permission.
        if cmd != Command::Poll && i.sync_epoch.is_some() {
            return self.fail(Reason::Sampling);
        }
        if matches!(self.phase, Power | Feed | Enable | Lock | Settle)
            && i.sync_epoch == Some(self.epoch)
        {
            return self.fail(Reason::Sampling);
        }
        if cmd != Command::Poll {
            let (slot, external) = match cmd {
                Command::Local { slot } => (slot, false),
                Command::External => (0, true),
                _ => return self.fail(Reason::Command),
            };
            if external != i.external {
                return self.fail(Reason::Ownership);
            }
            let cold = self.phase == Off;
            if !cold && (self.phase != Stream || external) {
                return self.fail(Reason::Command);
            }
            let Some(epoch) = self.epoch.checked_add(1) else {
                return self.fail(Reason::Overflow);
            };
            self.epoch = epoch;
            self.slot = slot;
            self.external = external;
            self.gate = LockGate::default();
            // Return to the caller first, so capture is stopped and MUTE applied
            // before any register write, including during a warm retune.
            return self.enter(if cold { Power } else { Enable }, i.now_us);
        }
        let age = i.now_us - self.since;
        let timeout = match self.phase {
            Power | Feed | Enable => self.limits.startup_us,
            Lock => self.limits.lock_us,
            Settle | Arm => self.limits.settle_us,
            _ => u64::MAX,
        };
        if age >= timeout {
            return self.fail(Reason::Timeout);
        }
        match self.phase {
            Power => {
                if !(i.rails_valid && i.reference_valid) {
                    return;
                }
                self.enter(Feed, i.now_us);
            }
            Feed => {
                if !i.ref_in_valid {
                    return;
                }
                if i.external {
                    return self.enter(External, i.now_us);
                }
                if !writes(bus, &COLD_INIT)
                    || !writes(bus, &[A4_INITIAL_DSA])
                    || !matches(bus, &COLD_INIT[2..3])
                    || !profile(bus)
                {
                    return self.fail(Reason::Bus);
                }
                self.enter(Enable, i.now_us);
            }
            Enable => {
                if !i.on_applied {
                    return;
                }
                let Some(channel) = Channel::new(self.slot) else {
                    return self.fail(Reason::Command);
                };
                let plan = channel.tuning_writes();
                if !profile(bus)
                    || !writes(bus, &LOCK_SETUP)
                    || !matches(bus, &LOCK_SETUP)
                    || !writes(bus, &plan)
                    || !matches(bus, &plan)
                {
                    return self.fail(Reason::Bus);
                }
                self.enter(Lock, i.now_us);
            }
            Lock | Settle | Arm | Stream => {
                if !i.on_applied {
                    return self.fail(Reason::Clock);
                }
                if !matches(bus, &LOCK_SETUP) {
                    return self.fail(Reason::Bus);
                }
                let Some(status) = bus.read(0x24d) else {
                    return self.fail(Reason::Bus);
                };
                let qualified =
                    self.gate
                        .observe(self.epoch, Some(status), i.mux_high, true, !i.lost_edge);
                if self.phase == Lock {
                    if qualified {
                        self.enter(Settle, i.now_us)
                    }
                    return;
                }
                if !qualified {
                    return self.fail(Reason::LockLost);
                }
                if self.phase == Settle {
                    if i.if_settled && i.adc_locked {
                        self.enter(Arm, i.now_us)
                    }
                    return;
                }
                if !i.if_settled || !i.adc_locked {
                    return self.fail(Reason::Sampling);
                }
                if self.phase == Arm && i.sync_epoch == Some(self.epoch) {
                    self.enter(Stream, i.now_us);
                }
            }
            Off | External | Fault => {}
        }
    }

    /// Invoke on each observation, including while USB is idle. On any fault
    /// apply the returned safe pins immediately. Stop is required before restart.
    pub fn step(&mut self, frame: &[u8], i: Inputs, bus: &mut impl Registers) -> Output {
        use Phase::*;
        match Command::parse(frame) {
            None if self.phase == Fault => {}
            None => self.fail(Reason::Command),
            Some(c) => self.progress(c, i, bus),
        }
        let powered = !matches!(self.phase, Off | Fault);
        let enabled = matches!(self.phase, Enable | Lock | Settle | Arm | Stream);
        let locked = matches!(self.phase, Settle | Arm | Stream);
        let local = interlock(
            (i.cc_out1 as u8)
                | ((i.cc_out2 as u8) << 1)
                | ((i.external as u8) << 4)
                | ((powered as u8) << 5)
                | ((enabled as u8) << 6)
                | ((locked as u8) << 7),
        );
        let accept_samples =
            self.phase == Stream && !local.mcu_mute && i.adc_locked && i.if_settled;
        self.block_ready = accept_samples;
        if !accept_samples {
            self.tracker = Tracker::default();
        }
        Output {
            phase: self.phase,
            reason: self.reason,
            epoch: self.epoch,
            slot: self.slot,
            rf_req: local.rf_req,
            rx_on: local.mcu_on,
            mute: local.mcu_mute,
            reference_feed: local.rf_req
                && self.phase != Power
                && i.rails_valid
                && i.reference_valid,
            j4_valid: i.reference_valid,
            accept_samples,
        }
    }

    /// Consume at most one completed block per observation. Its epoch must
    /// originate at the acquisition source, not be relabelled on receipt.
    pub fn check_block(&mut self, block: Block, phase_valid: bool) -> State {
        let qualified = self.block_ready && block.epoch == self.epoch;
        self.block_ready = false;
        self.tracker.push(block, qualified, phase_valid)
    }
}

/// Local output requests only. The adapter must enforce fail-safe reset levels,
/// external ownership and electrical feedback independently of this call.
pub trait Board: Registers {
    fn permit_samples(&mut self, enabled: bool);
    fn local_mute(&mut self, asserted: bool);
    fn local_rx_on(&mut self, enabled: bool);
    fn clock_open_drain(&mut self, pull_low: bool);
    fn request_power(&mut self, enabled: bool);
    fn arm_capture(&mut self, epoch: u64);
}

impl Receiver {
    /// Apply levels in break-before-make order. Never pulse MUTE or clock
    /// disable on a healthy poll. Arm exactly once per successful acquisition.
    pub fn service(&mut self, frame: &[u8], input: Inputs, board: &mut impl Board) -> Output {
        let previous = self.phase;
        let o = self.step(frame, input, board);
        if !o.accept_samples {
            board.permit_samples(false);
        }
        if o.mute {
            board.local_mute(true);
        }
        if !o.rx_on {
            board.local_rx_on(false);
        }
        if !o.reference_feed {
            board.clock_open_drain(false);
        }
        board.request_power(o.rf_req);
        if o.reference_feed {
            board.clock_open_drain(true);
        }
        if o.rx_on {
            board.local_rx_on(true);
        }
        if !o.mute {
            board.local_mute(false);
        }
        if previous != Phase::Arm && o.phase == Phase::Arm {
            board.arm_capture(o.epoch);
        }
        if o.accept_samples {
            board.permit_samples(true);
        }
        o
    }
}
