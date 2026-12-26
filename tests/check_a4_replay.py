"""Independent, full-record NumPy reference. Does not generate production data."""
import csv
import hashlib
from pathlib import Path

import numpy as np


def verify_a4(raw, meta):
    root = Path(__file__).resolve().parents[1] / "hardware/lnb-v1/pcb"
    sim = root / "A4-review/simulation"
    result = meta["a4_replay"]
    assert result["model"]=="A4-3313-MHF7S-L1-traces-only" and result["connector_modeled"] is False
    assert result["trace_mm"]==[2.381,6.951]
    assert result["kind"] == "simulation" and result["sample_count"] == len(raw)
    assert not result["hardware_run"] and not result["release"]
    for name in ("analysis","stress"):
        source = root.parents[2]/"tools/iq/src"/(name+".rs")
        assert hashlib.sha256(source.read_bytes()).hexdigest() == result[name+"_sha256"]
    assert result["section_sha256"] == hashlib.sha256((sim/"section.csv").read_bytes()).hexdigest()
    for key, path in (("pcb_sha256", root/"SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2"),
                      ("power_sha256", sim/"adm7170.csv")):
        assert result[key] == hashlib.sha256(path.read_bytes()).hexdigest()
    with (sim/"adm7170.csv").open() as f:
        row = next(r for r in csv.DictReader(f) if r["case"] == "nominal")
        assert result["nominal_crossing_s"] == max(float(row[k]) for k in ("t_vco","t_rx","t_cp"))
    with (sim/"section.csv").open() as f:
        table = {(r["mask"], r["width_um"]):r for r in csv.DictReader(f)
                 if r["mesh"] == "24" and r["stack"] == "3313"}

    def segment(f, key, mm):
        r = table[key]
        z = float(r["z_ohm"])/50
        angle = 2*np.pi*f*mm/1000*np.sqrt(float(r["eps_eff"]))/299792458
        a, b = np.cos(angle), 1j*np.sin(angle)
        return np.array([[a,z*b],[b/z,a]]).transpose(2,0,1)

    def transfer(f, mm):
        abcd = segment(f, ("1","168"),mm)
        return abs(2/abcd.sum(axis=(1,2)))**2

    n, fs = 4096, int(meta["sample_rate_Hz"])
    rf = meta["center_Hz"] + np.fft.fftfreq(n,1/fs)
    intermediate = rf - {4:9600e6,6:10100e6}[meta["slot"]]
    mask = abs(intermediate-1975e6)<=120e6
    w = transfer(rf,2.381)*transfer(intermediate,6.951)*mask
    names = "control cw comb sweep burst noise image lo_pm combined".split()
    assert [r["case"] for r in result["cases"]] == names
    totals = np.zeros((9,2))
    active = result["nonlinear"]
    assert active["source_sha256"] == hashlib.sha256(
        (root.parents[2]/"tools/iq/src/active.rs").read_bytes()).hexdigest()
    def chain(x, gain):
        over = np.zeros(x.shape, dtype=bool)
        for g, p1, ip3 in ((24,-4.5,5), (gain,-15,-6) if gain == 27 else (gain,-11,-1)):
            p = abs(x)**2
            pmax = 10**(p1/10)
            over |= p > pmax
            cubic = -10**(-ip3/10)
            fifth = (10**(-1/20)-1-cubic*pmax)/pmax**2
            x = x*(1+cubic*p+fifth*p**2)*10**(g/20)
            if g == 24:
                x *= 10**(-2/20)
        return x, over

    assert [m["gain_db"] for m in active["two_tone"]] == [21,27]
    for mode in active["two_tone"]:
        gain = mode["gain_db"]
        assert [r["tone_dbm"] for r in mode["sweep"]] == [-75,-65,-55,-45,-40]
        for r in mode["sweep"]:
            t = np.arange(1024)/1024
            x = sum(np.exp(2j*np.pi*k*t) for k in (5,9))*10**(r["tone_dbm"]/20)
            y, over = chain(x,gain)
            assert bool(over.any()) == r["overrange"]
            if not over.any():
                db = 20*np.log10(abs(np.fft.fft(y)[[5,9,1,13]])/len(y))
                np.testing.assert_allclose([db[0],db[2]-db[0],db[3]-db[1]],
                    [r["u2_fundamental_dbm"],r["lower_dbc"],r["upper_dbc"]],atol=1e-7,rtol=0)
    cases = [(g,p) for g in (21,27) for p in (-65,-55,-45)]
    assert [(r["gain_db"],r["assumed_u1_dbm"]) for r in active["replay"]] == cases
    counts = np.zeros((6,2),dtype=int)
    energies = np.zeros((6,2,2))
    size = 32*n
    rms = np.sqrt(sum(np.square(raw[j:j+size].astype(float)).sum()
                      for j in range(0,len(raw),size))/len(raw))
    seed = 0x00413401
    def random():
        nonlocal seed
        seed = (1664525*seed+1013904223) % 2**32
        return seed/2**31-1

    for j in range(0,len(raw),size):
        y = raw[j:j+size].astype(float)
        x = (y[:,0]+1j*y[:,1])/rms
        k = j+np.arange(len(x))
        t = k/fs
        tone = lambda mhz: np.exp(2j*np.pi*mhz*1e6*t)
        cw = tone(3)/2
        comb = sum(tone(m) for m in (-11,-7,9,15))/5
        u = (k % (fs//1000))/fs
        sweep = .7*np.exp(2j*np.pi*(18e9*u*u-18e6*u))
        burst = 4*tone(-5)*(k%(fs//10000)<fs//500000)
        rnd = np.fromiter((random() for _ in range(2*len(x))),float).view(complex)/4
        image = np.conj(x)/10
        phase = np.exp(.12j*np.sin(2*np.pi*100000*t))
        combined = (x+cw+comb+sweep+burst+rnd+image)*phase
        for idx,(g,p) in enumerate(cases):
            inputs = np.stack((x,combined))*10**(p/20)
            outputs, over = chain(inputs,g)
            counts[idx] += over.sum(axis=1)
            energies[idx,0] += (abs(inputs)**2).sum(axis=1)*10**((22+g)/10)
            energies[idx,1] += (abs(outputs)**2).sum(axis=1)
        def spec(a):
            frames = np.pad(a, (0,-len(a)%n)).reshape(-1,n)
            return np.fft.fft(frames*np.hanning(n+1)[:-1])
        base = spec(x)
        for idx, a in enumerate((x,x+cw,x+comb,x+sweep,x+burst,x+rnd,x+image,x*phase,
                                 (x+cw+comb+sweep+burst+rnd+image)*phase)):
            f = spec(a)
            totals[idx] += [(abs(f)**2*w).sum(),(abs(f-base)**2*w).sum()]
    expected = totals/totals[0,0]
    for index,r in enumerate(active["replay"]):
        np.testing.assert_array_equal(r["overrange_samples"],counts[index])
        for col,loss in enumerate(r["compression_db"]):
            if counts[index,col]:
                assert loss is None
            else:
                ref = 10*np.log10(energies[index,0,col]/energies[index,1,col])
                np.testing.assert_allclose(loss,ref,atol=1e-8,rtol=0)
    actual = [[r["out_over_control"],r["error_over_control"]] for r in result["cases"]]
    np.testing.assert_allclose(actual,expected,rtol=1e-8,atol=1e-11)
    np.testing.assert_allclose(result["capture_pass_fraction"],
                               meta["simulation"]["ideal_240MHz_observed_power_fraction"],atol=1e-10,rtol=0)
    print("A4",meta["slot"],"max absolute ratio difference",np.max(abs(expected-actual)))
