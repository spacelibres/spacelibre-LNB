//! Memoryless complex-envelope sensitivity. Power in mW at U1, not calibrated IQ.
use super::{json, Value, C, TAU};
fn mw(dbm: f64) -> f64 {
    10f64.powf(dbm / 10.)
}

#[derive(Clone, Copy)]
struct Device {
    p1: f64,
    r: f64,
}
impl Device {
    fn new(p1: f64, ip3: f64) -> Self {
        Self {
            p1: mw(p1),
            r: mw(p1 - ip3),
        }
    }
    // Fifth-order interpolation. No extrapolation beyond the single-tone P1dB.
    fn amplitude(self, p: f64) -> Option<f64> {
        let u = p / self.p1;
        if u > 1. {
            return None;
        }
        Some(1. - self.r * u + (self.r - (1. - 10f64.powf(-0.05))) * u * u)
    }
}
#[derive(Clone, Copy)]
struct Chain {
    lna: Device,
    converter: Device,
    link: f64,
    gain: f64,
}
impl Chain {
    fn new(high: bool) -> Self {
        // ADL8107 refers P1 to output after 1 dB compression, OIP3 to extrapolated output.
        Self {
            lna: Device::new(18.5 - 24. + 1., 29. - 24.),
            converter: if high {
                Device::new(-15., -6.)
            } else {
                Device::new(-11., -1.)
            },
            link: mw(24. - 2.),
            gain: mw(if high { 27. } else { 21. }),
        }
    }
    fn factor(self, p: f64) -> Option<f64> {
        let g = self.lna.amplitude(p)?;
        Some(g * self.converter.amplitude(p * self.link * g * g)?)
    }
    fn tones(self, dbm: i32) -> Value {
        let mut bins = [C::default(); 4];
        for i in 0..1024 {
            let phase = TAU * i as f64 / 1024.;
            let x = (C::from_polar(1., 5. * phase) + C::from_polar(1., 9. * phase))
                * mw(dbm as f64).sqrt();
            let Some(a) = self.factor(x.norm_sqr()) else {
                return json!({"tone_dbm":dbm,"overrange":true});
            };
            let y = x * (a * (self.link * self.gain).sqrt());
            for (bin, k) in bins.iter_mut().zip([5., 9., 1., 13.]) {
                *bin += y * C::from_polar(1. / 1024., -k * phase)
            }
        }
        let p = bins.map(|b| b.norm_sqr());
        json!({"tone_dbm":dbm,"overrange":false,"u2_fundamental_dbm":10.*p[0].log10(),
         "lower_dbc":10.*(p[2]/p[0]).log10(),"upper_dbc":10.*(p[3]/p[1]).log10()})
    }
}

pub(super) struct Run {
    chain: Chain,
    high: bool,
    dbm: i32,
    scale: f64,
    over: [usize; 2],
    sum: [f64; 2],
    out: [f64; 2],
}
impl Run {
    pub(super) fn cases() -> Vec<Self> {
        let mut runs = Vec::new();
        for high in [false, true] {
            for dbm in [-65, -55, -45] {
                runs.push(Self {
                    chain: Chain::new(high),
                    high,
                    dbm,
                    scale: mw(dbm as f64),
                    over: [0; 2],
                    sum: [0.; 2],
                    out: [0.; 2],
                })
            }
        }
        runs
    }
    pub(super) fn push(&mut self, relative: [f64; 2]) {
        for (j, p) in relative.into_iter().enumerate() {
            let input = p * self.scale;
            self.sum[j] += input;
            if let Some(g) = self.chain.factor(input) {
                self.out[j] += input * g * g;
            } else {
                self.over[j] += 1
            }
        }
    }
    pub(super) fn report(&self) -> Value {
        let loss = [0, 1].map(|i| {
            if self.over[i] == 0 {
                Some(-10. * (self.out[i] / self.sum[i]).log10())
            } else {
                None
            }
        });
        json!({"gain_db":if self.high{27}else{21},"assumed_u1_dbm":self.dbm,
   "overrange_samples":self.over,"compression_db":loss})
    }
}
pub(super) fn tones() -> Vec<Value> {
    [false, true]
        .into_iter()
        .map(|h| {
            json!({"gain_db":if h{27}else{21},
  "sweep":([-75,-65,-55,-45,-40].map(|level|Chain::new(h).tones(level)))})
        })
        .collect()
}
