use spacelibre_lnb::{Channel, VERSION};
use std::fmt::Write;
use std::{env, fs, io, path::Path, process::ExitCode};

fn budget(loss: f64, gain: f64, nf: f64) -> (f64, f64) {
    let stages = [(-loss, loss), (24., 1.3), (-2., 2.), (gain, nf), (-2., 2.)];
    let (mut power, mut factor) = (1., 1.);
    for (g, noise) in stages {
        factor += (10_f64.powf(noise / 10.) - 1.) / power;
        power *= 10_f64.powf(g / 10.);
    }
    (10. * power.log10(), 10. * factor.log10())
}

fn generate(id: &str) -> io::Result<()> {
    let root = Path::new("target/plan");
    fs::create_dir_all(root)?;
    let dir = root.join(format!("run-{id}"));
    // Reserve a new directory exclusively. A failed run never replaces older results.
    fs::create_dir(&dir)?;
    let mut csv = String::from("\u{feff}CH,RF_low,RF_mid,RF_high,LO,N,INT_H_201,INT_L_200,Image_low,Image_high,Image_mid,RF_test_low,RF_test_high\r\n");
    for i in 1..=8 {
        let channel = Channel::new(i).unwrap();
        let rf = channel.midpoint_mhz();
        let lo = channel.lo_mhz();
        let writes = channel.tuning_writes();
        write!(csv, "{i},{},{rf},{},{lo},{},0x{:02X},0x{:02X},{},{},{},{},{}\r\n",
            rf-125, rf+125, channel.divider(), writes[2].1, writes[3].1,
            lo-2100, lo-1850, lo-spacelibre_lnb::IF_MHZ, rf-120, rf+120).unwrap();
    }
    fs::write(dir.join("channels.csv"), csv)?;
    let mut report = String::from("input_loss_dB,ic_gain_dB,gain_dB,nf_dB,noise_240MHz_dBm\r\n");
    for loss in [0.2, 0.4, 0.7] {
        for (g, nf) in [(21., 5.2), (27., 4.2)] {
            let (gain, noise) = budget(loss, g, nf);
            let output = -174. + 10. * 240e6_f64.log10() + noise + gain;
            write!(report, "{loss},{g},{gain:.2},{noise:.2},{output:.2}\r\n").unwrap();
        }
    }
    fs::write(dir.join("budget.csv"), report)?;
    // Only complete runs have a manifest.
    fs::write(dir.join("manifest.toml"), format!(
        "schema = 1\nkind = \"calculated\"\nversion = \"{VERSION}\"\nrun = \"{id}\"\nreference_MHz = 25\nif_MHz = {}\n",
        spacelibre_lnb::IF_MHZ
    ))
}

fn main() -> ExitCode {
    let mut args = env::args_os().skip(1);
    let flag = args.next();
    let token = args.next();
    let id = token.as_deref().and_then(|s| s.to_str()).unwrap_or("");
    if flag.as_deref() != Some("--run".as_ref())
        || !(1..=48).contains(&id.len())
        || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
        || args.next().is_some()
    {
        eprintln!("usage: plan --run ID  (1..48 ASCII letters, digits, - or _)");
        return ExitCode::from(2);
    }
    match generate(id) {
        Ok(()) => {
            println!("target/plan/run-{id}/manifest.toml");
            ExitCode::SUCCESS
        }
        Err(err) => {
            eprintln!("plan run {id}: {err}");
            ExitCode::FAILURE
        }
    }
}
