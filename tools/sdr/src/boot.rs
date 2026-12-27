//! Emit Xilinx block RAM initialization coefficients to stdout only.
use spacelibre_lnb::ifd_boot::transition;
use std::io::{self, Write};

fn main() -> io::Result<()> {
    let mut s = io::BufWriter::new(io::stdout().lock());
    writeln!(s, "memory_initialization_radix=16;")?;
    writeln!(s, "memory_initialization_vector=")?;
    for address in 0u16..4096 {
        let data = transition((address >> 9) as u8, address & 511).unwrap();
        let separator = if address == 4095 { ';' } else { ',' };
        writeln!(s, "{data:03X}{separator}")?;
    }
    s.flush()
}
