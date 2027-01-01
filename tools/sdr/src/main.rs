//! Read-only SLIF audit and offline IF replay. Never configures or opens a device.
#![forbid(unsafe_code)]
mod ddc;
mod profile;
mod transport;
use transport::Task;

use serde_json::{json, Value};
use spacelibre_lnb::ifd::Mode;
use spacelibre_lnb::sdr::{Stamp, HEADER, PAYLOAD, RECORD};
use std::fs::{self, File};
use std::io::{BufReader, BufWriter, Read, Seek, Write};
use std::path::Path;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn open(path: &str) -> Result<(BufReader<File>, u64)> {
    let f = File::open(path)?;
    let meta = f.metadata()?;
    if !meta.is_file() || meta.len() == 0 {
        return Err("empty_or_not_file".into());
    }
    Ok((BufReader::with_capacity(1 << 20, f), meta.len()))
}

fn eof(r: &mut impl Read) -> Result<()> {
    if r.read(&mut [0])? != 0 {
        return Err("input_grew".into());
    }
    Ok(())
}

fn inspect(path: &str) -> Result<Value> {
    let (mut r, len) = open(path)?;
    let mut magic = [0; 6];
    if len >= 6 {
        r.read_exact(&mut magic)?;
        r.rewind()?;
        if &magic == b"SLIF\x03\x00" {
            return transport::process(r, len, Task::Inspect, std::io::sink());
        }
    }
    if len % RECORD as u64 != 0 {
        return Err("partial_record".into());
    }
    let records = len / RECORD as u64;
    let mut previous = None;
    let mut first = None;
    let mut flagged = 0u64;
    let mut bytes = vec![0; PAYLOAD];
    for i in 0..records {
        let mut h = [0; HEADER];
        r.read_exact(&mut h)?;
        let s = Stamp::read(&h).map_err(|e| format!("record {i}: {e}"))?;
        if previous.is_some_and(|p| !s.follows(p)) {
            return Err(format!("record {i}: discontinuity").into());
        }
        first.get_or_insert(s);
        previous = Some(s);
        r.read_exact(&mut bytes)?;
        flagged += bytes
            .chunks_exact(4)
            .filter(|q| (q[0] | q[2]) & 1 != 0)
            .count() as u64;
    }
    eof(&mut r)?;
    let s = first.ok_or("empty")?;
    Ok(
        json!({"format":"SLIF2","revision":if s.mode == Mode::V1 {"V1"} else {"V2"},
        "sample_format":s.format,"ticks_per_pair":s.stride(),"slot":s.slot,"epoch":s.epoch,"records":records,"first_sample":s.first,
        "first_tick":s.ticks,"first_sequence":s.seq,"flagged_pairs":flagged,
        "header_sync_claim":s.synchronized,"continuous_headers":true,"stream_authorized":false}),
    )
}

fn replay(mode: Mode, input: &str, output: &str) -> Result<Value> {
    let (mut r, len) = open(input)?;
    if len % 2 != 0 || len < 193 * 2 {
        return Err("incomplete_raw".into());
    }
    let out = Path::new(output);
    if out.extension().and_then(|x| x.to_str()) != Some("iqw") {
        return Err("expected_new_iqw".into());
    }
    // Only publish complete files. A hard link fails if the requested output exists.
    let tmp = out.with_extension("iqw.partial");
    let mut w = BufWriter::new(File::create_new(&tmp)?);
    let result = (|| -> Result<Value> {
        let mut d = ddc::Ddc::new(mode);
        let mut pairs = 0u64;
        let mut flagged = 0u64;
        for i in 0..len / 2 {
            let mut x = [0; 2];
            r.read_exact(&mut x)?;
            if let Some([a, b]) = d
                .push(u16::from_le_bytes(x))
                .map_err(|e| format!("sample {i}: {e}"))?
            {
                w.write_all(&a.to_le_bytes())?;
                w.write_all(&b.to_le_bytes())?;
                pairs += 1;
                flagged += u64::from((a | b) & 1);
            }
        }
        eof(&mut r)?;
        w.flush()?;
        w.get_ref().sync_all()?;
        fs::hard_link(&tmp, out)?;
        Ok(
            json!({"kind":"offline_ddc","variant":"CN","hardware_run":false,
            "revision":if mode == Mode::V1 {"V1"} else {"V2"},
            "raw_samples":len/2,"first_center_tick":96,"pairs":pairs,"flagged_pairs":flagged}),
        )
    })();
    drop(w);
    fs::remove_file(tmp)?;
    result
}

fn run() -> Result<Value> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    match args.as_slice() {
        [cmd, rev, slot] if cmd == "adi" => {
            profile::adi(profile::mode(rev).ok_or("revision")?, slot.parse()?).ok_or("slot".into())
        }
        [cmd, rev, slot] if cmd == "plan" => {
            let mode = profile::mode(rev).ok_or("revision")?;
            profile::profile(mode, slot.parse()?).ok_or("slot".into())
        }
        [cmd] if cmd == "coefficients" => {
            let k = ddc::Kernel::build();
            Ok(json!({"lo_q16":k.lo.as_slice(), "fir_q17":k.taps.as_slice()}))
        }
        [cmd, rev, src, dst] if cmd == "ddc" => replay(profile::mode(rev).ok_or("revision")?, src, dst),
        [cmd, src] if cmd == "inspect" => inspect(src),
        [cmd, src, dst] if cmd == "deframe" => transport::convert(src,dst,Task::Deframe),
        [cmd, src, k, dst] if cmd == "extract" => transport::convert(src,dst,Task::Extract(k.parse()?)),
        [cmd, n] if cmd == "remap" => Ok(json!({"version":spacelibre_lnb::VERSION,"tdata":transport::remap(n.parse()?)?})),
        _ => Err("expected adi|plan V1|V2 SLOT | coefficients | ddc V1|V2 INPUT OUTPUT.iqw | inspect FILE.slif | deframe RAW.jrx OUTPUT.slif | extract INPUT.slif INDEX OUTPUT.iqw | remap BANDS".into()),
    }
}

fn main() {
    match run() {
        Ok(x) => println!("{x}"),
        Err(e) => {
            eprintln!("{}", json!({"error":e.to_string()}));
            std::process::exit(2);
        }
    }
}
