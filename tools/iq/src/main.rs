#![forbid(unsafe_code)]
mod analysis;

use analysis::{Analysis, H, N, W};
use serde_json::json;
use std::{env, fs, io::Write, path::Path, process::ExitCode};
type Error = Box<dyn std::error::Error>;

fn render(a: &Analysis, dir: &Path) -> Result<(), Error> {
    let m = &a.meta;
    let fs = m["sample_rate_Hz"].as_f64().unwrap();
    let span = fs / 1e6;
    let ms = m["duration_s"].as_f64().unwrap() * 1000.;
    let mean = m["integrated_psd"].as_f64().unwrap() / fs;
    let db = |p: f64| 10. * (p / mean).max(1e-12).log10();
    let colors = [
        [10., 18., 42.],
        [33., 66., 120.],
        [8., 150., 158.],
        [161., 223., 149.],
        [255., 217., 97.],
        [255., 101., 65.],
    ];
    let mut pixels = Vec::new();
    for &value in &a.image {
        let scale = ((db(value) + 12.) / 24. * 5.).clamp(0., 5.);
        let i = (scale as usize).min(4);
        for c in 0..3 {
            pixels.push(
                (colors[i][c] + (scale - i as f64) * (colors[i + 1][c] - colors[i][c])) as u8,
            );
        }
    }
    let mut encoder = png::Encoder::new(
        fs::File::create(dir.join("waterfall.png"))?,
        W as u32,
        H as u32,
    );
    encoder.set_color(png::ColorType::Rgb);
    let mut writer = encoder.write_header()?;
    writer.write_image_data(&pixels)?;
    writer.finish()?;
    let points: String = a
        .spectrum
        .iter()
        .enumerate()
        .map(|(i, &p)| {
            format!(
                "{:.2},{:.2} ",
                (i as f64 + 0.5) * 1024. / N as f64,
                (20. - db(p)).clamp(0., 40.) * 5.
            )
        })
        .collect();
    let dots: String = a.track.iter().filter_map(|&(t,v,_)|v.map(|f|format!(
        "<circle cx='{:.2}' cy='{:.2}' r='3.5' fill='#b74c26'><title>{:.4} ms / {f:.2} Hz</title></circle>",
        t*1000./ms*1024.,(150000.-f)/2000.,t*1000.))).collect();
    let half = span / 2.;
    let slot = &m["slot"];
    let fc = m["center_Hz"].as_f64().unwrap() / 1e6;
    let obw = m["obw99_Hz"].as_f64().unwrap() / 1e6;
    let step = m["track_grid_Hz"].as_f64().unwrap();
    let source = if m["source_kind"] == "synthetic" {
        "合成测试"
    } else {
        "第三方录波"
    };
    let note = if span < 240. {
        "局部采样，不能覆盖 240 MHz 信道。"
    } else {
        "覆盖标称信道，未扣除噪声与前端响应。"
    };
    let report = format!(
        r##"<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>SpaceLibre · CH{slot}</title>
<style>body{{max-width:1080px;margin:4% auto;background:#f7f9fb;color:#152d44;font:16px/1.6 system-ui;padding:0 4%}}h1{{letter-spacing:-1px}}h2{{font-size:19px;margin:30px 0 8px}}.axis,header{{display:flex;justify-content:space-between;font:14px/2 monospace;color:#43607a}}svg,img{{display:block;width:100%;background:white}}svg{{background:repeating-linear-gradient(#dfe6ed 0 1px,white 1px 25%)}}small{{font-weight:400;color:#42627a}}b{{color:#067976}}a{{color:#005977}}.bar{{background:linear-gradient(90deg,#0a122a,#214278,#08969e,#a1df95,#ffd961,#ff6541);height:9px}}</style>
<header><b>SPACELIBRE / IQ</b><span>{source} · v{}</span></header>
<h1>CH{slot}　{fc:.6} MHz</h1>
<p>{span} MS/s　·　{ms:.2} ms　·　{} 个复样本　·　含噪 99% 功率宽度 <b>{obw:.3} MHz</b></p><p>{note}</p>
<h2>平均功率谱密度　<small>相对全带平均值，纵轴 +20 至 −20 dB，每格 10 dB，超出截显</small></h2>
<svg viewBox="0 0 1024 200"><polyline fill="none" stroke="#087e80" stroke-width="1.2" points="{points}"/></svg>
<div class="axis"><span>−{half}</span><span>0 MHz</span><span>+{half}</span></div>
<h2>时频瀑布图　<small>横轴为相对录波中心的频偏，时间从上到下 0 至 {ms:.2} ms</small></h2>
<img src="waterfall.png" alt="1024 × 256 时频功率分布"><div class="axis"><span>−{half}</span><span>0 MHz</span><span>+{half}</span></div>
<div class="bar"></div><div class="axis"><span>≤ −12 dB</span><span>0 dB</span><span>≥ +12 dB</span></div>
<h2>中心附近峰值频偏　<small>上限 +150 kHz，中线 0，下限 −150 kHz，频率栅格 {step:.2} Hz</small></h2>
<svg viewBox="0 0 1024 150"><path stroke="#7292af" d="M0 75H1024"/>{dots}</svg>
<div class="axis"><span>0 ms</span><span>{ms:.2} ms</span></div>
<p>每点独立选峰。没有校准载波和卫星身份约束，不能解释为已确认的多普勒轨迹。功率未经绝对校准。</p>
<h2>理想接收机仿真　<small>不代表实板性能</small></h2>
<p>本振 {:.3} MHz，参考中频 1975 MHz，中心残差 {:+.3} Hz。以原波形为参考，分段注入 −62.5、0、+62.5 kHz，{} 个有参考窗口通过 0.01 Hz 误差检查。该结果只检验数值链路。</p>
<a href="psd.csv">频谱 CSV</a>　<a href="offset.csv">候选频偏 CSV</a>　<a href="simulation.csv">注入测试 CSV</a>　<a href="manifest.json">处理参数及校验</a></html>"##,
        spacelibre_lnb::VERSION,
        m["samples"],
        m["simulation"]["project_lo_Hz"].as_f64().unwrap() / 1e6,
        m["simulation"]["residual_Hz"].as_f64().unwrap(),
        a.injected.len()
    );
    fs::write(dir.join("report.html"), report)?;
    Ok(())
}

fn run() -> Result<(), Error> {
    let args: Vec<_> = env::args().skip(1).collect();
    if args.len() != 2
        || !(1..=48).contains(&args[1].len())
        || !args[1]
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
    {
        return Err("usage: iq 4|6|fixture|fixture16 RUN_ID".into());
    }
    let root = Path::new("data/derived");
    let dir = root.join(format!("iq-{}-{}", args[0], args[1]));
    let mut a = match args[0].as_str() {
        "4" => analysis::load(4)?,
        "6" => analysis::load(6)?,
        "fixture" | "fixture16" => {
            let (file, kind) = if args[0] == "fixture" {
                ("fixture.cf32", "<f4")
            } else {
                ("fixture.ci16", "<i2")
            };
            let bytes = fs::read(file)?;
            let mut a = analysis::analyze(&bytes, kind, 50e6, 11575012500., 4)?;
            a.meta["source_kind"] = json!("synthetic");
            a.meta["source_sha256"] = json!(analysis::digest(&bytes));
            a
        }
        _ => return Err("expected 4, 6, fixture or fixture16".into()),
    };
    fs::create_dir_all(root)?;
    fs::create_dir(&dir)?;
    let mut file = fs::File::create(dir.join("psd.csv"))?;
    writeln!(file, "offset_Hz,psd_native_squared_per_Hz")?;
    for (k, p) in a.spectrum.iter().enumerate() {
        writeln!(
            file,
            "{},{}",
            (k as f64 - N as f64 / 2.) * a.meta["df_Hz"].as_f64().unwrap(),
            p
        )?;
    }
    let mut file = fs::File::create(dir.join("offset.csv"))?;
    writeln!(file, "time_s,peak_offset_Hz,reciprocal_duration_Hz")?;
    for (t, v, res) in &a.track {
        writeln!(
            file,
            "{t},{},{res}",
            v.map(|x| x.to_string()).unwrap_or_default()
        )?;
    }
    let mut file = fs::File::create(dir.join("simulation.csv"))?;
    writeln!(file, "start_s,injected_Hz,estimated_Hz")?;
    for (t, f, v) in &a.injected {
        writeln!(file, "{t},{f},{v}")?;
    }
    render(&a, &dir)?;
    a.meta["run"] = json!(args[1]);
    a.meta["kind"] = json!("derived");
    a.meta["commit"] = json!(option_env!("LNB_COMMIT"));
    for name in [
        "psd.csv",
        "offset.csv",
        "simulation.csv",
        "waterfall.png",
        "report.html",
    ] {
        a.meta["sha256"][name] = json!(analysis::digest(&fs::read(dir.join(name))?));
    }
    fs::write(
        dir.join("manifest.json"),
        serde_json::to_vec_pretty(&a.meta)?,
    )?;
    println!("{}", dir.join("manifest.json").display());
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("iq: {e}");
            ExitCode::FAILURE
        }
    }
}
