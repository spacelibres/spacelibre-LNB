"""Optional local replay. Derived IF is synthetic. Never alters or uploads source data."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from scipy.signal import resample_poly
from test_ifd_session import batch, binary as build_binary, case, header, start, step

ROOT = Path(__file__).resolve().parents[1]
INPUTS = {
    "ucsd-0708de99": (4, 50, "<f4", "30fe9450f3bc17633b35ef5cb2b579eb9a47d41981989aebccd356a8f89a61c0"),
    "ut-qin-250-257": (6, 250, "<i2", "c69e82022d45173cdcaf1a5fdc8a2b864e2d61e85ae819af54b16002044adae3"),
}


def transport(exe, monitor, name, slot, rev, scratch, iq):
    """Pack complete diagnostic records only. No artificial tail or loss repair."""
    count, tail = divmod(len(iq), 16384)
    if (count,tail)!=(3,9848) or not np.isfinite(iq).all():
        raise ValueError("unexpected ADI diagnostic shape")
    values = np.rint(np.column_stack((iq.real,iq.imag))[:count*16384])
    if values.min() < -16384 or values.max() > 16383:
        raise ValueError("unrepresentable signed payload")
    words = (values*2).astype("<i2").reshape(count,16384,2)
    heads = [header(i,slot,int(rev[1:])) for i in range(count)]
    records = [bytes(h)+w.tobytes() for h,w in zip(heads,words,strict=True)]
    file = scratch / f"{name}-{rev}.slif"
    file.write_bytes(b"".join(records))
    report = json.loads(subprocess.check_output([exe,"inspect",file]))
    if (report["records"]!=count or report["slot"]!=slot or report["revision"]!=rev
            or report["ticks_per_pair"]!=8 or report["flagged_pairs"]!=0
            or report["stream_authorized"] or report["header_sync_claim"]):
        raise ValueError("invalid diagnostic transport")
    recovered = np.frombuffer(file.read_bytes(),dtype="<i2").reshape(count,-1)[:,32:]
    np.testing.assert_array_equal(recovered.reshape(-1,2)>>1,values)
    # Exact byte order and independent CLI rejection on missing, reordered,
    # duplicated or torn DMA completions. The payload itself has no CRC.
    a,b,c = records
    for bad in (a+c, a+c+b, a+b+b+c, (a+b+c)[:-1]):
        damaged = scratch / "fault.slif"
        damaged.write_bytes(bad)
        run = subprocess.run([exe,"inspect",damaged],capture_output=True)
        if run.returncode!=2 or run.stdout or not json.loads(run.stderr)["error"]:
            raise ValueError("DMA corruption not rejected")
    def replay(blocks):
        return case(start()+[step(i+6,block=h) for i,h in enumerate(blocks)],
                    slot=slot,lnb_revision=rev)
    good,gap = batch(monitor,[replay(heads),replay(heads[::2])])
    if (good["first_fault"] is not None or good["valid_header_count"]!=count
            or gap["first_fault"]["reason"]!="discontinuity" or gap["valid_header_count"]!=1
            or any(r["hardware_run"] or r["stream_authorized"] for r in (good,gap))):
        raise ValueError("session mismatch")
    print(json.dumps(dict(kind="synthetic_adi_slif",hardware_run=False,source=name,revision=rev,
                          pairs=len(iq),complete_blocks=count,discarded_tail_pairs=tail,
                          invalid_files_rejected=4,stream_authorized=False)))


def adi_image(exe, name, slot, x, rate, capture=None):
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
        if capture is not None:
            monitor,scratch = capture
            # Synthetic ADC codes. Seed fixed for a reproducible stress vector.
            image = 2950-center-50
            perturb = (1200*np.cos(2*np.pi*n*(image/2950))
                       +1200*np.cos(2*np.pi*n*(2400/2950))
                       +np.random.default_rng(20261228).normal(0,80,len(n)))
            mixed = receive(wanted+perturb)
            delta = mixed-clean
            peak = np.fft.fftfreq(len(delta),d=1/368.75)[np.argmax(abs(np.fft.fft(delta)))]
            if abs(peak-50)>.001:
                raise ValueError("unexpected image location")
            transport(exe,monitor,name,slot,rev,scratch,mixed)
            continue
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


def run(exe, name, tmp, monitor):
    slot, rate, fmt, digest = INPUTS[name]
    folder = ROOT / "data/raw" / name
    m = json.loads((folder / "manifest.json").read_bytes())
    path = (folder / m["payload"]).resolve()
    if (path.parent != folder.resolve() or m["sample_rate_Hz"] != rate*10**6
            or m["dtype"] != fmt or m["project_slot"] != slot or m["iq_order"] != "IQ"
            or m["files"][m["payload"]]["sha256"] != digest
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
        raise ValueError("source mismatch")
    segment = np.fromfile(path, dtype=fmt, count=2*160*rate).astype(float).reshape(160*rate, 2)
    adi_image(exe, name, slot, segment, rate, (monitor,tmp))
    x = segment[:40*rate]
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
        monitor = build_binary("lnb-mcp","mcp")
        for dataset in INPUTS:
            run(binary, dataset, Path(folder),monitor)
