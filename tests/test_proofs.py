from pathlib import Path
import re
import unittest


class ProofIndex(unittest.TestCase):
    def test_model_inventory(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "proofs/LNB.lean").read_text("utf8")
        self.assertNotRegex(source, r"\b(sorry|admit|axiom|native_decide)\b")
        names = set(re.findall(r"^theorem (\w+)", source, flags=re.M))
        self.assertTrue({"tuning", "frequencies", "attenuation", "lock_bit", "friis",
                         "db_roundtrip", "db_of_product", "noise_power", "fft_split",
                         "iq_pair", "shift_index", "hann_nonnegative", "psd_integral",
                         "waterfall_average", "power_bounds", "peak_interval", "mixer_energy",
                         "mixer_phase", "passband", "doppler_residual", "a4_interlock"} <= names)
        doc = (root / "docs/verification.md").read_text("utf8")
        for name in names:
            self.assertIn(f"`{name}`", doc)
