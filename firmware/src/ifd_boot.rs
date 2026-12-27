//! Reference for the IFD control ROM. Not an asynchronous protection circuit.
//! Inputs are qualified levels. Never turn unknown measurements into asserted bits.
pub const REQUEST: u16 = 1;
pub const DIGITAL: u16 = 2;
pub const ANALOG: u16 = 4;
pub const REFERENCE: u16 = 8;
pub const CLOCK_CONFIGURED: u16 = 16;
pub const ADC_CONFIGURED: u16 = 32;
pub const LINK: u16 = 64;
pub const DMA: u16 = 128;
pub const FAULT: u16 = 256;

/// State in bits 2:0, analog run, /OE, program clock, program ADC,
/// request JESD alignment, write diagnostic FIFO, sticky fault in bits 3..9.
/// An external timeout or interrupted stream must set FAULT.
/// A clean stop (REQUEST low, FAULT low) is the only fault acknowledgement.
pub const fn transition(state: u8, observations: u16) -> Option<u16> {
    if state > 7 || observations > 511 {
        return None;
    }
    let next = if observations & FAULT != 0 {
        7
    } else if observations & REQUEST == 0 {
        0
    } else if state == 7 {
        7
    } else {
        // Committed prerequisites are cumulative. A lost prerequisite aborts
        // the run. Only the *next* acknowledgement is allowed to be pending.
        let required = (1u16 << (state + 1)) - 1;
        if observations & required != required {
            7
        } else if state == 6 {
            if observations & DMA != 0 { 6 } else { 7 }
        } else if observations & (1 << (state + 1)) == 0
            || (state == 5 && observations & DMA == 0)
        {
            state
        } else {
            state + 1
        }
    };
    let enables = match next {
        0 => 16,
        1 | 2 => 8 | 16,
        3 => 8 | 32,
        4 => 8 | 64,
        5 => 8 | 128,
        6 => 8 | 256,
        _ => 16 | 512,
    };
    Some(next as u16 | enables)
}
