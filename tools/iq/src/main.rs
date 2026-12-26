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
    if m["source"] == "1204-17-18.wav" {
        let sim = &m["relative_simulation"];
        let report = format!(
            r##"<!doctype html><html lang="zh"><meta charset="utf-8">
<title>SpaceLibre · WAV 基带分析</title><style>body{{max-width:1024px;margin:4% auto;font:16px/1.65 system-ui;color:#14314b;background:#f5f9fc;padding:0 3%}}img,svg{{width:100%;background:white}}b{{color:#067976}}aside{{display:flex;justify-content:space-between}}table{{width:100%;text-align:left}}td,th{{padding:8px;border-bottom:1px solid #ccdbe5}}</style>
<b>SPACELIBRE / RELATIVE BASEBAND</b><h1>1204-17-18.wav</h1>
<p>640 kS/s · PCM16 × 2 · {:.6} 秒 · {} 对样本</p>
<p>暂按左声道 + j 右声道分析。交换声道后频率符号反转。采集中心、绝对电平及信号来源未校准。</p>
<h2>平均功率谱密度</h2><p>4096 点 Hann 窗，间隔 156.25 Hz。相对全带平均值 ±20 dB 截显。最强频点 {} Hz。</p>
<svg viewBox="0 0 1024 200"><polyline fill="none" stroke="#087e80" stroke-width="1.2" points="{points}"/></svg>
<aside><span>−320 kHz</span><span>0</span><span>+320 kHz</span></aside>
<h2>时频瀑布图</h2><p>从上到下为采样时间，深蓝至橙红对应相对全带均值 −12 至 +12 dB。尾部 {} 个样本仅计入时域和仿真。</p>
<img src="waterfall.png" alt="基带时频瀑布图"><aside><span>−320 kHz</span><span>0</span><span>+320 kHz</span></aside>
<h2>离线数字仿真</h2><table><tr><th>独立工况</th><th>输出与原始功率之比</th></tr>
<tr><td>理想频移 +62.5 kHz（离散频率环绕）</td><td>{}</td></tr>
<tr><td>叠加 +62.5 kHz 单音，幅度为原始 RMS 的 10%</td><td>{}</td></tr>
<tr><td>叠加 10% 共轭镜像</td><td>{}</td></tr></table><p>结果仅描述相对基带，不代表 A4 的 Ku 全带响应、增益或误码率。</p>
<a href="manifest.json">数据指纹与结果</a> · <a href="psd.csv">频谱</a> · <a href="offset.csv">分段峰值</a> · <a href="simulation.csv">频移检查</a></html>"##,
            ms / 1000.,
            m["samples"],
            m["peak_Hz"],
            m["unwindowed_tail"],
            sim["translated_ratio"],
            sim["cw_ratio"],
            sim["image_ratio"]
        );
        fs::write(dir.join("report.html"), report)?;
        return Ok(());
    }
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
    let mut stress = String::new();
    if let Some(cases) = m["a4_replay"]["cases"].as_array() {
        stress.push_str("<h2>A4　干扰回放 <small>等效模型 · 未连接实板</small></h2><p>每项与同一份原始录波的无注入输出比较。差分功率包含人工干扰，不能解读为误码率或接收灵敏度。</p><table style='width:100%;text-align:left'><tr><th>工况</th><th>输出功率比</th><th>差分功率比</th><th>差分功率比（0～1.5）</th></tr>");
        for (row, label) in cases.iter().zip([
            "无注入",
            "单音",
            "多音",
            "扫频",
            "脉冲",
            "均匀噪声",
            "共轭镜像",
            "相位调制",
            "组合",
        ]) {
            let out = row["out_over_control"]
                .as_f64()
                .ok_or("invalid output ratio")?;
            let diff = row["error_over_control"]
                .as_f64()
                .ok_or("invalid error ratio")?;
            stress.push_str(&format!("<tr><td>{label}</td><td>{out:.6}</td><td>{diff:.6}</td><td><meter style='width:95%' max='1.5' value='{diff}'></meter></td></tr>"));
        }
        stress.push_str("</table><p>按 J1、J2 矩形焊盘和理想混频建模，未标定有源器件及供电耦合。量产放行冻结。</p>");
    }
    let active = &m["a4_replay"]["nonlinear"];
    if let Some(rows) = active["replay"].as_array() {
        stress.push_str("<h2>有源链路压缩 <small>独立情景 · 输入功率为假设值</small></h2><p>采用典型参数。只要任一样本越过模型的 1 dB 压缩点，整项停止给出压缩估计。</p><table style='width:100%;text-align:left'><tr><th>U2 增益</th><th>U1 输入</th><th>对照压缩</th><th>组合压缩</th><th>越界样本（对照 / 组合）</th></tr>");
        for row in rows {
            let loss = |i: usize| {
                row["compression_db"][i]
                    .as_f64()
                    .map(|v| format!("{v:.5} dB"))
                    .unwrap_or_else(|| "越界".to_owned())
            };
            stress.push_str(&format!(
                "<tr><td>{} dB</td><td>{} dBm</td><td>{}</td><td>{}</td><td>{} / {}</td></tr>",
                row["gain_db"],
                row["assumed_u1_dbm"],
                loss(0),
                loss(1),
                row["overrange_samples"][0],
                row["overrange_samples"][1]
            ));
        }
        stress.push_str("</table><h2>等幅双音互调 <small>合成激励 · 最小衰减</small></h2><table style='width:100%;text-align:left'><tr><th>U2 增益</th><th>每音输入</th><th>低侧 IM3</th><th>高侧 IM3</th></tr>");
        for mode in active["two_tone"].as_array().ok_or("missing modes")? {
            for row in mode["sweep"].as_array().ok_or("missing sweep")? {
                let level = |k: &str| {
                    row[k]
                        .as_f64()
                        .map(|v| format!("{v:.2} dBc"))
                        .unwrap_or_else(|| "越界".to_owned())
                };
                stress.push_str(&format!(
                    "<tr><td>{} dB</td><td>{} dBm</td><td>{}</td><td>{}</td></tr>",
                    mode["gain_db"],
                    row["tone_dbm"],
                    level("lower_dbc"),
                    level("upper_dbc")
                ));
            }
        }
        stress.push_str("</table>");
    }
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
{stress}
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
        return Err("usage: iq 4|6|wav|fixture|fixture16 RUN_ID".into());
    }
    let root = Path::new("data/derived");
    let dir = root.join(format!("iq-{}-{}", args[0], args[1]));
    let mut a = match args[0].as_str() {
        "4" => analysis::load(4)?,
        "6" => analysis::load(6)?,
        "wav" => analysis::wav::load()?,
        "fixture" | "fixture16" => {
            let (file, kind) = if args[0] == "fixture" {
                ("fixture.cf32", "<f4")
            } else {
                ("fixture.ci16", "<i2")
            };
            let bytes = fs::read(file)?;
            let mut a = analysis::decode(&bytes, kind, 50e6, 11575012500., 4, None)?;
            a.meta["source_kind"] = json!("synthetic");
            a.meta["source_sha256"] = json!(analysis::digest(&bytes));
            a
        }
        _ => return Err("expected 4, 6, wav, fixture or fixture16".into()),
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
