//! A4 local controller interlocks. No USB transport or pin writes.

/// GP0 through GP18, in schematic order. GP26 and GP27 monitor the rails.
pub const GPIO: [&str; 19] = [
    "MCU_SDO", "MCU_CS", "MCU_SCK", "MCU_SDI", "MCU_ON", "MCU_MUTE", "RF_REQ",
    "CLK_OE_N", "WIN_OK", "CC_OUT1", "CC_OUT2", "EXT_SEL", "OC_N", "MUXOUT",
    "PG_PLL", "PG_RX", "MCU_IO1", "MCU_IO2", "MCU_IO3",
];

#[derive(Debug, PartialEq, Eq)]
pub struct Local {
    pub rf_req: bool,
    pub mcu_on: bool,
    pub mcu_mute: bool,
}

/// Bits 0..7: OUT1, OUT2, OC_N, WIN_OK, EXT_SEL, request, configured, locked.
/// Sample only after CC debounce. Clear cached configuration and lock on faults.
/// External ownership leaves local ON low and MUTE high.
pub fn interlock(flags: u8) -> Local {
    let rf_req = flags & 0x25 == 0x24;
    let mcu_on = rf_req && flags & 0x58 == 0x48;
    Local {
        rf_req,
        mcu_on,
        mcu_mute: !mcu_on || flags & 0x80 == 0,
    }
}
