//! AD9699 diagnostic transport, not a capture permit. Two aligned JESD AXI
//! beats per word, four octets per lane per beat, earliest octet in low bits.
use crate::ifd_multiband::{bank, Source};
use crate::sdr::{HEADER, PAIRS};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Layout {
    One,
    Two,
    Four,
}

impl Layout {
    pub fn new(n: usize) -> Option<Self> {
        match n {
            1 => Some(Self::One),
            2 => Some(Self::Two),
            4 => Some(Self::Four),
            _ => None,
        }
    }

    pub const fn count(self) -> usize {
        match self {
            Self::One => 1,
            Self::Two => 2,
            Self::Four => 4,
        }
    }

    pub const fn stride(self) -> u64 {
        match self {
            Self::One => 8,
            Self::Two => 16,
            Self::Four => 24,
        }
    }

    pub const fn frames(self) -> u64 {
        PAIRS as u64 / self.count() as u64
    }

    // Input lanes each carry consecutive virtual converters within a frame.
    // Map host byte (time, DDC, I/Q, little-endian octet) to packed RX byte.
    pub const fn permutation(self) -> [usize; 16] {
        let n = self.count();
        let mut out = [0; 16];
        let mut i = 0;
        while i < 16 {
            let frame = i / (4 * n);
            let vc = (i / 2) % (2 * n);
            let lane = vc / n;
            let octet = frame * 2 * n + 2 * (vc % n) + 1 - i % 2;
            out[i] = (octet / 4) * 8 + lane * 4 + octet % 4;
            i += 1;
        }
        out
    }

    pub fn unpack(self, rx: &[u8; 16]) -> [u8; 16] {
        self.permutation().map(|p| rx[p])
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Identity {
    pub source: Source,
    pub revision: u8,
    pub slot: u8,
    pub layout: Layout,
    pub centers: [u32; 4],
    pub epoch: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Block {
    pub id: Identity,
    pub seq: u64,
    pub first: u64,
    pub tick: u64,
}

impl Block {
    /// A header describes one complete block of simultaneous sample vectors.
    /// In this ABI no synchronized or UTC-qualified stream is representable.
    pub fn read(h: &[u8; HEADER]) -> Result<Self, &'static str> {
        let get = |i: usize| u64::from_le_bytes(core::array::from_fn(|j| h[i + j]));
        if &h[..8] != b"SLIF\x03\x00\x40\x00" || h[47] != 0 {
            return Err("format");
        }
        let (revision, slot) = (h[43], h[44]);
        let source = match (h[42], revision, slot) {
            (1, 1 | 2, 1..=8) => Source::Lnb,
            (4, 0, 0) => Source::External,
            _ => return Err("identity"),
        };
        let expected = if source == Source::Lnb { 15 } else { 7 };
        if u16::from_le_bytes([h[40], h[41]]) != expected {
            return Err("status");
        }
        let n = usize::from(h[45]);
        let layout = Layout::new(n).ok_or("bands")?;
        let centers: [u32; 4] = core::array::from_fn(|i| {
            u32::from_le_bytes(core::array::from_fn(|j| h[48 + 4 * i + j]))
        });
        let hz = centers.map(u64::from);
        let profile = bank(source, &hz[..n]).ok_or("centers")?;
        if h[46] != profile.decimation
            || u64::from(h[46]) != layout.stride()
            || hz[n..].iter().any(|&f| f != 0)
        {
            return Err("geometry");
        }
        // J1 centers must fit the selected nominal 250 MHz IF window.
        if source == Source::Lnb {
            let center = if revision == 1 {
                1_975_000_000
            } else {
                2_000_000_000
            };
            if hz[..n].iter().any(|f| f.abs_diff(center) > 125_000_000) {
                return Err("if_window");
            }
        }
        let id = Identity {
            source,
            revision,
            slot,
            layout,
            centers,
            epoch: get(8),
        };
        let (seq, first, tick) = (get(16), get(24), get(32));
        if id.epoch == 0
            || seq.checked_mul(layout.frames()) != Some(first)
            || first.checked_mul(layout.stride()).is_none_or(|t| t > tick)
        {
            return Err("origin");
        }
        let last = layout.frames() - 1;
        if first.checked_add(last).is_none() || tick.checked_add(last * layout.stride()).is_none() {
            return Err("wrap");
        }
        Ok(Self {
            id,
            seq,
            first,
            tick,
        })
    }

    pub fn follows(self, prev: Self) -> bool {
        let layout = prev.id.layout;
        self.id == prev.id
            && prev.seq.checked_add(1) == Some(self.seq)
            && prev.first.checked_add(layout.frames()) == Some(self.first)
            && prev.tick.checked_add(layout.frames() * layout.stride()) == Some(self.tick)
    }
}
