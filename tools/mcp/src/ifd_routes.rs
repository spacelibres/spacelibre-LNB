//! Read-only IFD junction check. Each call covers one complete net on one copper layer.
use serde_json::{json, Value};
use std::collections::BTreeMap;

pub(super) fn schema() -> Value {
    json!({"name":"lnb_ifd_routes", "annotations":{"readOnlyHint":true},
        "description":"One IFD net/layer. [x0_nm,y0_nm,x1_nm,y1_nm,signed_ccw_sweep_udeg], zero means line. Checks shared endpoints. inspect_lines also checks straight centreline overlaps, crossings and T contacts. No arc interiors, copper widths or approval.",
        "inputSchema":{"type":"object","required":["segments"],"additionalProperties":false,
            "properties":{"inspect_lines":{"type":"boolean"},"segments":{"type":"array","minItems":1,"maxItems":16384,
                "items":{"type":"array","minItems":5,"maxItems":5,"items":{"type":"integer"}}}}}})
}

type Point = (i64, i64);

fn delta(a: Point, b: Point) -> Point {
    (b.0 - a.0, b.1 - a.1)
}

fn det(a: Point, b: Point) -> i128 {
    i128::from(a.0) * i128::from(b.1) - i128::from(a.1) * i128::from(b.0)
}

// Solve t*(B-A) = C-A + u*(D-C). Keep the common denominator signed.
// Each delta is at most 4e9 nm, each determinant at most 32e18.
fn contact(a: Point, b: Point, c: Point, d: Point) -> Option<&'static str> {
    let (r, s, q) = (delta(a, b), delta(c, d), delta(a, c));
    let (den, t, u) = (det(r, s), det(q, s), det(q, r));
    if den == 0 {
        if u != 0 {
            return None;
        }
        // Project onto a nonconstant coordinate. A single shared tip is
        // deliberately left to the endpoint checker.
        let axis = |p: Point| if r.0 != 0 { p.0 } else { p.1 };
        let (a, b, c, d) = (axis(a), axis(b), axis(c), axis(d));
        return (a.min(b).max(c.min(d)) < a.max(b).min(c.max(d))).then_some("overlap");
    }
    let range = den.min(0)..=den.max(0);
    if !range.contains(&t) || !range.contains(&u) {
        return None;
    }
    match (t == 0 || t == den, u == 0 || u == den) {
        (true, true) => None,
        (false, false) => Some("crossing"),
        _ => Some("tee"),
    }
}

fn line_pairs(lines: &[(usize, Point, Point)]) -> Value {
    let mut findings = Vec::new();
    let (mut overlaps, mut crossings, mut tees) = (0_u64, 0_u64, 0_u64);
    for (k, &(i, a, b)) in lines.iter().enumerate() {
        for &(j, c, d) in &lines[k + 1..] {
            if let Some(reason) = contact(a, b, c, d) {
                match reason {
                    "overlap" => overlaps += 1,
                    "crossing" => crossings += 1,
                    _ => tees += 1,
                }
                if findings.len() < 128 {
                    findings.push(json!({"segments":[i,j],"reason":reason}));
                }
            }
        }
    }
    json!({"lines":lines.len(),"overlaps":overlaps,"crossings":crossings,"tees":tees,
        "truncated":overlaps + crossings + tees > findings.len() as u64,"findings":findings})
}

#[derive(Clone, Copy)]
struct End {
    index: usize,
    // Chord from this endpoint toward the other. Reverse traversal negates sweep.
    dx: i64,
    dy: i64,
    sweep: i64,
}

impl End {
    fn outward(self) -> (f64, f64) {
        let (s, c) = (self.sweep as f64 / 2_000_000.0).to_radians().sin_cos();
        let (x, y) = (self.dx as f64, self.dy as f64);
        (x * c + y * s, y * c - x * s)
    }

    fn joins(self, other: End) -> bool {
        if self.sweep == 0 && other.sweep == 0 {
            // Exact integer comparison: even a shallow polygonal bend must fail.
            let (a, b) = (self.dx as i128, self.dy as i128);
            let (c, d) = (other.dx as i128, other.dy as i128);
            return a * d == b * c && a * c + b * d < 0;
        }
        let (a, b) = self.outward();
        let (c, d) = other.outward();
        let dot = a * c + b * d;
        // |tan(delta)| <= 1e-4 to accommodate CAD quantization at arc ends.
        dot < 0.0 && (a * d - b * c).abs() * 10_000.0 <= -dot
    }
}

pub(super) fn check(args: &Value) -> Option<Value> {
    let rows = args["segments"].as_array()?;
    let inspect = match args.get("inspect_lines") {
        Some(flag) => flag.as_bool()?,
        None => false,
    };
    if args.as_object()?.len() != 1 + usize::from(args.get("inspect_lines").is_some())
        || !(1..=16384).contains(&rows.len())
    {
        return None;
    }
    let mut lines = Vec::new();
    let mut ends: BTreeMap<(i64, i64), Vec<End>> = BTreeMap::new();
    let mut arcs = 0;
    for (index, row) in rows.iter().enumerate() {
        let [a, b, c, d, angle] = row.as_array()?.as_slice() else {
            return None;
        };
        let (x, y, u, v, sweep) = (
            a.as_i64()?,
            b.as_i64()?,
            c.as_i64()?,
            d.as_i64()?,
            angle.as_i64()?,
        );
        if [x, y, u, v]
            .iter()
            .any(|n| n.unsigned_abs() > 2_000_000_000)
            || sweep.unsigned_abs() >= 360_000_000
            || (x, y) == (u, v)
        {
            return None;
        }
        arcs += usize::from(sweep != 0);
        if inspect && sweep == 0 {
            lines.push((index, (x, y), (u, v)));
        }
        ends.entry((x, y)).or_default().push(End {
            index,
            dx: u - x,
            dy: v - y,
            sweep,
        });
        ends.entry((u, v)).or_default().push(End {
            index,
            dx: x - u,
            dy: y - v,
            sweep: -sweep,
        });
    }
    let mut rejected = Vec::new();
    let mut joins = 0;
    let mut tips = 0;
    for ((x, y), group) in ends {
        let reason = match group.as_slice() {
            [_] => {
                tips += 1;
                continue;
            }
            [a, b] if a.joins(*b) => {
                joins += 1;
                continue;
            }
            [a, b] if a.sweep == 0 && b.sweep == 0 => "sharp_or_reversed",
            [_, _] => "not_tangent",
            _ => "branch",
        };
        rejected.push(
            json!({"at_nm":[x,y], "segments":group.iter().map(|p|p.index).collect::<Vec<_>>(),
                              "reason":reason}),
        );
    }
    let mut result = json!({"segments":rows.len(),"arcs":arcs,"smooth_joins":joins,"tips":tips,
        "violations":rejected,"scope":"shared_endpoints_only","hardware_run":false});
    if inspect {
        result["scope"] = json!("shared_endpoints_and_straight_centrelines");
        result["line_pairs"] = line_pairs(&lines);
    }
    Some(result)
}
