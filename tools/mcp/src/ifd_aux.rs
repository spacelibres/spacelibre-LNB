//! Read-only ADI mux and control-path replay. No writes or implicit observations.
use serde_json::{json, Value};
use spacelibre_lnb::ifd_aux::{profile, qualify, Readback, CLOCK_TEST, SDATA_OD};

fn row<const N: usize>(v: &Value) -> Option<[u8; N]> {
    let input = v.as_array()?;
    if input.len() != N {
        return None;
    }
    let mut bytes = [0; N];
    for (b, item) in bytes.iter_mut().zip(input) {
        *b = u8::try_from(item.as_u64()?).ok()?;
    }
    Some(bytes)
}

pub fn check(args: &Value) -> Option<Value> {
    let a = args.as_object()?;
    if a.len() != 6 {
        return None;
    }
    let mux = profile(a.get("profile")?.as_str()?)?;
    let clock = a.get("clock")?.as_array()?;
    if clock.len() != 3 {
        return None;
    }
    let evidence = Readback {
        clock: [row(&clock[0])?, row(&clock[1])?, row(&clock[2])?],
        alarm: u8::try_from(a.get("alarm")?.as_u64()?).ok()?,
        adc: row(a.get("adc")?)?,
        echo: u8::try_from(a.get("echo")?.as_u64()?).ok()?,
    };
    let v = qualify(
        mux,
        u8::try_from(a.get("half_db")?.as_u64()?).ok()?,
        evidence,
    )?;
    Some(
        json!({"adc_fields":mux.adc,"dir_mask":mux.drive,"observe_mask":mux.observe,
        "gpo_sequence":CLOCK_TEST,"sdata_mode":SDATA_OD,"dsa_command":v.command,
        "clock_ok":v.clock_ok,"adc_ok":v.adc_ok,"echo_ok":v.echo_ok,
        "aux_oe_n_model":v.aux_oe_n,"hardware_run":false,"stream_authorized":false,
        "manufacturing_released":false}),
    )
}

pub fn schema() -> Value {
    let byte = json!({"type":"integer","minimum":0,"maximum":255});
    let code = json!({"type":"integer","minimum":0,"maximum":63});
    json!({"name":"lnb_ifd_aux","annotations":{"readOnlyHint":true},
      "description":"Offline ADI pin test. Supply ADC 0x40..42, HMC 0x7d and three [GPO1,GPO2,SDATA,lock+2*phase] rows, attenuation in half dB and delayed 6-bit echo. See hardware/ifd/adi/auxiliary.md.",
      "inputSchema":{"type":"object","additionalProperties":false,
        "required":["profile","adc","clock","alarm","half_db","echo"],
        "properties":{"profile":{"type":"string","enum":["idle","monitor","hop","transfer","trigger","trigger_alt"]},
        "adc":{"type":"array","minItems":3,"maxItems":3,"items":byte},
        "clock":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"array","minItems":4,"maxItems":4,"items":byte}},
        "alarm":byte,"half_db":code,"echo":code}}})
}
