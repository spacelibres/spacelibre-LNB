//! STM32U585CIU6 (UFQFPN48). Raw snapshots, not presumed reset values.
//! See DS13086, RM0456 and ST cmsis-device-u5/Include/stm32u585xx.h.
//! The platform must latch CSS NMI until teardown, including after clearing CIFR.

pub const REFERENCE_HZ: u32 = 25_000_000;
pub const OSC_IN: u8 = 5; // PH0, driven by R63
pub const SYNC_IO: u8 = 15; // PA5 / TIM2_CH1 AF1. Leave analog, no pull, no drive.

// Canonical direct HSE, CSS armed, no AHB/APB1 division. TIM2 continuous,
// internal up counter with no slave, trigger-clock or one-pulse selection.
// Fields in order: CR, CFGR1, CFGR2, CIFR, APB1ENR1, TIM2 CR1, SMCR, PSC, ARR.
pub const MASK: [u32; 9] = [
    0x1f_0000,
    0xf,
    0x7f,
    1 << 10,
    1,
    0x7b,
    0x1_4007,
    u32::MAX,
    u32::MAX,
];
pub const EXPECT: [u32; 9] = [0x1f_0000, 0xa, 0, 0, 1, 1, 0, 0, u32::MAX];

#[derive(Debug, Clone, Copy)]
pub struct Snapshot {
    pub registers: [u32; 9],
    /// Sticky software witness. A CSS event, reset, timer discontinuity or
    /// incoherent read invalidates the epoch even if the clocks have recovered.
    pub interrupted: bool,
}

impl Snapshot {
    pub fn valid(self) -> bool {
        !self.interrupted && (0..9).all(|i| self.registers[i] & MASK[i] == EXPECT[i])
    }
}

/// Read the software wrap counter around TIM2_CNT in a coherent snapshot.
/// A pending UIF or loss of interrupt service invalidates the observation.
/// No extrapolation across resets, stale reads or unserviced wraps.
#[derive(Clone, Copy, Debug)]
pub struct Counter {
    pub before: u32,
    pub cnt: u32,
    pub after: u32,
    pub pending_or_lost: bool,
}

impl Counter {
    pub fn ticks(self) -> Option<u64> {
        (self.before == self.after && !self.pending_or_lost)
            .then_some((u64::from(self.before) << 32) | u64::from(self.cnt))
    }

    pub fn micros(self) -> Option<u64> {
        self.ticks()
            .map(|ticks| ticks / u64::from(REFERENCE_HZ / 1_000_000))
    }
}

/// Target adapter contract. Begin in a safe internal clock domain with RF off.
/// Each operation must be bounded independently of the HSE being tested.
/// The adapter must issue UG to load PSC/ARR before starting TIM2.
pub trait ClockPort {
    fn isolate_sync_and_stop_hse(&mut self) -> bool;
    fn start_digital_bypass_and_wait_ready(&mut self) -> bool;
    fn arm_css_and_select_hse_div1(&mut self) -> bool;
    fn start_tim2_free_running(&mut self) -> bool;
    fn snapshot(&mut self) -> Option<Snapshot>;
}

/// Does not authorize RF or recover a previous sample epoch.
pub fn initialize(port: &mut impl ClockPort) -> bool {
    port.isolate_sync_and_stop_hse()
        && port.start_digital_bypass_and_wait_ready()
        && port.arm_css_and_select_hse_div1()
        && port.start_tim2_free_running()
        && port.snapshot().is_some_and(Snapshot::valid)
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Port {
        next: u8,
        fail: u8,
    }

    impl Port {
        fn apply(&mut self, stage: u8) -> bool {
            assert_eq!(self.next, stage);
            self.next += 1;
            self.fail != stage
        }
    }

    impl ClockPort for Port {
        fn isolate_sync_and_stop_hse(&mut self) -> bool {
            self.apply(0)
        }
        fn start_digital_bypass_and_wait_ready(&mut self) -> bool {
            self.apply(1)
        }
        fn arm_css_and_select_hse_div1(&mut self) -> bool {
            self.apply(2)
        }
        fn start_tim2_free_running(&mut self) -> bool {
            self.apply(3)
        }
        fn snapshot(&mut self) -> Option<Snapshot> {
            self.apply(4).then_some(Snapshot {
                registers: EXPECT,
                interrupted: self.fail == 5,
            })
        }
    }

    #[test]
    fn startup_stops_on_first_failure() {
        for fail in 0..=6 {
            let mut port = Port { next: 0, fail };
            assert_eq!(initialize(&mut port), fail == 6);
            assert_eq!(port.next, (fail + 1).min(5));
        }
    }
}
