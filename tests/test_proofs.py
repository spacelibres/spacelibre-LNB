from pathlib import Path
import re
import unittest


class ProofIndex(unittest.TestCase):
    def test_model_inventory(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "proofs/LNB.lean").read_text("utf8")
        self.assertNotRegex(source, r"\b(sorry|admit|axiom|native_decide)\b")
        names = set(re.findall(r"^theorem (\w+)", source, flags=re.M))
        self.assertTrue({"line_det", "cascade_det", "shunt_threshold"} <= names)
        self.assertTrue({"vertical_shunt", "trace_transmission"} <= names)
        self.assertTrue({"wav_image_power", "wav_tone_power"} <= names)
        self.assertTrue({"compression_endpoints","compression_cubic","im3_terms","guard_error",
                         "guard_ready","guard_latch","trip_headroom"} <= names)
        self.assertTrue({"launch_power", "replay_difference", "replay_normalization",
                         "replay_sweep", "replay_noise"} <= names)
        self.assertTrue({"tuning", "frequencies", "attenuation", "lock_bit", "friis",
                         "db_roundtrip", "db_of_product", "noise_power", "fft_split",
                         "iq_pair", "shift_index", "hann_nonnegative", "psd_integral",
                         "waterfall_average", "power_bounds", "peak_interval", "mixer_energy",
                         "mixer_phase", "passband", "doppler_residual", "v1_interlock",
                         "window_trip", "window_ratio_infeasible", "ax33_window", "set_range", "screened_rails", "active_set_window", "section_impedance"} <= names)
        self.assertTrue({"lock_pair", "sample_progress", "carrier_unique"} <= names)
        self.assertTrue({"copper_arc_length", "copper_series", "copper_segment", "copper_loss", "pass_balance",
                         "supply_shares", "heat_pair", "heat_passive", "heat_step", "heat_split",
                         "plate_balance", "heat_reciprocity", "capacitor_work"} <= names)

        self.assertTrue({"rx_deadline", "rx_next_epoch", "rx_tune_last", "rx_readback",
                         "rx_grant", "rx_revoke", "rx_stale", "rx_hold", "rx_status", "rx_block", "pass_shutdown"} <= names)
        self.assertTrue({"hse_readback", "hse_startup", "hse_epoch", "frame_ticks"} <= names)
        self.assertTrue({"tim2_wrap", "tim2_us", "tim2_reject", "land_spread"} <= names)
        self.assertTrue({"v2_bands", "v2_clock", "v2_gate", "ifd_v2_band", "ifd_v2_nco", "ifd_wrong_mode"} <= names)
        self.assertTrue({"ifd_band", "ifd_nco", "ifd_transport", "ifd_clock", "ifd_grid"} <= names)
        self.assertTrue({"ifd_tangent", "ifd_straight", "ifd_arc_join"} <= names)
        self.assertTrue({"ifd_param_range", "ifd_param_tip", "ifd_intersection",
                         "ifd_project_unique", "ifd_open_overlap", "ifd_det_bound"} <= names)
        self.assertTrue({"sdr_mixer", "sdr_period", "sdr_modes", "sdr_fold", "sdr_dc", "sdr_centers", "sdr_round", "sdr_pack", "sdr_fifo", "sdr_consecutive", "sdr_flag", "sdr_clip", "sdr_accum", "sdr_alias"} <= names)
        self.assertTrue({"adi_sideband", "adi_bands", "adi_tuning", "adi_link", "adi_ticks", "adi_pll_order", "adi_pll_nominal"} <= names)
        self.assertTrue({"boot_address","boot_fault","boot_sticky","boot_transfer","boot_range",
                         "boot_encoding","grid_kcl","grid_limit"} <= names)
        self.assertTrue({"session_pending","session_deadline","session_latch","session_issue",
                         "session_grant","session_adi_block","session_transport",
                         "session_fifo_step"} <= names)
        self.assertTrue({"clock_mode","clock_interval","clock_alarm","clock_trace",
                         "clock_step_drop"} <= names)
        self.assertTrue({"ifd_load_grid","ifd_load_ratio","ifd_rear_geometry"} <= names)
        self.assertTrue({"ifd_stencil_ratios", "ifd_stencil_bound", "ifd_stencil_neck", "ifd_stencil_step"} <= names)
        self.assertTrue({"ifd_key_nominal", "ifd_key_limit", "ifd_key_width_extremes"} <= names)
        self.assertTrue({"adc_lane_mask", "adc_multiframe", "adc_ddc_byte", "adc_ilas_checksum",
                         "adc_capture_window", "adc_time_guard", "adc_event_count", "adc_trace_gate"} <= names)
        self.assertTrue({"clk_set_range","clk_decay","clk_tail","clk_rail_gate","clk_ramp_fault",
                         "clk_split_budget","clk_split_set","clk_split_interval","clk_split_hold",
                         "clk_spi_guard","clk_pair_gate","clk_combined_gate","clk_charge_deficit",
                         "clk_vco_placement","clk_wake_input","clk_wake_pull",
                         "clk_wake_code","clk_wake_sequence","clk_pll1_quiet","cfg_pull_load"} <= names)
        self.assertTrue({"entry_rc_step","entry_rc_tail","entry_rc_round","entry_rc_width","entry_rc_poles"} <= names)
        self.assertTrue({"entry_charge_mean","entry_charge_time","entry_charge_demand",
                         "entry_charge_round","entry_charge_six","entry_charge_width","entry_charge_230"} <= names)
        self.assertTrue({"entry_load_floor","entry_slot_power","entry_bounds","entry_chain"} <= names)
        self.assertTrue({"entry_divider","entry_rounding","entry_surge","entry_surge_width"} <= names)
        doc = (root / "docs/verification.md").read_text("utf8")
        for name in names:
            self.assertIn(f"`{name}`", doc)
