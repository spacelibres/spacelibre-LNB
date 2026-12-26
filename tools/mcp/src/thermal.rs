//! A4 trace centre lines for the independent electrical/thermal test deck.
//! No file names are accepted from clients. One network per named supply.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;

const ROOT: &str = "hardware/lnb-v1/pcb";
const BOARD: &str = "83c9771035aedd2562a97fdcd79e2d24e22b37799f816f0b0ecb20e72563c921";
const RAILS: [&str; 8] = [
    "VBUS", "D3V3", "V5", "V5_LNA", "V3_RX", "V3_CP", "V3_VCO", "V3_CLK",
];
type Point = (i64, i64, i64); // plane, x and y in micrometres

fn um(x: &Value) -> Option<i64> {
    Some((x.as_f64()? * 25.4).round() as i64)
}

fn distance(a: Point, b: Point) -> i64 {
    (b.1 - a.1).pow(2) + (b.2 - a.2).pow(2)
}

fn circuit(board: &str) -> Option<Value> {
    let probe: Value =
        serde_json::from_slice(&fs::read(format!("{ROOT}/A4-review/A4-probe.json")).ok()?).ok()?;
    let mut live = BTreeMap::new();
    let mut active = false;
    for row in board.lines().filter(|s| !s.is_empty()) {
        let (head, data) = row.split_once("||")?;
        let h: Value = serde_json::from_str(head).ok()?;
        let data = data.trim_end_matches('|');
        let kind = h["type"].as_str()?;
        if kind == "DOCHEAD" {
            active = serde_json::from_str::<Value>(data).ok()?["docType"] == "PCB";
        } else if active && matches!(kind, "LINE" | "ARC" | "VIA") {
            let key = (kind.to_owned(), h["id"].as_str()?.to_owned());
            if data.is_empty() {
                live.remove(&key);
            } else {
                live.insert(key, serde_json::from_str::<Value>(data).ok()?);
            }
        }
    }
    let mut edges = vec![];
    let mut arc_degrees = BTreeMap::new();
    let mut pins = BTreeMap::new();
    let mut land_edges = Vec::new();
    let mut nodes = Vec::new();
    for rail in RAILS {
        let mut points = BTreeSet::new();
        let mut traces = Vec::new();
        let mut holes = Vec::new();
        for ((kind, _), v) in &live {
            if v["netName"] != rail {
                continue;
            }
            if kind == "LINE" || kind == "ARC" {
                let z = v["layerId"].as_i64()?;
                if !matches!(z, 1 | 16) {
                    return None;
                }
                let a = (z, um(&v["startX"])?, um(&v["startY"])?);
                let b = (z, um(&v["endX"])?, um(&v["endY"])?);
                let angle = if kind == "ARC" {
                    let degrees = v["angle"].as_f64()?;
                    if degrees == 0.0 || degrees.abs() >= 180.0 {
                        return None;
                    }
                    degrees
                } else {
                    0.0
                };
                let width = um(&v["width"])?;
                if a == b || width <= 0 {
                    return None;
                }
                points.extend([a, b]);
                traces.push((a, b, width, angle));
            } else {
                let (x, y) = (um(&v["centerX"])?, um(&v["centerY"])?);
                points.extend([(1, x, y), (16, x, y)]);
                holes.push((x, y, um(&v["holeDiameter"])?));
            }
        }
        // A rounded path may touch the plated land without going through
        // its centre. Keep the actual arc and attach a short, explicitly
        // modelled copper spreading path inside that land. Never join nets.
        let mut lands = Vec::new();
        let mut attach = |at: Point, is_via: bool| -> Option<()> {
            if traces.iter().any(|&(a, b, _, arc)| {
                a == at
                    || b == at
                    || (arc == 0.0
                        && a.0 == at.0
                        && (b.1 - a.1) * (at.2 - a.2) == (b.2 - a.2) * (at.1 - a.1)
                        && (at.1 - a.1) * (at.1 - b.1) + (at.2 - a.2) * (at.2 - b.2) <= 0)
            }) {
                return Some(());
            }
            let near = traces
                .iter()
                .filter(|t| t.0 .0 == at.0 && t.3 != 0.0)
                .flat_map(|t| [t.0, t.1])
                .min_by_key(|&p| distance(at, p))?;
            let d = distance(at, near);
            if d > 200 * 200 {
                return None;
            }
            if is_via || d > 80 * 80 {
                lands.push((at, near));
            }
            Some(())
        };
        for &(x, y, _) in &holes {
            for z in [1, 16] {
                // Two layer-3 taps have isolated top annuli, no L1 trace.
                if z == 1
                    && matches!(
                        (rail, x, y),
                        ("V3_RX", 39300, 19700) | ("V3_VCO", 24500, 31900)
                    )
                {
                    continue;
                }
                attach((z, x, y), true)?;
            }
        }
        for row in probe["pins"]["rows"].as_array()? {
            if row[6] == rail {
                let xy = (1, um(&row[2])?, um(&row[3])?);
                if !points
                    .iter()
                    .any(|&p| p.0 == 1 && distance(xy, p) <= 80 * 80)
                {
                    attach(xy, false)?;
                    points.insert(xy);
                }
            }
        }
        let index: BTreeMap<_, _> = points
            .iter()
            .copied()
            .enumerate()
            .map(|(i, x)| (x, i + nodes.len()))
            .collect();
        nodes.extend(points.iter().copied());
        for (a, b, w, angle) in traces {
            let thick = if a.0 == 1 { 35.0 } else { 15.2 };
            if angle != 0.0 {
                // A4 fillets have no interior taps. Use arc length, not the chord.
                let theta = angle.abs().to_radians();
                let chord = (distance(a, b) as f64).sqrt();
                let length = chord * theta / (2.0 * (theta / 2.0).sin());
                let ohm = 0.01724 * length / (w as f64 * thick);
                arc_degrees.insert(edges.len(), angle);
                edges.push(json!([rail, index[&a], index[&b], ohm, w]));
                continue;
            }
            // Split at interior T-junctions, even when the long LINE was not split by CAD.
            let mut cuts: Vec<_> = points
                .iter()
                .copied()
                .filter(|p| {
                    p.0 == a.0
                        && (b.1 - a.1) * (p.2 - a.2) == (b.2 - a.2) * (p.1 - a.1)
                        && (p.1 - a.1) * (p.1 - b.1) + (p.2 - a.2) * (p.2 - b.2) <= 0
                })
                .collect();
            cuts.sort_by_key(|&p| distance(a, p));
            for seg in cuts.windows(2) {
                let length = (distance(seg[0], seg[1]) as f64).sqrt();
                let ohm = 0.01724 * length / (w as f64 * thick);
                edges.push(json!([rail, index[&seg[0]], index[&seg[1]], ohm, w]));
            }
        }
        for (a, b) in lands {
            let thick = if a.0 == 1 { 35.0 } else { 15.2 };
            let ohm = 0.01724 * (distance(a, b) as f64).sqrt() / (128.0 * thick);
            land_edges.push(edges.len());
            edges.push(json!([rail, index[&a], index[&b], ohm, 128]));
        }
        for (x, y, d) in holes {
            // L1 to L3. Nominal 20 um plating is a scenario input, not a fab measurement.
            let ohm = 0.01724 * 1404.7 / (std::f64::consts::PI * d as f64 * 20.);
            edges.push(json!([rail, index[&(1, x, y)], index[&(16, x, y)], ohm, 0]));
        }
        for row in probe["pins"]["rows"].as_array()? {
            if row[6] != rail {
                continue;
            }
            let xy = (1, um(&row[2])?, um(&row[3])?);
            let p = points
                .iter()
                .filter(|p| p.0 == 1)
                .min_by_key(|&&p| distance(xy, p))?;
            if distance(xy, *p) > 80 * 80 {
                return None;
            }
            pins.insert(row[1].as_str()?, index[p]);
        }
    }
    Some(
        json!({"pcb_sha256":BOARD,"nodes_um":nodes,"edges":edges,"pin_nodes":pins,
        "arc_degrees":arc_degrees,"land_edges":land_edges,
        "edge_columns":["rail","a","b","R20_ohm","width_um_or_zero_for_via"],
        "hardware_run":false}),
    )
}

pub fn load(case: u8) -> Option<Value> {
    let raw = fs::read_to_string(format!("{ROOT}/SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2")).ok()?;
    if format!("{:x}", Sha256::digest(raw.as_bytes())) != BOARD {
        return None;
    }
    if case == 0 {
        return circuit(&raw);
    }
    let file = fs::read(format!("{ROOT}/A4-review/simulation/heating/summary.json")).ok()?;
    let data: Value = serde_json::from_slice(&file).ok()?;
    if data["pcb_sha256"] != BOARD || data["hardware_run"] != false {
        return None;
    }
    let result = data["cases"].get(usize::from(case) - 1)?;
    Some(
        json!({"pcb_sha256":BOARD,"kind":"simulation","hardware_run":false,
        "temperature_reference":"local PCB surface model, not junction or measured",
        "case":result}),
    )
}
