import Mathlib.Analysis.SpecialFunctions.Log.Basic
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Ring

/-! Exact mathematical models. Hardware behavior and IEEE-754 errors are outside these statements. -/
namespace LNB

def rf (s : ℕ) := 10825 + 250 * (s - 1)
def lo (s : ℕ) := rf s - 1975
def divider (s : ℕ) := lo s / 50

theorem tuning (s : ℕ) (h : 1 ≤ s ∧ s ≤ 8) :
    lo s = 8850 + 250 * (s - 1) ∧ 8700 ≤ lo s ∧ lo s ≤ 10700 ∧
    divider s = 177 + 5 * (s - 1) ∧ lo s = 2 * 25 * divider s ∧
    divider s / 256 = 0 ∧ divider s % 256 = divider s ∧ rf s + 125 ≤ 12700 := by
  unfold divider lo rf
  omega

theorem frequencies (s : ℕ) (h : 1 ≤ s ∧ s ≤ 8) :
    rf s - 125 = 10700 + 250 * (s - 1) ∧
    rf s + 125 = 10700 + 250 * s ∧
    rf s - 125 - lo s = 1850 ∧ rf s + 125 - lo s = 2100 ∧
    rf s - 120 - lo s = 1855 ∧ rf s + 120 - lo s = 2095 ∧
    lo s - (lo s - 2100) = 2100 ∧ lo s - (lo s - 1850) = 1850 ∧
    lo s - (lo s - 1975) = 1975 := by
  unfold lo rf
  omega

theorem attenuation (d : ℕ) (h : d ≤ 31) :
    31 - d ≤ 31 ∧ 31 - (31 - d) = d := by omega

theorem lock_bit (b : Fin 256) :
    (b.val &&& 1 = 1) ↔ b.val % 2 = 1 := by
  rw [Nat.and_one_is_mod]

-- Gain and noise factors are linear ratios. First element is the accumulated gain.
noncomputable def stage (a : ℝ × ℝ) (g f : ℝ) : ℝ × ℝ :=
  (a.1 * g, a.2 + (f - 1) / a.1)

-- Input loss l, amplifier g/n, filter loss b, mixer m/f, IF loss c.
theorem friis (l g n b m f c : ℝ) (hl : 0 < l) (hg : 0 < g)
    (hb : 0 < b) (hm : 0 < m) (hc : 0 < c) :
    stage (stage (stage (stage (stage (1, 1) (1/l) l) g n) (1/b) b) m f) (1/c) c =
    (g*m/(l*b*c), l*(n + (b*f-1)/g + b*(c-1)/(g*m))) := by
  apply Prod.ext <;> simp only [stage] <;>
    field_simp [hl.ne', hg.ne', hb.ne', hm.ne', hc.ne']
  all_goals ring

noncomputable def db (x : ℝ) := 10 * Real.log x / Real.log 10

noncomputable def ratio (d : ℝ) := Real.exp (d * Real.log 10 / 10)

theorem db_roundtrip (d : ℝ) : db (ratio d) = d := by
  have h : Real.log 10 ≠ 0 := (Real.log_pos (by norm_num : (1 : ℝ) < 10)).ne'
  unfold db ratio
  rw [Real.log_exp]
  field_simp

theorem db_of_product (a b : ℝ) (ha : 0 < a) (hb : 0 < b) :
    db (a*b) = db a + db b := by
  unfold db
  rw [Real.log_mul ha.ne' hb.ne']
  ring

theorem noise_power (density bandwidth factor gain : ℝ)
    (hd : 0 < density) (hw : 0 < bandwidth) (hf : 0 < factor) (hg : 0 < gain) :
    db (density * bandwidth * factor * gain) =
    db density + db bandwidth + db factor + db gain := by
  rw [db_of_product _ _ (mul_pos (mul_pos hd hw) hf) hg,
      db_of_product _ _ (mul_pos hd hw) hf, db_of_product _ _ hd hw]

-- Polynomial evaluation at a DFT twiddle. Valid for every complex z.
noncomputable def dftAt (x : ℕ → ℂ) (n : ℕ) (z : ℂ) := ∑ i ∈ Finset.range n, x i * z^i

theorem fft_split (x : ℕ → ℂ) (n : ℕ) (z : ℂ) :
    dftAt x (2*n) z =
    dftAt (fun i => x (2*i)) n (z^2) + z * dftAt (fun i => x (2*i+1)) n (z^2) := by
  unfold dftAt
  induction n with
  | zero => simp
  | succ n ih =>
    rw [Nat.mul_succ, Finset.sum_range_succ, Finset.sum_range_succ, ih,
      Finset.sum_range_succ, Finset.sum_range_succ]
    simp only [pow_succ, pow_mul]
    ring

theorem iq_pair (i n : ℕ) (h : i < n) : 2*i+1 < 2*n ∧ (2*i+1)/2 = i := by omega

theorem shift_index (i : ℕ) (h : i < 4096) :
    ((i + 2048) % 4096 + 2048) % 4096 = i ∧
    (i + 2048) % 4096 / 4 < 1024 := by omega

theorem hann_nonnegative (c : ℝ) (h : -1 ≤ c ∧ c ≤ 1) :
    0 ≤ (1-c)/2 ∧ (1-c)/2 ≤ 1 := by
  constructor
  · exact div_nonneg (sub_nonneg.mpr h.2) (by norm_num)
  · rw [div_le_iff₀ (by norm_num : (0:ℝ) < 2)]
    have a := sub_le_sub_left h.1 1
    exact a.trans (by norm_num)

-- For the unnormalized DFT, assuming the Parseval identity tested on every run.
theorem psd_integral (p e fs w n : ℝ) (hf : fs > 0) (hw : w > 0) (hn : n > 0)
    (hp : p = n * e) : p / (fs * w) * (fs/n) = e/w := by
  rw [hp]
  field_simp
  ring

theorem waterfall_average (a b w v : ℝ) (hw : 0 < w) (hv : 0 < v) :
    ((a/w)*w + (b/v)*v)/(w+v) = (a+b)/(w+v) := by
  rw [div_mul_cancel₀ a hw.ne', div_mul_cancel₀ b hv.ne']

theorem power_bounds (total left right : ℝ)
    (hl : left ≤ total/200) (hr : right ≤ total/200) :
    99 * total / 100 ≤ total - left - right := by
  calc
    _ = total - total/200 - total/200 := by ring
    _ ≤ _ := sub_le_sub (sub_le_sub_left hl total) hr

theorem peak_interval (k r : ℝ) (h : |k| ≤ r) (step : ℝ) (hs : 0 < step)
    (bound : r * step ≤ 150000) : |k * step| ≤ 150000 := by
  rw [abs_mul, abs_of_pos hs]
  exact (mul_le_mul_of_nonneg_right h hs.le).trans bound

theorem mixer_energy (i q c s : ℝ) (hu : c^2+s^2 = 1) :
    (i*c-q*s)^2 + (i*s+q*c)^2 = i^2+q^2 := by
  calc
    _ = (i^2+q^2)*(c^2+s^2) := by ring
    _ = _ := by rw [hu, mul_one]

theorem mixer_phase (x y a b : ℂ) :
    (x*a) * star x * star ((y*b) * star y) =
    (x * star x) * (y * star y) * (a * star b) := by
  simp only [star_mul, star_star]
  ring

theorem passband (f center lo ref : ℝ) :
    |f + (center - (lo + ref))| ≤ 120000000 ↔
      |(center + f - lo) - ref| ≤ 120000000 := by
  rw [show f + (center - (lo + ref)) = (center + f - lo) - ref by ring]

theorem doppler_residual (observed reference oscillator injected : ℝ)
    (h : observed = reference + oscillator + injected) :
    observed - reference - oscillator = injected := by rw [h]; ring

theorem a4_interlock (f : BitVec 8) :
    let power := (f &&& 0x25) == 0x24
    let rx := power && ((f &&& 0x58) == 0x48)
    let mute := !rx || ((f &&& 0x80) == 0)
    (power = (!f[0] && f[2] && f[5])) ∧
    (rx = (power && f[3] && !f[4] && f[6])) ∧
    (mute = (!(rx && f[7]))) := by
  bv_decide

end LNB
