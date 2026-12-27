"""Optional local replay. Derived IF is synthetic. Never alters or uploads source data."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from scipy.signal import resample_poly

ROOT = Path(__file__).resolve().parents[1]
INPUTS = {
    "ucsd-0708de99": (4, 50, "<f4", "30fe9450f3bc17633b35ef5cb2b579eb9a47d41981989aebccd356a8f89a61c0"),
    "ut-qin-250-257": (6, 250, "<i2", "c69e82022d45173cdcaf1a5fdc8a2b864e2d61e85ae819af54b16002044adae3"),
}


def adi_image(exe, name, slot, x, rate):
    """Ideal rectangular analysis mask, NOT a silicon filter or an RF/Rust model."""
    wave = resample_poly(x[:, 0]+1j*x[:, 1], 2950, rate, window=("kaiser", 10))
    wave *= 4600/np.max(abs(wave))
    n = np.arange(len(wave))
    keep = abs(np.fft.fftfreq(len(n), d=1/2950)) <= 125
    for rev, center in (("V1", 1975), ("V2", 2000)):
        plan = json.loads(subprocess.check_output([exe, "adi", rev, str(slot)]))
        ftw = int(plan["ftw_hex"], 16) - 2**48
        mixer = np.exp(-2j*np.pi*n*(ftw/2**48))
        wanted = (wave*np.exp(2j*np.pi*n*(center/2950))).real
        def receive(signal):
            if not np.isfinite(signal).all() or np.max(abs(signal)) > 8191:
                raise ValueError("14-bit range")
            spectrum = np.fft.fft(np.rint(signal)*mixer)
            return 2*np.fft.ifft(spectrum*keep)[::8]
        clean = receive(wanted)
        def tone(f):
            return receive(wanted+2400*np.cos(2*np.pi*n*(f/2950))) - clean
        def db(y):
            return float(20*np.log10(np.sqrt(np.mean(abs(y)**2))/2400))
        image_mhz = 2950-center-50
        alias = tone(image_mhz)
        other = tone(2400)
        peak = np.fft.fftfreq(len(alias), d=1/368.75)[np.argmax(abs(np.fft.fft(alias)))]
        print(json.dumps(dict(kind="adi_ideal_mask", source=name, revision=rev, samples=len(n),
                              hardware_run=False, image_MHz=image_mhz, peak_MHz=float(peak),
                              alias_db=db(alias), blocker2400_db=db(other)), allow_nan=False))
        if abs(peak-50) > .001 or abs(db(alias)) > .01 or db(other) > -55:
            raise ValueError("ADI image or sideband")


def run(exe, name, tmp):
    slot, rate, fmt, digest = INPUTS[name]
    folder = ROOT / "data/raw" / name
    m = json.loads((folder / "manifest.json").read_bytes())
    path = (folder / m["payload"]).resolve()
    if (path.parent != folder.resolve() or m["sample_rate_Hz"] != rate*10**6
            or m["dtype"] != fmt or m["project_slot"] != slot or m["iq_order"] != "IQ"
            or m["files"][m["payload"]]["sha256"] != digest
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
        raise ValueError("source mismatch")
    x = np.fromfile(path, dtype=fmt, count=2*40*rate).astype(float).reshape(40*rate, 2)
    adi_image(exe, name, slot, x, rate)
    # Use the recorded baseband as an uncalibrated test waveform centered at zero.
    # Do not claim the generated IF was the original LO or actual satellite center.
    wave = resample_poly(x[:, 0] + 1j*x[:, 1], 1475, rate, window=("kaiser", 10))
    wave *= 1150 / np.max(abs(wave))
    n = np.arange(len(wave))
    take = n[96:-96:4]
    window = slice(512, -512)
    ref = wave[take][window]
    for rev, center in (("V1", 1975), ("V2", 2000)):
        wanted = (wave*np.exp(2j*np.pi*center/1475*n)).real
        signals = {}
        for case, tone in [("clean", None), ("outside", center-300), ("alias", 2400)]:
            sig = wanted.copy()
            if tone:
                sig += 600*np.cos(2*np.pi*tone/1475*n)
            if not np.isfinite(sig).all() or np.max(abs(sig)) > 2047:
                raise ValueError("invalid vector")
            src = tmp / f"{slot}-{rev}-{case}.if12"
            out = src.with_suffix(".iqw")
            (np.rint(sig).astype("<i2") & 4095).tofile(src)
            result = json.loads(subprocess.check_output([exe, "ddc", rev, src, out]))
            if result["flagged_pairs"] or result["pairs"] != len(take):
                raise ValueError("output shape or overflow")
            y = np.fromfile(out, dtype="<i2").reshape(-1, 2) >> 1
            signals[case] = ((y[:, 0]+1j*y[:, 1])/8)[window]
        def rms(a):
            return float(np.sqrt(np.mean(abs(a)**2)))
        def response(case):
            return 20*np.log10(rms(signals[case]-signals["clean"])/600)
        err = 20*np.log10(rms(signals["clean"]-ref)/rms(ref))
        record = dict(kind="synthetic_if_from_recording", hardware_run=False,
                      source=name, slot=slot, revision=rev, samples=len(n),
                      relative_error_db=float(err), outside_db=float(response("outside")),
                      alias_db=float(response("alias")))
        print(json.dumps(record, allow_nan=False))
        if not (err < -35 and record["outside_db"] < -45 and abs(record["alias_db"]) < 0.1):
            raise ValueError("offline regression failed")


if __name__ == "__main__":
    built = subprocess.check_output(["cargo","build","--locked","--features","sdr","--bin",
                                    "ifd-sdr","--message-format=json"], cwd=ROOT, text=True)
    binary = next(x["executable"] for x in map(json.loads, built.splitlines())
                  if x.get("executable") and x["target"]["name"] == "ifd-sdr")
    h = np.array(json.loads(subprocess.check_output([binary, "coefficients"]))["fir_q17"])
    f = np.fft.rfftfreq(2**19, d=1/1475)
    mag = np.abs(np.fft.rfft(h/131072, 2**19))
    lo, hi = mag[f <= 125].min(), mag[f <= 125].max()
    db = 20*np.log10([lo, hi, mag[f >= 221.25].max()])
    print(json.dumps(dict(kind="fir_grid_db", points=2**19, pass_min=db[0],
                          pass_max=db[1], stop_max=db[2]), allow_nan=False))
    if max(abs(db[:2])) >= .001 or db[2] >= -80:
        raise ValueError("FIR response")
    with tempfile.TemporaryDirectory() as folder:
        for dataset in INPUTS:
            run(binary, dataset, Path(folder))
