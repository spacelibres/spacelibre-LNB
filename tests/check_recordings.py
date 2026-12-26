"""Independent NumPy reference for local, non-redistributed recording runs."""
import csv
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from check_a4_replay import verify_a4

ROOT = Path(__file__).resolve().parents[1]


def verify(slot, run):
    out = ROOT/"data/derived"/f"iq-{slot}-{run}"
    m = json.loads((out/"manifest.json").read_text("utf8"))
    folder = ROOT/"data/raw"/m["source_id"]
    original = json.loads((folder/"manifest.json").read_text("utf8"))
    src = folder/original["payload"]
    assert m["slot"] == original["project_slot"] == slot
    assert m["source_sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    for name, sha in m["sha256"].items():
        assert hashlib.sha256((out/name).read_bytes()).hexdigest() == sha
    raw = np.memmap(src, mode="r", dtype=original["dtype"]).reshape(-1,2)
    fs = original["sample_rate_Hz"]
    assert len(raw) == original["expected"] == m["samples"]
    verify_a4(raw, m)
    n = 4096
    power = np.zeros(n)
    energy = 0.
    with (out/"offset.csv").open() as fp:
        peaks = list(csv.DictReader(fp))
    block_size = 262144
    for index, start in enumerate(range(0,len(raw),block_size)):
        iq = raw[start:start+block_size].astype(float)
        x = iq[:,0]+1j*iq[:,1]
        if len(x) >= n:
            f = np.fft.fftfreq(block_size,1/fs)
            y = abs(np.fft.fft(x*np.hanning(len(x)+1)[:-1],n=block_size))
            idx = np.argmax(np.where(abs(f)<=150000, y, -1))
            np.testing.assert_allclose(float(peaks[index]["peak_offset_Hz"]),f[idx],atol=1e-6)
        padded = np.pad(x, (0, -len(x)%n)).reshape(-1,n)
        w = np.hanning(n+1)[:-1]
        power += (abs(np.fft.fft(padded*w,axis=1))**2).sum(axis=0)
        energy += (len(padded)-1)*(w@w) + (w[:(len(x)%n or n)]**2).sum()
    estimate = np.fft.fftshift(power)/(fs*energy)
    table = np.loadtxt(out/"psd.csv", delimiter=",",skiprows=1)
    np.testing.assert_allclose(table[:,0],np.fft.fftshift(np.fft.fftfreq(n,1/fs)),atol=1e-6)
    np.testing.assert_allclose(table[:,1],estimate,rtol=1e-9,atol=0)
    lo,hi = np.searchsorted(estimate.cumsum(),estimate.sum()*np.array([0.005,0.995]))
    assert m["obw99_Hz"] == (hi-lo+1)*fs/n
    sim = np.loadtxt(out/"simulation.csv",delimiter=",",skiprows=1,ndmin=2)
    assert len(sim)==len(peaks)==(len(raw)+block_size-1)//block_size
    np.testing.assert_array_equal(sim[:,1], np.resize([-62500,0,62500],len(sim)))
    np.testing.assert_allclose(sim[:,1],sim[:,2],rtol=0,atol=0.01)
    print(slot,len(raw),len(peaks),m["obw99_Hz"],"max PSD relative error",
          abs(table[:,1]/estimate-1).max(),"max injection error Hz",abs(sim[:,1]-sim[:,2]).max())


if __name__ == "__main__":
    if not __debug__ or len(sys.argv)!=2:
        raise SystemExit("usage: python tests/check_recordings.py RUN_ID (without -O)")
    for ch in (4,6):
        verify(ch,sys.argv[1])
