"""Independent full-recording regression. No write access to the WAV."""
import hashlib
import json
from pathlib import Path
import sys
import wave

import numpy as np


def verify(run):
    source = Path("data/raw/1204-17-18.wav")
    report = Path("data/derived") / ("iq-wav-" + run)
    meta = json.loads((report / "manifest.json").read_text())
    assert meta["center_Hz"] is None
    with source.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == meta["sha256"]["input"]
    for name in ("offset.csv", "psd.csv", "report.html", "simulation.csv", "waterfall.png"):
        assert hashlib.sha256((report / name).read_bytes()).hexdigest() == meta["sha256"][name]
    n, rate = 4096, 640000
    spec = np.zeros(n)
    sums = np.zeros(5, dtype=np.int64)
    energies = np.zeros(4)
    endpoints = np.zeros(2, dtype=np.int64)
    with wave.open(str(source)) as f:
        assert f.getparams()[:4] == (2, 2, rate, 215173152)
        total = f.getnframes()
        tone = np.exp(2j*np.pi*62500*np.arange(n)/rate)
        window = np.hanning(n+1)[:-1]
        rms = np.sqrt(sum(meta["pcm_sums_l_r_ll_rr_lr"][2:4])/total)
        for _ in range(0, total, 64*n):
            data = np.frombuffer(f.readframes(64*n), dtype="<i2").reshape(-1, 2)
            endpoints += ((data == -32768) | (data == 32767)).sum(axis=0)
            x, y = data.astype(np.int64).T
            sums += [x.sum(), y.sum(), x@x, y@y, x@y]
            z = x+1j*y
            c = np.resize(tone, len(z))
            for i, signal in enumerate((z, z*c, z+.1*rms*c, z+.1*z.conj())):
                energies[i] += np.sum(abs(signal)**2)
            a = z[:len(z)//n*n].reshape(-1, n)
            spec += (abs(np.fft.fft(a*window, axis=1))**2).sum(axis=0)
    np.testing.assert_equal(sums, meta["pcm_sums_l_r_ll_rr_lr"])
    np.testing.assert_equal(endpoints, meta["endpoint_counts"])
    ref = np.fft.fftshift(spec)/(rate*(window@window)*(total//n))
    psd = np.loadtxt(report/"psd.csv", skiprows=1, delimiter=",")
    np.testing.assert_allclose(ref, psd[:, 1], rtol=1e-10)
    np.testing.assert_equal(psd[:, 0], np.fft.fftshift(np.fft.fftfreq(n, 1/rate)))
    sim = meta["relative_simulation"]
    np.testing.assert_allclose(energies[1:]/energies[0],
        [sim[k+"_ratio"] for k in ("translated", "cw", "image")], rtol=1e-10)
    shifts = np.loadtxt(report/"simulation.csv", skiprows=1, delimiter=",")
    np.testing.assert_allclose(shifts[:, 2], 62500, rtol=1e-10)
    print("WAV OK", total, energies/energies[0], "peak Hz", psd[ref.argmax(), 0])
    print("central 240 kHz fraction", ref[abs(psd[:, 0]) < 120000].sum()/ref.sum())


if __name__ == "__main__":
    verify(sys.argv[1])
