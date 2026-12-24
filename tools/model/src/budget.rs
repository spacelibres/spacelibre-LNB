fn budget(loss: f64, gain: f64, nf: f64) -> (f64, f64) {
    let stages = [(-loss, loss), (24., 1.3), (-2., 2.), (gain, nf), (-2., 2.)];
    let (mut power, mut factor) = (1., 1.);
    for (g, noise) in stages {
        factor += (10_f64.powf(noise / 10.) - 1.) / power;
        power *= 10_f64.powf(g / 10.);
    }
    (10. * power.log10(), 10. * factor.log10())
}

/// Input loss, IC gain, total gain, noise figure (dB) and integrated noise (dBm).
pub fn cases() -> impl Iterator<Item = (f64, f64, f64, f64, f64)> {
    [0.2, 0.4, 0.7].into_iter().flat_map(|loss| {
        [(21., 5.2), (27., 4.2)].into_iter().map(move |(g, nf)| {
            let (gain, noise) = budget(loss, g, nf);
            let output = -174. + 10. * 240e6_f64.log10() + noise + gain;
            (loss, g, gain, noise, output)
        })
    })
}
