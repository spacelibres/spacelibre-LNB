"""Design checks only. No cable, converter, FPGA or host hardware used."""
import csv
from fractions import Fraction
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
V1 = ROOT / "hardware/lnb-v1/pcb"
IFD = ROOT / "hardware/ifd"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class IfdContract(unittest.TestCase):
    def test_interconnect_against_frozen_nets(self):
        pins = {(p["ref"], p["pin"]): p["net"] for p in rows(V1 / "V1-pins.csv")}
        v1 = {key: net for key, net in pins.items() if key[0] in {"J2", "J4"}}
        link = rows(IFD / "lnb-interface.csv")
        self.assertEqual(len(link), 31)
        self.assertEqual({(p["lnb_ref"], p["lnb_pin"]): p["lnb_net"] for p in link}, v1)
        bom = {p["ref"]: p["mpn"] for p in rows(V1 / "V1-bom.csv")}
        self.assertEqual([bom[r] for r in ("J2", "J4", "C2")],
                         ["20981-001E-02", "FPC-05F-24PH15", "0402CG101J500NT"])
        for group in ("U2.25 C2.1", "C2.2 J2.1", "U19.4 R21.1", "R21.2 J4.18",
                      "U2.15 U7.14 J4.11", "U7.15 J4.20"):
            self.assertEqual(len({pins[tuple(k.split("."))] for k in group.split()}), 1)
        for p in link:
            n = int(p["lnb_pin"])
            rf = p["lnb_ref"] == "J2"
            self.assertEqual(p["ifd_ref"], "J1" if rf else "J2")
            self.assertEqual(int(p["ifd_pin"]), n)
            if p["lnb_net"] == "GND":
                want = ("GND", "RETURN")
            elif rf:
                want = ("IF_IN", "RF_IN_50R_NO_BIAS")
            else:
                want = {11: ("LO_LOCK_SENSE", "HIZ_IN"), 18: ("REF25_IN", "HIZ_IN"),
                        20: ("-", "RESERVED_NC"), 25: ("-", "MECHANICAL"),
                        26: ("-", "MECHANICAL")}.get(n, ("-", "NC"))
            self.assertEqual((p["ifd_net"], p["ifd_mode"]), want, p)

    def test_v2_aliases_and_cross_mode_rejection(self):
        fs = 1_475_000_000
        spec = (IFD / "README.md").read_text("utf8")
        self.assertIn("|V1|8850～10600|1850～2100，1975|1855～2095|375～625|500|0 · `0xA9386823`|", spec)
        self.assertIn("|V2|8825～10575|1875～2125，2000|1880～2120|400～650|525|1 · `0xA4E1A08B`|", spec)
        shift = Fraction(0xA4E1A08B, 2**32) * fs
        error = shift - 950_000_000
        self.assertEqual(error, Fraction(225_000_000, 2**32))
        for delta in range(-125_000_000, 125_000_001, 100_000):
            for tone in (2_000_000_000 + delta, 950_000_000 - delta,
                         525_000_000 + delta, 2_425_000_000 - delta):
                alias = min(tone % fs, -tone % fs)
                self.assertEqual(alias, 525_000_000 + delta)
                self.assertGreaterEqual(alias - fs//4, 31_250_000)
                baseband = (alias + shift + fs//2) % fs - fs//2
                self.assertEqual(baseband, delta + error)
                self.assertLess(abs(baseband), 147_500_000)
        # V1 with V2 mixer and the inverse. One edge falls outside the protected band.
        for edge, wrong in [(375_000_000, shift), (650_000_000, Fraction(0xA9386823, 2**32)*fs)]:
            self.assertGreater(abs((edge + wrong + fs//2) % fs - fs//2), 147_500_000)

    def test_real_adc_fold_and_signed_mix(self):
        # A triangular folding map independent of the zone-specific Rust formula.
        fs = 25_000_000 * 59
        def fold(f, rate):
            return min(f % rate, -f % rate)
        channels = rows(ROOT / "data/reference/channels.csv")
        self.assertEqual([int(c["CH"]) for c in channels], list(range(1, 9)))
        for c in channels:
            for key, target in zip(("low", "test_low", "mid", "test_high", "high"),
                                   (1850, 1855, 1975, 2095, 2100)):
                self.assertEqual(int(c["RF_" + key]) - int(c["LO"]), target)
        shift = Fraction(0xA9386823, 2**32) * fs
        error = shift - 975_000_000
        self.assertTrue(0 < error < Fraction(1, 10))
        for offset in range(-125_000_000, 125_000_001, 100_000):
            f = 1_975_000_000 + offset
            alias = fold(f, fs)
            self.assertEqual(alias, 500_000_000 + offset)
            self.assertEqual(alias, fold(975_000_000 - offset, fs))
            self.assertEqual(alias, fold(2_450_000_000 - offset, fs))
            self.assertGreater(alias, fs // 4)
            baseband = (alias + shift + fs // 2) % fs - fs // 2
            self.assertEqual(baseband, offset + error)
            self.assertLess(abs(baseband), 147_500_000)
        # Two samples equidistant from 2 GHz would be indistinguishable at 1 GS/s.
        self.assertEqual(fold(1_950_000_000, 10**9), fold(2_050_000_000, 10**9))
        self.assertIn(1_500_000_000 // 4, range(350_000_000, 600_000_001))

    def test_published_grid_is_fractional(self):
        rate = 368_750_000
        frame = Fraction(rate, 750)
        self.assertEqual(frame, 491_666 + Fraction(2, 3))
        self.assertEqual(3 * frame, 1_475_000)
        self.assertEqual(3 * round(frame) - 3 * frame, 1)
        self.assertEqual(Fraction(240_000_000, rate), Fraction(192, 295))
        self.assertEqual(Fraction(240_000_000, 2 * 1024), Fraction(234375, 2))

    def test_frame_and_host_budget(self):
        iq = 368_750_000
        frames = iq // 2
        self.assertEqual(frames * 2 * 10, 3_687_500_000)
        self.assertEqual(frames * 2 * 4, iq * 4)
        self.assertEqual(Fraction(frames, 32), 2 * Fraction(2_950_000_000, 1024))
        data = iq * 4
        with_headers = data * Fraction(65536 + 64, 65536)
        self.assertLess(with_headers, 1_800_000_000)
        self.assertLess(1_800_000_000, Fraction(4 * 8_000_000_000 * 128, 8 * 130))
        self.assertGreater(Fraction(2**30, with_headers), Fraction(72, 100))
        self.assertEqual(data * 3600, 5_310_000_000_000)
