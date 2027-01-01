//! IFD board pin mux and offline evidence checks. No peripheral access.
//! Never change DIR while either end can drive. CLK_SYNC and F_CLK_WAKE
//! are held low during qualification. U24 releases GPIO3 to R104 (sleep).

#[derive(Clone, Copy)]
#[non_exhaustive]
pub struct Mux {
    /// 0x40[5:0], 0x41 and 0x42. Preserve 0x40[7:6] (PDWN/STBY).
    pub adc: [u8; 3],
    /// U21 DIR1..4, LSB first. A (FPGA) drives B (ADC) when set.
    pub drive: u8,
    pub observe: u8,
}

/// Only one master trigger output. Profiles describe mux selection,
/// not the NCO bank contents, trigger timing, or fast-detect limits.
pub fn profile(name: &str) -> Option<Mux> {
    let (adc, drive, observe) = match name {
        "idle" => ([0x3f, 0, 0xff], 0, 0),
        "monitor" => ([0x08, 0, 0xff], 0, 3),     // FD and LMFC
        "hop" => ([0x36, 0, 0], 15, 0),           // four NCO select bits
        "transfer" => ([0x36, 0x01, 0], 15, 0),   // A0 chip transfer
        "trigger" => ([0x36, 0x98, 0xff], 2, 1),  // A0 MNTO, B0 SNTI
        "trigger_alt" => ([0x3f, 0, 0x98], 8, 4), // A1 MNTO, B1 SNTI
        _ => return None,
    };
    Some(Mux {
        adc,
        drive,
        observe,
    })
}

/// GPO1 open drain (R63), GPO2 CMOS (U22). Each row requires a new
/// SPI readback and pin sample, after settling. Exercise opposite levels
/// before routing PLL2 lock and output phase status, detecting crossed lines.
pub const CLOCK_TEST: [[u8; 2]; 3] = [[0x81, 0x7f], [0x7d, 0x83], [0x29, 0x33]];
pub const SDATA_OD: u8 = 1;

pub struct Readback {
    /// GPO1, GPO2, SDATA control, and sampled pins (lock + 2*status).
    pub clock: [[u8; 4]; 3],
    pub alarm: u8,
    pub adc: [u8; 3],
    pub echo: u8,
}

pub struct Verdict {
    pub command: u8,
    pub clock_ok: bool,
    pub adc_ok: bool,
    pub echo_ok: bool,
    pub aux_oe_n: bool,
}

pub fn qualify(mux: Mux, half_db: u8, r: Readback) -> Option<Verdict> {
    if half_db > 63 || r.echo > 63 || r.clock.iter().any(|x| x[3] > 3) {
        return None;
    }
    let command = 63 - half_db;
    let echo_ok = r.echo == command;
    let clock_ok = CLOCK_TEST.iter().zip(r.clock).zip([2, 1, 3]).all(
        |(([a, b], [x, y, s, pins]), expected)| {
            *a == x && *b == y && s & 3 == SDATA_OD && pins == expected
        },
    ) && r.alarm & 0x17 == 5; // phase + PLL2 indication, synchronized and not pending
    let adc_ok = [r.adc[0] & 0x3f, r.adc[1], r.adc[2]] == mux.adc;
    let enabled = clock_ok && adc_ok && echo_ok && (mux.drive | mux.observe) != 0;
    Some(Verdict {
        command,
        clock_ok,
        adc_ok,
        echo_ok,
        aux_oe_n: !enabled,
    })
}
