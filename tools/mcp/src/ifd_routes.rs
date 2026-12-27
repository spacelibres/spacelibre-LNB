//! Read-only IFD junction check. Each call covers one complete net on one copper layer.
use serde_json::{json, Value};
use std::collections::BTreeMap;

pub(super) fn schema() -> Value {
    json!({"name":"lnb_ifd_routes", "annotations":{"readOnlyHint":true},
        "description":"Check a single IFD net/layer. Each segment: [x0_nm,y0_nm,x1_nm,y1_nm,signed_ccw_sweep_udeg], zero means line. Checks common endpoints only, not PCB approval.",
        "inputSchema":{"type":"object","required":["segments"],"additionalProperties":false,
            "properties":{"segments":{"type":"array","minItems":1,"maxItems":16384,
                "items":{"type":"array","minItems":5,"maxItems":5,"items":{"type":"integer"}}}}}})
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
    if args.as_object()?.len() != 1 || !(1..=16384).contains(&rows.len()) {
        return None;
    }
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
    Some(
        json!({"segments":rows.len(),"arcs":arcs,"smooth_joins":joins,"tips":tips,
        "violations":rejected,"scope":"shared_endpoints_only","hardware_run":false}),
    )
}
