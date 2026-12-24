//! Read-only, line-delimited MCP. No hardware, network, file writes or credentials.
#![forbid(unsafe_code)]
use serde_json::{json, Value};
use spacelibre_lnb::{attenuation_code, locked, Channel, IF_MHZ, VERSION};
use std::io::{self, BufRead, Write};

#[path = "../../model/src/budget.rs"]
mod model;

#[path = "../../iq/src/analysis.rs"]
mod analysis;

const PROTOCOL: &str = "2025-06-18";
const TOOLS: [(&str, &str, &str, u8, u8); 6] = [
    ("lnb_channel", "Calculate ADMV4640 tuning writes, 25 MHz PFD; no hardware IO", "slot", 1, 8),
    ("lnb_attenuation", "Encode integer attenuation in dB for 0x300", "db", 0, 31),
    ("lnb_lock", "Decode supplied 0x24D status byte; no device read", "status", 0, 255),
    ("lnb_budget", "Design estimates only: loss 0.2/0.4/0.7 dB, each with 21 then 27 dB IC gain", "scenario", 1, 6),
    ("lnb_iq", "Read verified local CH4 or CH6 recording, return uncalibrated analysis and candidate offsets", "slot", 4, 6),
    ("lnb_a4", "Local interlocks: OUT1 OUT2 OC_N WIN_OK EXT_SEL request configured lock, LSB first", "flags", 0, 255),
];

fn error(id: &Value, code: i32, message: &str) -> Value {
    json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":message}})
}

fn call(params: &Value) -> Option<Value> {
    let name = params["name"].as_str()?;
    let index = TOOLS.iter().position(|t| t.0 == name)?;
    let (_, _, key, min, max) = TOOLS[index];
    let args = params["arguments"].as_object()?;
    let n = u8::try_from(args.get(key)?.as_u64()?).ok()?;
    if args.len() != 1 || !(min..=max).contains(&n) {
        return None;
    }
    let result = match name {
        "lnb_a4" => {
            let s = spacelibre_lnb::a4::interlock(n);
            json!({"rf_req":s.rf_req,"mcu_on":s.mcu_on,"mcu_mute":s.mcu_mute})
        }
        "lnb_iq" if n != 5 => {
            let Ok(a) = analysis::load(n) else {
                return Some(
                    json!({"content":[{"type":"text","text":"Local data missing or validation failed"}],"isError":true}),
                );
            };
            let data = json!({"kind":"derived","version":VERSION,"result":a.meta,
                "offset_columns":["time_s","peak_offset_Hz","reciprocal_duration_Hz"],
                "offsets":a.track,"fft_bins":a.spectrum.len(),"waterfall_pixels":a.image.len(),
                "simulation_columns":["start_s","injected_Hz","estimated_Hz"],"simulation":a.injected});
            return Some(
                json!({"content":[{"type":"text","text":data.to_string()}],"isError":false}),
            );
        }
        "lnb_channel" => {
            let c = Channel::new(n)?;
            json!({"slot":n,"rf_mid_MHz":c.midpoint_mhz(),"lo_MHz":c.lo_mhz(),
                   "if_MHz":IF_MHZ,"divider":c.divider(),"writes":c.tuning_writes()})
        }
        "lnb_attenuation" => json!({"db":n,"code":attenuation_code(n)?}),
        "lnb_lock" => json!({"status":n,"locked":locked(n)}),
        "lnb_budget" => {
            let (loss, g, gain, nf, output) = model::cases().nth(usize::from(n - 1))?;
            json!({"scenario":n,"input_loss_dB":loss,"ic_gain_dB":g,"gain_dB":gain,
                   "nf_dB":nf,"noise_240MHz_dBm":output})
        }
        _ => return None,
    };
    let data = json!({"kind":"calculated","version":VERSION,"result":result});
    Some(json!({"content":[{"type":"text","text":data.to_string()}],"isError":false}))
}

fn handle(line: &str, phase: &mut u8) -> Option<Value> {
    let Ok(req) = serde_json::from_str::<Value>(line) else {
        return Some(error(&Value::Null, -32700, "Parse error"));
    };
    let id = &req["id"];
    if req["jsonrpc"] != "2.0"
        || !req["method"].is_string()
        || (req.get("id").is_some() && !id.is_string() && !id.is_i64() && !id.is_u64())
    {
        return Some(error(&Value::Null, -32600, "Invalid request"));
    }
    let method = req["method"].as_str()?;
    if id.is_null() {
        if method == "notifications/initialized" && *phase == 1 {
            *phase = 2;
        }
        return None;
    }
    let p = &req["params"];
    let result = match method {
        "initialize" if *phase == 0 && p["protocolVersion"].is_string() => {
            *phase = 1;
            json!({"protocolVersion":PROTOCOL,"capabilities":{"tools":{}},
                   "serverInfo":{"name":"spacelibre-lnb","version":VERSION}})
        }
        "ping" => json!({}),
        _ if *phase != 2 => return Some(error(id, -32002, "Initialize first")),
        "tools/list" => {
            let tools: Vec<_> = TOOLS.iter().map(|&(name,description,key,min,max)| {
                let schema = if name == "lnb_iq" { json!({"type":"integer","enum":[4,6]}) }
                    else { json!({"type":"integer","minimum":min,"maximum":max}) };
                json!({
                "name":name, "description":description,"annotations":{"readOnlyHint":true},
                "inputSchema":{"type":"object","required":[key],"additionalProperties":false,
                    "properties":{(key):schema}}
            })}).collect();
            json!({"tools":tools})
        }
        "tools/call" => match call(p) {
            Some(result) => result,
            None => return Some(error(id, -32602, "Invalid tool or arguments")),
        },
        _ => return Some(error(id, -32601, "Method not found")),
    };
    Some(json!({"jsonrpc":"2.0","id":id,"result":result}))
}

fn main() -> io::Result<()> {
    let mut phase = 0;
    let mut stdout = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        if let Some(reply) = handle(&line?, &mut phase) {
            writeln!(stdout, "{reply}")?;
            stdout.flush()?;
        }
    }
    Ok(())
}
