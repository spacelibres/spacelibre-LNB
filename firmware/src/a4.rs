//! A4 local controller interlocks. No USB transport or pin writes.

/// Logical supervisor order. Physical pin numbers follow DS13086, UFQFPN48.
pub const GPIO: [&str; 15] = [
    "MCU_SDO", "MCU_CS", "MCU_SCK", "MCU_SDI", "MCU_ON", "MCU_MUTE", "RF_REQ", "CLK_OE_N",
    "CC_OUT1", "CC_OUT2", "EXT_SEL", "MUXOUT", "MCU_IO1", "MCU_IO2", "MCU_IO3",
];

/// U7 pins in GPIO order. SPI1 uses PB4/PA15 (software CS)/PB3/PB5.
/// PC13 is open-drain. PH0 digital HSE bypass, PH1 NC. Reserve PA13/PA14 for SWD.
pub const PACKAGE_PINS: [u8; 15] = [40, 38, 39, 41, 43, 42, 46, 2, 27, 13, 45, 14, 25, 29, 26];
pub const USB_DM_DP: [u8; 2] = [32, 33];

#[derive(Debug, PartialEq, Eq)]
pub struct Local {
    pub rf_req: bool,
    pub mcu_on: bool,
    pub mcu_mute: bool,
}

/// Bits 0..7 are OUT1, OUT2, two reserved zeros, EXT_SEL, request,
/// configured after power settling, and qualified lock. Reject legacy flags.
/// Sample only after CC debounce. Clear cached configuration and lock on faults.
/// External ownership leaves local ON low and MUTE high.
pub fn interlock(flags: u8) -> Local {
    let rf_req = flags & 0x2d == 0x20;
    let mcu_on = rf_req && flags & 0x50 == 0x40;
    Local {
        rf_req,
        mcu_on,
        mcu_mute: !mcu_on || flags & 0x80 == 0,
    }
}
