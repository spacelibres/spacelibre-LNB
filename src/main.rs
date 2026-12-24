use spacelibre_lnb::{Channel, VERSION};
use std::fmt::Write;
use std::io;

fn budget(loss: f64, gain: f64, nf: f64) -> (f64, f64) {
    let stages = [(-loss, loss), (24., 1.3), (-2., 2.), (gain, nf), (-2., 2.)];
    let (mut power, mut factor) = (1., 1.);
    for (g, noise) in stages {
        factor += (10_f64.powf(noise / 10.) - 1.) / power;
        power *= 10_f64.powf(g / 10.);
    }
    (10. * power.log10(), 10. * factor.log10())
}

fn main() -> io::Result<()> {
    let path = std::env::args_os().nth(1).unwrap_or_else(|| "channels.csv".into());
    let mut csv = String::from("\u{feff}CH,RF_low,RF_mid,RF_high,LO,N,INT_H_201,INT_L_200,Image_low,Image_high,Image_mid,RF_test_low,RF_test_high\r\n");
    println!("SpaceLibre-LNB {VERSION}");
    for i in 1..=8 {
        let channel = Channel::new(i).unwrap();
        let rf = channel.midpoint_mhz();
        let lo = channel.lo_mhz();
        let writes = channel.tuning_writes();
        write!(csv, "{i},{},{rf},{},{lo},{},0x{:02X},0x{:02X},{},{},{},{},{}\r\n",
            rf-125, rf+125, channel.divider(), writes[2].1, writes[3].1,
            lo-2100, lo-1850, lo-spacelibre_lnb::IF_MHZ, rf-120, rf+120).unwrap();
    }
    std::fs::write(path, csv)?;
    for loss in [0.2, 0.4, 0.7] {
        for (g, nf) in [(21., 5.2), (27., 4.2)] {
            let (gain, noise) = budget(loss, g, nf);
            let output = -174. + 10. * 240e6_f64.log10() + noise + gain;
            println!("Input loss {loss} dB, IC gain {g} dB: gain {gain:.2} dB, NF {noise:.2} dB, 240 MHz output noise {output:.2} dBm");
        }
    }
    Ok(())
}
