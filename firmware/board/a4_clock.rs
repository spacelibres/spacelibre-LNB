//! A4 SWD-only reference bring-up. No RF enable, USB stack, ADC or flash writer.
//! Bare STM32U585CI, reset MSI, TZEN=0. Link with firmware/board/a4.ld.
#![no_std]
#![no_main]

use core::{
    panic::PanicInfo,
    ptr,
    sync::atomic::{AtomicU32, Ordering::SeqCst},
};
use spacelibre_lnb::clock::{initialize, ClockPort, Counter, Snapshot};

const RCC: usize = 0x46020c00;
const PWR: usize = 0x46020800;
const FLASH: usize = 0x40022000;
const A: usize = 0x42020000;
const B: usize = A + 0x400;
const C: usize = A + 0x800;
const TIM: usize = 0x40000000;

// Addresses above are word-aligned CMSIS peripheral registers. No caller
// supplies addresses from a packet or file. MMIO is confined to these helpers.
fn read(addr: usize) -> u32 {
    unsafe { ptr::read_volatile(addr as *const u32) }
}
fn write(addr: usize, value: u32) {
    unsafe { ptr::write_volatile(addr as *mut u32, value) }
}
fn modify(addr: usize, clear: u32, set: u32) {
    write(addr, (read(addr) & !clear) | set)
}
fn wait(addr: usize, mask: u32, wanted: u32) -> bool {
    // Iteration ceiling only. Never infer elapsed microseconds from this loop.
    (0..1_000_000).any(|_| read(addr) & mask == wanted)
}

// seq, state, high, CNT, ISR-owned wrap counter, fault. NOLOAD, reset below.
// SWD checks seq around the entire mailbox. Require a fresh equal even pair,
// state=1 and fault=0. Any debugger halt/reset terminates the observation.
// Track the linker script even when only the memory map changes.
const _: &[u8] = include_bytes!("a4.ld");
#[used]
#[link_section = ".a4status"]
static BOX: [AtomicU32; 6] = [const { AtomicU32::new(0) }; 6];

type Handler = extern "C" fn() -> !;
#[repr(C)]
struct Vectors {
    reset: Handler,
    prior: [Handler; 59],
    timer: extern "C" fn(),
    rest: [Handler; 98],
}
#[used]
#[link_section = ".vectors"]
static HANDLERS: Vectors = Vectors {
    reset: Reset,
    prior: [trap; 59],
    timer: overflow,
    rest: [trap; 98],
};

fn halt(reason: u32) -> ! {
    BOX[5].store(reason, SeqCst);
    BOX[1].store(0, SeqCst);
    loop {
        core::hint::spin_loop()
    }
}
#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    halt(4)
}
extern "C" fn trap() -> ! {
    halt(3)
}
extern "C" fn overflow() {
    if read(TIM + 0x10) & 1 == 0 {
        halt(5)
    }
    write(TIM + 0x10, 0);
    if BOX[4].fetch_add(1, SeqCst) == u32::MAX {
        halt(6)
    }
}

struct Hardware;
impl ClockPort for Hardware {
    fn isolate_sync_and_stop_hse(&mut self) -> bool {
        // Direct reset entry only. Do not reconfigure an active HSE.
        if read(RCC + 0x1c) & 15 != 0 || read(RCC) & 0x30000 != 0 {
            return false;
        }
        modify(RCC + 0x8c, 0, 7);
        modify(RCC + 0x94, 0, 4);
        if read(RCC + 0x8c) & 7 != 7 || read(RCC + 0x94) & 4 != 4 {
            return false;
        }
        // PA5 high impedance. PC13 released by hardware pull-up. PB6 mute,
        // PB7 RX disabled, PB9 RF_REQ low. Set levels before enabling output.
        modify(A + 0x0c, 3 << 10, 0);
        modify(A, 0, 3 << 10);
        modify(C + 0x0c, 3 << 26, 0);
        modify(C, 0, 3 << 26);
        write(B + 0x18, (1 << 6) | (1 << 23) | (1 << 25));
        modify(
            B,
            (3 << 12) | (3 << 14) | (3 << 18),
            (1 << 12) | (1 << 14) | (1 << 18),
        );
        if read(B + 0x14) & 0x2c0 != 0x40 {
            return false;
        }
        // VOS range 3, conservative latency before raising SYSCLK.
        modify(PWR + 12, 3 << 16, 1 << 16);
        if !wait(PWR + 12, 0x38000, 0x18000) || !wait(PWR + 0x3c, 0x38000, 0x18000) {
            return false;
        }
        modify(FLASH, 15, 2);
        wait(FLASH, 15, 2)
    }
    fn start_digital_bypass_and_wait_ready(&mut self) -> bool {
        modify(RCC, 0, (1 << 18) | (1 << 20));
        modify(RCC, 0, 1 << 16);
        wait(RCC, 1 << 17, 1 << 17)
    }
    fn arm_css_and_select_hse_div1(&mut self) -> bool {
        modify(RCC, 0, 1 << 19);
        modify(RCC + 0x20, 0x7f, 0);
        modify(RCC + 0x1c, 3, 2);
        wait(RCC + 0x1c, 15, 10)
    }
    fn start_tim2_free_running(&mut self) -> bool {
        modify(RCC + 0x9c, 0, 1);
        if read(RCC + 0x9c) & 1 == 0 {
            return false;
        }
        modify(RCC + 0x74, 0, 1);
        modify(RCC + 0x74, 1, 0);
        write(TIM + 0x28, 0);
        write(TIM + 0x2c, u32::MAX);
        write(TIM + 0x14, 1);
        if !wait(TIM + 0x10, 1, 1) {
            return false;
        }
        write(TIM + 0x10, 0);
        write(0xe000e284, 1 << 13); // NVIC ICPR1, TIM2 IRQ45
        write(0xe000e104, 1 << 13);
        write(TIM + 12, 1);
        write(TIM, 1);
        let first = read(TIM + 0x24);
        (0..10000).any(|_| read(TIM + 0x24) != first)
    }
    fn snapshot(&mut self) -> Option<Snapshot> {
        Some(Snapshot {
            registers: [
                read(RCC),
                read(RCC + 0x1c),
                read(RCC + 0x20),
                read(RCC + 0x54),
                read(RCC + 0x9c),
                read(TIM),
                read(TIM + 8),
                read(TIM + 0x28),
                read(TIM + 0x2c),
            ],
            interrupted: BOX[5].load(SeqCst) != 0,
        })
    }
}

#[no_mangle]
pub extern "C" fn Reset() -> ! {
    for word in &BOX {
        word.store(0, SeqCst)
    }
    let mut port = Hardware;
    if !initialize(&mut port) {
        halt(1)
    }
    let mut last = None;
    loop {
        if !port.snapshot().is_some_and(Snapshot::valid) {
            halt(2)
        }
        if read(TIM + 12) & 1 == 0 || read(0xe000e104) & (1 << 13) == 0 {
            halt(8)
        }
        let before = BOX[4].load(SeqCst);
        let cnt = read(TIM + 0x24);
        let pending = read(TIM + 0x10) & 1 != 0;
        let after = BOX[4].load(SeqCst);
        let sample = Counter {
            before,
            cnt,
            after,
            pending_or_lost: pending,
        };
        let Some(tick) = sample.ticks() else {
            continue;
        };
        // Leave a stable SWD read window between updates. Never publish
        // a regressed counter within this reset epoch.
        if let Some(old) = last {
            if tick < old {
                halt(7)
            }
            if tick - old < 250_000 {
                continue;
            }
        }
        last = Some(tick);
        BOX[0].fetch_add(1, SeqCst);
        BOX[1].store(1, SeqCst);
        BOX[2].store(before, SeqCst);
        BOX[3].store(cnt, SeqCst);
        BOX[0].fetch_add(1, SeqCst);
    }
}
