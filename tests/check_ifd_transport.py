"""Local-only SLIF 3 regression. No RF, ADC, JESD or host DMA measurements."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import tomllib
import wave

import numpy as np
from scipy.signal import resample_poly

from check_sdr_recordings import INPUTS
from test_ifd_transport import ROOT, cli, head, wire

WAV = "51f7d7b6e7b48ebeddf8ed82548bcda31ee8fa35925813c40a1611e64f6e3f53"


def fingerprint(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"fingerprint mismatch {path.name}")


def roundtrip(exe, name, codes, centers, rev=0, slot=0):
    n = len(centers)
    count, tail = divmod(len(codes), 16384 // n)
    if count < 2 or codes.shape[1:] != (n,2) or codes.dtype != "<i2":
        raise ValueError("unexpected test vector")
    words = codes[:count*(16384//n)].reshape(count,-1)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        src, dst = work/"source.jrx",work/"record.slif"
        with src.open("xb") as f:
            for seq, row in enumerate(words):
                f.write(head(n,seq,1 if rev else 4,magic=b"JRXD",rev=rev,slot=slot,
                             centers=centers+[0]*(4-n)))
                f.write(wire(row.tobytes(),n))
        report = cli(exe,"deframe",src,dst)
        if (report != cli(exe,"inspect",dst) or report["records"] != count
                or report["stream_authorized"] or report["header_sync_claim"]):
            raise ValueError("diagnostic record check failed")
        for i in range(n):
            out = work/f"band{i}.iqw"
            cli(exe,"extract",dst,str(i),out)
            expected = words.reshape(-1,n,2)[:,i,:]
            np.testing.assert_array_equal(np.fromfile(out,dtype="<i2").reshape(-1,2),expected)
        print(json.dumps(dict(source=name, kind="synthetic_transport", revision=rev or None,
                              bands=n, complete_records=count, discarded_tail_frames=tail,
                              pairs_checked=count*16384, hardware_run=False, stream_authorized=False)))


def recorded_if(exe, name):
    slot, rate, dtype, digest = INPUTS[name]
    folder = ROOT/"data/raw"/name
    meta = json.loads((folder/"manifest.json").read_bytes())
    path = (folder/meta["payload"]).resolve()
    if (path.parent != folder.resolve() or meta["project_slot"] != slot
            or meta["sample_rate_Hz"] != rate*10**6 or meta["dtype"] != dtype
            or meta["iq_order"] != "IQ" or meta["files"][path.name]["sha256"] != digest):
        raise ValueError("source identity")
    fingerprint(path,digest)
    xy = np.fromfile(path,dtype=dtype,count=320*rate).astype(float).reshape(160*rate,2)
    wave_if = resample_poly(xy[:,0]+1j*xy[:,1],2950,rate,window=("kaiser",10))
    wave_if *= 4200/np.max(abs(wave_if))
    t = np.arange(len(wave_if))/2950
    rng = np.random.default_rng(35)
    freq = np.fft.fftfreq(len(t),d=1/2950)
    for revision, center in [(1,1975),(2,2000)]:
        # Independent IF generation. Includes an alias, blocker and seeded noise.
        analog = ((wave_if*np.exp(2j*np.pi*center*t)).real
                  + 1100*np.cos(2*np.pi*(2950-center-50)*t)
                  + 1100*np.cos(2*np.pi*2400*t) + rng.normal(0,80,len(t)))
        if not np.isfinite(analog).all() or np.max(abs(analog)) > 8191:
            raise ValueError("synthetic ADC clipping")
        adc = np.rint(analog)
        for offsets, d, half in [([0],8,125),([-50,50],16,44),([-90,-30,30,90],24,24)]:
            centers = [int((center+delta)*1e6) for delta in offsets]
            channels = []
            for hz in centers:
                # Rectangular baseband mask only. No silicon filter assumption.
                x = adc*np.exp(-2j*np.pi*(hz/1e6)*t)
                y = 2*np.fft.ifft(np.fft.fft(x)*(abs(freq)<=half))[::d]
                channels.append(np.column_stack([y.real,y.imag]))
            codes = np.rint(np.stack(channels,axis=1))
            if not np.isfinite(codes).all() or codes.min() < -16384 or codes.max() > 16383:
                raise ValueError("synthetic output clipping")
            roundtrip(exe,name,(2*codes).astype("<i2"),centers,revision,slot)


def relative_wav(exe):
    # Preserve the stereo order. No RF metadata or I/Q order assigned.
    path = ROOT/"data/raw/1204-17-18.wav"
    fingerprint(path,WAV)
    with wave.open(str(path),"rb") as f:
        if f.getparams()[:4] != (2,2,640000,215173152):
            raise ValueError("WAV shape")
        stereo = np.frombuffer(f.readframes(65536),dtype="<i2").reshape(-1,2)
    # Four consecutive time slices as independent transport patterns only.
    # Centers and tick counters belong to a synthetic J4 fixture.
    codes = (stereo.reshape(4,16384,2).transpose(1,0,2) & -2).astype("<i2")
    roundtrip(exe,"relative_stereo_fixture",codes,[175000000,675000000,1975000000,2575000000])


if __name__ == "__main__":
    manifest = json.loads((ROOT/"target/verified.json").read_bytes())
    version = tomllib.loads((ROOT/"Cargo.toml").read_text("utf8"))["package"]["version"]
    if manifest["version"] != version:
        raise ValueError("verify this revision first")
    rel = "release/ifd-sdr"+(".exe" if os.name=="nt" else "")
    tool = ROOT/"target"/rel
    fingerprint(tool,manifest["sha256"][rel])
    for recording in INPUTS:
        recorded_if(tool,recording)
    relative_wav(tool)
