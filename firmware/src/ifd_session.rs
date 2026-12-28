//! Offline, single-epoch supervisor for the ADI diagnostic path.
//! Monitor ticks must come from a clock independent of the ADC.
//! This reference is not wired into the FPGA or a physical protection circuit.

use crate::ifd::Mode;
use crate::ifd_boot::{self as boot, REQUEST};
use crate::sdr::{Stamp, HEADER};

/// Ordered positive qualifications. A cleared bit is not a passing observation.
const HEALTH: [&str; 8] = [
    "reset",
    "pcie",
    "power_grant",
    "thermal",
    "lo",
    "sample_clock",
    "continuity",
    "dma_space",
];

pub struct Session {
    mode: Mode,
    slot: u8,
    epoch: u64,
    limit: u64,
    tick: Option<u64>,
    progress: Option<u64>,
    phase: u8,
    last: Option<Stamp>,
    stopped: bool,
    fault: Option<&'static str>,
}

impl Session {
    pub fn new(mode: Mode, slot: u8, epoch: u64, limit: u64) -> Option<Self> {
        if !(1..=8).contains(&slot) || epoch == 0 || limit == 0 {
            return None;
        }
        Some(Self {
            mode,
            slot,
            epoch,
            limit,
            tick: None,
            progress: None,
            phase: 0,
            last: None,
            stopped: false,
            fault: None,
        })
    }

    /// A fault poisons the entire epoch. Only a new session may restart.
    /// A returned word is a calculated control action, never a hardware grant.
    pub fn observe(
        &mut self,
        now: u64,
        word: u16,
        health: u8,
        header: Option<&[u8; HEADER]>,
    ) -> Result<u16, &'static str> {
        if let Some(reason) = self.fault {
            return Err(reason);
        }
        let result = self.evaluate(now, word, health, header);
        if let Err(reason) = result {
            self.fault = Some(reason);
        }
        result
    }

    fn evaluate(
        &mut self,
        now: u64,
        word: u16,
        health: u8,
        header: Option<&[u8; HEADER]>,
    ) -> Result<u16, &'static str> {
        if self.tick.is_some_and(|last| now <= last) {
            return Err("monitor_time");
        }
        self.tick = Some(now);
        let action = boot::transition(self.phase, word).ok_or("input")?;
        let next = (action & 7) as u8;
        if word & boot::FAULT != 0 {
            return Err("external");
        }
        if self.stopped && word & REQUEST != 0 {
            return Err("epoch_reuse");
        }
        if self.progress.is_some_and(|start| now - start >= self.limit) {
            return Err("timeout");
        }
        if self.progress.is_some() || word & REQUEST != 0 {
            let required = if next == 6 || self.phase == 6 { 8 } else { 4 };
            for (bit, reason) in HEALTH[..required].iter().enumerate() {
                if health & (1 << bit) == 0 {
                    return Err(reason);
                }
            }
        }
        if next == 7 {
            return Err("prerequisite");
        }
        // On issue, the transaction-specific completion must still be low.
        // A previous round's latched acknowledgement cannot qualify this one.
        if next != self.phase {
            let premature = match next {
                3 => boot::CLOCK_CONFIGURED,
                4 => boot::ADC_CONFIGURED,
                5 => boot::LINK,
                _ => 0,
            };
            if word & premature != 0 {
                return Err("stale_ack");
            }
        }
        if let Some(raw) = header {
            if self.phase != 6 || next != 6 {
                return Err("out_of_phase");
            }
            let stamp = Stamp::read(raw)?;
            if stamp.format != 2
                || stamp.mode != self.mode
                || stamp.slot != self.slot
                || stamp.epoch != self.epoch
            {
                return Err("session");
            }
            if stamp.synchronized {
                return Err("sync_unavailable");
            }
            if self.last.is_some_and(|last| !stamp.follows(last)) {
                return Err("discontinuity");
            }
            self.last = Some(stamp);
        }
        // A pending digital PG still encodes phase zero. Only an explicit
        // withdrawal of REQUEST may cancel that first wait.
        if word & REQUEST == 0 {
            self.stopped |= self.progress.is_some();
            self.progress = None;
        } else if self.progress.is_none() || next != self.phase || header.is_some() {
            self.progress = Some(now);
        }
        self.phase = next;
        Ok(action)
    }
}
