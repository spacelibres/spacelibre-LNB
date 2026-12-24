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

end LNB
