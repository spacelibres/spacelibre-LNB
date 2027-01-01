//! Board-independent ADMV4640 firmware core for a 25 MHz PFD.
#![no_std]
#![forbid(unsafe_code)]

pub mod v1;
pub mod ifd;
pub mod ifd_adi;
pub mod ifd_adc;
pub mod ifd_boot;
pub mod ifd_session;
pub mod ifd_aux;
pub mod ifd_clock;
pub mod ifd_entry;
pub mod ifd_multiband;
pub mod ifd_transport;
pub mod sdr;
pub mod clock;
pub mod continuity;
pub mod receiver;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");
pub const IF_MHZ: u16 = 1975;

/// ADMV4640 Rev. B p.23. Reset destroys the tuning state. Cold start only.
pub const COLD_INIT: [(u16, u8); 11] = [
    (0x000, 0x99),
    (0x000, 0x18),
    (0x103, 0x00),
    (0x22b, 0x0b),
    (0x22f, 0x27),
    (0x308, 0x02),
    (0x309, 0x33),
    (0x30a, 0x48),
    (0x30d, 0x09),
    (0x30e, 0x09),
    (0x300, 0x1f),
];

/// V1 initial 20 dB attenuation, before enabling external signal injection.
pub const V1_INITIAL_DSA: (u16, u8) = (0x300, 0x0b);

#[derive(Clone, Copy, Debug)]
pub struct Channel(u8);

impl Channel {
    pub fn new(slot: u8) -> Option<Self> {
        (1..=8).contains(&slot).then_some(Self(slot))
    }

    pub fn midpoint_mhz(self) -> u16 {
        10825 + 250 * u16::from(self.0 - 1)
    }

    pub fn lo_mhz(self) -> u16 {
        self.midpoint_mhz() - IF_MHZ
    }

    pub fn divider(self) -> u16 {
        self.lo_mhz() / 50
    }

    /// Rev.B p.23. Write INT_L last to latch the divider and start calibration.
    pub fn tuning_writes(self) -> [(u16, u8); 4] {
        let [hi, lo] = self.divider().to_be_bytes();
        [(0x20c, 1), (0x20e, 4), (0x201, hi), (0x200, lo)]
    }
}

pub fn attenuation_code(db: u8) -> Option<u8> {
    31u8.checked_sub(db)
}

pub fn locked(status_24d: u8) -> bool {
    status_24d & 1 != 0
}
