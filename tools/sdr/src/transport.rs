//! Read or deinterleave whole diagnostic records. Never fabricate missing headers.
use super::{eof, open, Result};
use serde_json::{json, Value};
use spacelibre_lnb::{
    ifd_adi::ADC_HZ,
    ifd_multiband::Source,
    ifd_transport::{Block, Layout},
    sdr::{HEADER, PAYLOAD, RECORD},
};
use std::fs::{self, File};
use std::io::{BufReader, BufWriter, Read, Write};
use std::path::Path;

#[derive(Clone, Copy)]
pub enum Task {
    Inspect,
    Deframe,
    Extract(usize),
}

// PG085 concatenation is written most significant byte first.
pub fn remap(n: usize) -> Result<String> {
    let layout = Layout::new(n).ok_or("bands")?;
    Ok(layout
        .permutation()
        .into_iter()
        .rev()
        .map(|b| format!("tdata[{}:{}]", b * 8 + 7, b * 8))
        .collect::<Vec<_>>()
        .join(","))
}

pub fn process(mut r: BufReader<File>, len: u64, task: Task, mut out: impl Write) -> Result<Value> {
    if len == 0 || len % RECORD as u64 != 0 {
        return Err("partial_record".into());
    }
    let mut previous = None;
    let mut first = None;
    let mut flags = [0u64; 4];
    let mut bytes = vec![0u8; PAYLOAD];
    let mut extracted = Vec::with_capacity(PAYLOAD);
    let records = len / RECORD as u64;
    for i in 0..records {
        let mut header = [0; HEADER];
        r.read_exact(&mut header)?;
        if matches!(task, Task::Deframe) {
            if &header[..4] != b"JRXD" {
                return Err(format!("record {i}: expected_JRXD").into());
            }
            header[..4].copy_from_slice(b"SLIF");
        }
        let block = Block::read(&header).map_err(|e| format!("record {i}: {e}"))?;
        if previous.is_some_and(|p| !block.follows(p)) {
            return Err(format!("record {i}: discontinuity").into());
        }
        first.get_or_insert(block);
        previous = Some(block);
        let layout = block.id.layout;
        let n = layout.count();
        if matches!(task, Task::Extract(k) if k >= n) {
            return Err("band_index".into());
        }
        r.read_exact(&mut bytes)?;
        if matches!(task, Task::Deframe) {
            let perm = layout.permutation();
            for word in bytes.chunks_exact_mut(16) {
                let ordered = perm.map(|j| word[j]);
                word.copy_from_slice(&ordered);
            }
            out.write_all(&header)?;
            out.write_all(&bytes)?;
        }
        extracted.clear();
        for frame in bytes.chunks_exact(4 * n) {
            for (flag, iq) in flags.iter_mut().zip(frame.chunks_exact(4)) {
                *flag += u64::from((iq[0] | iq[2]) & 1);
            }
            if let Task::Extract(k) = task {
                extracted.extend_from_slice(&frame[4 * k..4 * k + 4]);
            }
        }
        if matches!(task, Task::Extract(_)) {
            out.write_all(&extracted)?;
        }
    }
    eof(&mut r)?;
    let start = first.ok_or("empty")?;
    let id = start.id;
    let layout = id.layout;
    let n = layout.count();
    let frames = records * layout.frames();
    let mut report = json!({
        "format":"SLIF3","variant":"ADI","source":if id.source==Source::Lnb {"J1"} else {"J4"},
        "epoch":id.epoch, "bands":n,"centers_hz":&id.centers[..n],
        "first_sequence":start.seq,"first_sample_per_band":start.first,"first_tick":start.tick,
        "last_tick":previous.ok_or("empty")?.tick + (layout.frames()-1)*layout.stride(),
        "records":records,"samples_per_band":frames,"ticks_per_sample":layout.stride(),
        "iq_hz":[ADC_HZ,layout.stride()], "flagged_pairs_per_band":&flags[..n],
        "continuous_headers":true,"hardware_run":false,"stream_authorized":false,
        "header_sync_claim":false,"manufacturing_released":false
    });
    if id.source == Source::Lnb {
        report["slot"] = json!(id.slot);
        report["lnb_revision"] = json!(format!("V{}", id.revision));
    }
    if let Task::Extract(k) = task {
        report["extracted_band"] = json!(k);
        report["output_format"] = json!("iqw");
    }
    Ok(report)
}

pub fn convert(input: &str, dest: &str, task: Task) -> Result<Value> {
    let (r, len) = open(input)?;
    let path = Path::new(dest);
    let ext = match task {
        Task::Deframe => "slif",
        Task::Extract(_) => "iqw",
        Task::Inspect => return Err("expected_conversion".into()),
    };
    if path.extension().and_then(|e| e.to_str()) != Some(ext) {
        return Err(format!("expected_new_{ext}").into());
    }
    let tmp = path.with_extension(format!("{ext}.partial"));
    let mut w = BufWriter::with_capacity(1 << 20, File::create_new(&tmp)?);
    let result = (|| -> Result<Value> {
        let report = process(r, len, task, &mut w)?;
        w.flush()?;
        w.get_ref().sync_all()?;
        fs::hard_link(&tmp, path)?;
        Ok(report)
    })();
    drop(w);
    fs::remove_file(tmp)?;
    result
}
