import Mathlib.Analysis.SpecialFunctions.Log.Basic
import Mathlib.Data.Complex.Trigonometric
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

theorem v1_interlock (f : BitVec 8) :
    let power := (f &&& 0x2d) == 0x20
    let rx := power && ((f &&& 0x50) == 0x40)
    let mute := !rx || ((f &&& 0x80) == 0)
    (power = (!f[0] && !f[2] && !f[3] && f[5])) ∧
    (rx = (power && !f[4] && f[6])) ∧
    (mute = (!(rx && f[7]))) := by
  bv_decide

theorem window_trip (v t b i : ℚ) (hb : 0 < b) :
    (v * (t+b) * 1000000 + i*t*b) / (b*1000000) =
    v + t * (v / b + i / 1000000) := by
  field_simp
  ring

theorem window_ratio_infeasible (ratio : ℚ) (h : 387 * ratio ≥ 3150) :
    404 * ratio > 3229 := by
  linarith

theorem ax33_window (e h : ℚ) (lo : -90 ≤ e) (hi : e ≤ 90)
    (a : 30 ≤ h) (b : h ≤ 80) :
    (-60 ≤ e + h ∧ e + h ≤ 170) ∧
    (-170 ≤ e - h ∧ e - h ≤ 60) ∧
    (3200930 ≤ 3230000 + 323 * e ∧ 3230000 + 323 * e ≤ 3259070) ∧
    (3210620 ≤ 3230000 + 323 * (e + h) ∧ 3230000 + 323 * (e + h) ≤ 3284910) ∧
    (3312710 ≤ 3370000 + 337 * (e - h) ∧ 3370000 + 337 * (e - h) ≤ 3390220) ∧
    (3339670 ≤ 3370000 + 337 * e ∧ 3370000 + 337 * e ≤ 3400330) := by
  constructor
  · constructor <;> linarith
  · exact ⟨⟨by linarith, by linarith⟩, ⟨by linarith, by linarith⟩,
      ⟨by linarith, by linarith⟩, ⟨by linarith, by linarith⟩, ⟨by linarith, by linarith⟩⟩

-- nA times milliohm gives pV. Endpoint inequalities are checked before assembly.
theorem set_range (lo hi i r e d : ℚ)
    (hr : 0 ≤ r) (il : lo ≤ i) (ih : i ≤ hi)
    (dl : -e ≤ d) (dh : d ≤ e)
    (a : (3295000 + e) * 1000000 ≤ lo * r)
    (b : hi * r ≤ (3305000 - e) * 1000000) :
    3295000 ≤ i*r / 1000000 + d ∧ i*r / 1000000 + d ≤ 3305000 := by
  constructor
  · linarith [mul_le_mul_of_nonneg_right il hr]
  · linarith [mul_le_mul_of_nonneg_right ih hr]

theorem section_impedance (a b : ℝ) (ha : 0 < a) (hb : 0 < b) :
    (10^15 / (299792458 * Real.sqrt (a*b)))^2 =
    (10^15 / 299792458)^2 / (a*b) ∧ (b/a)*a = b := by
  constructor
  · rw [div_pow, mul_pow, Real.sq_sqrt (mul_pos ha hb).le, div_pow]
    ring
  · exact div_mul_cancel₀ _ ha.ne'

theorem active_set_window (r o b : ℚ) (hr : -6000 ≤ r ∧ r ≤ 6000)
    (ho : -2000 ≤ o ∧ o ≤ 2000) (hb : -3000 ≤ b ∧ b ≤ 3000) :
    3284910 < 3300000 + r + o + b ∧ 3300000 + r + o + b < 3312710 := by
  rcases hr with ⟨h1,h2⟩
  rcases ho with ⟨h3,h4⟩
  rcases hb with ⟨h5,h6⟩
  constructor <;> linarith

theorem screened_rails (lo hi v p r : ℤ)
    (hl : 3295000 ≤ lo) (hh : hi ≤ 3305000) (hv : lo ≤ v ∧ v ≤ hi)
    (hp : 3670000 ≤ p ∧ p ≤ 3770000) (hr : 4166000 ≤ r ∧ r ≤ 4266000) :
    |v - 3300000| ≤ 5000 ∧ 396000 ≤ r - p ∧ r - p ≤ 596000 := by
  rw [abs_le]
  omega

-- ABCD with the imaginary unit factored out of both off-diagonal terms.
theorem line_det (z co si : ℝ) (hz : z ≠ 0) (h : co^2 + si^2 = 1) :
    co * co + (z * si) * (si / z) = 1 := by
  calc
    _ = co^2 + si^2 := by field_simp; ring
    _ = 1 := h

theorem cascade_det (a b c d e f g h : ℝ) :
    (a*e-b*g)*(d*h-c*f) + (a*f+b*h)*(c*e+d*g) =
    (a*d+b*c)*(e*h+f*g) := by ring

-- B and C are normalized by the real port impedance with j factored out.
theorem launch_power (a b c d : ℝ) (h : a*d+b*c = 1) :
    0 < 4 / ((a+d)^2+(b+c)^2) ∧ 4 / ((a+d)^2+(b+c)^2) ≤ 1 := by
  have e : (a+d)^2+(b+c)^2 = 4*(a*d+b*c)+(a-d)^2+(b-c)^2 := by ring
  rw [e,h,mul_one]
  have k := add_le_add (le_refl (4:ℝ)) (add_nonneg (sq_nonneg (a-d)) (sq_nonneg (b-c)))
  rw [add_zero, ← add_assoc] at k
  have p := lt_of_lt_of_le (show (0:ℝ) < 4 by norm_num) k
  exact ⟨div_pos (by norm_num) p, (div_le_one p).mpr k⟩

theorem replay_difference (i q x y w : ℝ) :
    w * (((i+x)-i)^2+((q+y)-q)^2) = w*(x^2+y^2) := by ring

theorem replay_normalization (signal delta rms : ℝ) (hr : rms ≠ 0) :
    (delta/rms^2)/(signal/rms^2) = delta/signal := by
  exact div_div_div_cancel_right₀ (pow_ne_zero 2 hr) delta signal

theorem replay_sweep (t h : ℝ) (hh : h ≠ 0) :
    ((t+h)*(-18000000+18000000000*(t+h)) - t*(-18000000+18000000000*t))/h =
    -18000000+36000000000*t+18000000000*h := by field_simp; ring

theorem replay_noise (x : ℕ) :
    (1664525*x+1013904223) % 4294967296 < 4294967296 :=
  Nat.mod_lt _ (by decide)

-- Normalized amplitude, where u=P/P1, r=P1/IP3, c=1-10^(-1/20).
def compression (u r c : ℝ) := 1 - r*u + (r-c)*u*u

theorem compression_endpoints (r c : ℝ) :
    compression 0 r c = 1 ∧ compression 1 r c = 1-c := by
  unfold compression
  constructor <;> ring

theorem compression_cubic (p p1 ip3 c : ℝ) (h : p1 ≠ 0) :
    compression (p/p1) (p1/ip3) c =
      1-p/ip3+(p1/ip3-c)*(p/p1)^2 := by
  have t : p1/ip3*(p/p1) = p/ip3 := by
    rw [div_mul_div_comm, mul_comm p1 p]
    exact mul_div_mul_right _ _ h
  unfold compression
  rw [t]
  ring

-- z and w denote the two complex unit phasors. Laurent coefficients
-- of |z+w|²(z+w) after clearing z*w give fundamentals 3 and IM3 1.
theorem im3_terms (z w : ℂ) :
    (z+w)^2*(z+w) = (3*z+3*w)*(z*w) + z^3 + w^3 := by ring

theorem guard_error (v e actual : ℤ) (he : |actual-v| ≤ e)
    (h : |v-3300000| + e ≤ 5000) :
    3295000 ≤ actual ∧ actual ≤ 3305000 := by
  rw [abs_le] at he
  have ha : |v-3300000| ≤ 5000-e := by omega
  rw [abs_le] at ha
  omega

theorem guard_latch (reset request supply discharged : Bool) :
    (reset && !request && supply && discharged) = true →
    reset = true ∧ request = false ∧ supply = true ∧ discharged = true := by
  simp [and_assoc]

theorem guard_ready (pg1 pg2 win rails : Bool) :
    (pg1 && pg2 && win && rails) = true ↔
    pg1 = true ∧ pg2 = true ∧ win = true ∧ rails = true := by
  simp [and_assoc]

theorem trip_headroom (u d : ℤ) (hu : u ≤ 49670) (hd : d ≤ 50930) :
    3400330 + u ≤ 3450000 ∧ 3150000 ≤ 3200930 - d := by omega

-- KCL at the comparator input. Currents multiplied by Rt * Rb * Rf.
theorem shunt_threshold (rt rb rf sense drive rail : ℚ)
    (kcl : (rail - sense) * rb * rf =
      sense * rt * rf + (sense - drive) * rt * rb) :
    rail * rb * rf =
      sense * (rb * rf + rt * rf + rt * rb) - drive * rt * rb := by
  calc
    _ = (rail - sense) * rb * rf + sense * rb * rf := by ring
    _ = _ := by rw [kcl]; ring

theorem wav_image_power (l r a : ℝ) :
    (l + a*l)^2 + (r - a*r)^2 =
      (1 + a^2)*(l^2+r^2) + 2*a*(l^2-r^2) := by ring

theorem wav_tone_power (l r c s a : ℝ) (hu : c^2+s^2=1) :
    (l+a*c)^2 + (r+a*s)^2 =
      l^2+r^2+a^2+2*a*(l*c+r*s) := by
  calc
    _ = l^2+r^2+a^2*(c^2+s^2)+2*a*(l*c+r*s) := by ring
    _ = _ := by rw [hu, mul_one]

-- mA times ns equals microfarads times microvolts.
theorem isolation_budget (cap delay : ℚ) (hc : 0 < cap) :
    3400000 + 1600 * delay / cap ≤ 3450000 ↔ delay ≤ 50000 * cap / 1600 := by
  rw [add_comm, ← le_sub_iff_add_le, div_le_iff₀ hc, le_div_iff₀ (by norm_num : (0:ℚ) < 1600)]
  norm_num
  rw [mul_comm delay]

-- Half a cycle is ambiguous. Keep only uniquely supported integers.
theorem carrier_unique (d k b : ℤ) (hb : 0 ≤ b ∧ b < 500000)
    (h : -b ≤ d - k * 1000000 ∧ d - k * 1000000 ≤ b) :
    (d + 500000) / 1000000 = k ∧
    ∀ j : ℤ, -b ≤ d - j * 1000000 → d - j * 1000000 ≤ b → j = k := by
  constructor
  · omega
  intro j hj hk
  omega

theorem sample_progress (a t n : ℕ) (h : 0 < n) :
    a < a + n ∧ t < t + n ∧ (a+n : ℕ) + t = (t+n : ℕ) + a := by
  omega

theorem lock_pair (prior : Option ℕ) (epoch : ℕ) (s m v u : Bool) :
    ((s && m && v && u) && decide (prior = some epoch)) = true ↔
    s = true ∧ m = true ∧ v = true ∧ u = true ∧ prior = some epoch := by
  simp [and_assoc]

theorem replay_ready (vco rx cp t : ℝ) :
    max (max vco rx) cp ≤ t ↔ vco ≤ t ∧ rx ≤ t ∧ cp ≤ t := by
  simp [max_le_iff, and_assoc]

/- V1 supply network. SI units, positive dimensions, DC centre lines. -/
theorem copper_arc_length (chord radius θ : ℝ)
    (h : chord = 2 * radius * Real.sin (θ / 2)) (hs : Real.sin (θ / 2) ≠ 0) :
    chord * θ / (2 * Real.sin (θ / 2)) = radius * θ := by
  rw [h]
  field_simp
  ring

theorem copper_series (ρ a x y : ℝ) :
    ρ * (x + y) / a = ρ * x / a + ρ * y / a := by
  ring

theorem copper_segment (x y a b t : ℝ) :
    (x + t * (a - x) - x)^2 + (y + t * (b - y) - y)^2 =
    t^2 * ((a - x)^2 + (b - y)^2) := by
  ring

theorem copper_loss (v w i r : ℝ) (h : v - w = i * r) :
    v * i - w * i = i^2 * r := by
  rw [← sub_mul, h]
  ring

theorem pass_balance (v w i q : ℝ) :
    v * (i + q) = (v - w) * i + v * q + w * i := by
  ring

theorem supply_shares (p x y z : ℝ) (h : x + y + z ≠ 0) :
    p * x / (x + y + z) + p * y / (x + y + z) + p * z / (x + y + z) = p := by
  field_simp
  ring

theorem heat_pair (g x y : ℝ) :
    g * (x - y) + g * (y - x) = 0 := by
  ring

theorem heat_passive (g x y : ℝ) (hg : 0 ≤ g) :
    0 ≤ x * (g * (x - y)) + y * (g * (y - x)) := by
  have e : x * (g * (x - y)) + y * (g * (y - x)) = g * (x - y)^2 := by ring
  rw [e]
  exact mul_nonneg hg (sq_nonneg _)

theorem heat_step (c g dt old p : ℝ) (h : c + dt * g ≠ 0) :
    let next := (c * old + dt * p) / (c + dt * g)
    c * (next - old) + dt * g * next = dt * p := by
  dsimp
  field_simp
  ring

theorem heat_split (p x y : ℝ) :
    p * x + p * y + p * (1 - x - y) = p := by
  ring

theorem plate_balance (r a b : ℝ) (h : 1 + r * b ≠ 0) :
    let d := r * a / (1 + r * b)
    d = r * (a - b * d) := by
  intro d
  have he : d * (1 + r * b) = r * a := div_mul_cancel₀ _ h
  calc
    d = d * (1 + r * b) - r * (b * d) := by ring
    _ = r * (a - b * d) := by rw [he]; ring

theorem heat_reciprocity (g h k x y u v : ℝ) :
    x * (g * u + h * (u - v)) + y * (k * v + h * (v - u)) =
    u * (g * x + h * (x - y)) + v * (k * y + h * (y - x)) := by
  ring

theorem capacitor_work (c v w : ℝ) :
    (v + w) / 2 * (c * (w - v)) = c * w^2 / 2 - c * v^2 / 2 := by
  ring

/- The shunt trial uses normalized susceptance x. The replay uses only the
   uniform line, with a positive reference impedance and line impedance. -/
theorem vertical_shunt (x : ℝ) :
    x^2 / (4 + x^2) + 4 / (4 + x^2) = 1 := by
  have h : 0 < 4 + x^2 := add_pos_of_pos_of_nonneg (by norm_num) (sq_nonneg _)
  rw [← add_div, add_comm (x^2) 4, div_self h.ne']

theorem trace_transmission (co si z : ℝ) (hz : z ≠ 0) (h : co^2 + si^2 = 1) :
    (2 * co)^2 + ((z + 1 / z) * si)^2 = 4 + ((z - 1 / z) * si)^2 := by
  calc
    _ = 4 * (co^2 + si^2) + ((z - 1 / z) * si)^2 := by field_simp; ring
    _ = _ := by rw [h, mul_one]

/- Receiver transition invariants. GPIO levels are local requests, not measured pins. -/
theorem rx_deadline (since prev now gap limit : ℕ) (h : since ≤ prev) :
    (prev < now ∧ now - prev ≤ gap ∧ now - since < limit) ↔
    (prev < now ∧ now ≤ prev + gap ∧ now < since + limit) := by
  omega

theorem rx_next_epoch (e : ℕ) (h : e < 2^64 - 1) (old : ℕ) (ho : old ≤ e) :
    e + 1 < 2^64 ∧ old ≠ e + 1 := by
  omega

theorem rx_tune_last (s : ℕ) (h : 1 ≤ s ∧ s ≤ 8) :
    let writes := [(0x20c, 1), (0x20e, 4), (0x201, divider s / 256),
                   (0x200, divider s % 256)]
    writes.getLast? = some (0x200, divider s) ∧
    (writes.take 3).map Prod.fst = [0x20c,0x20e,0x201] := by
  have low : divider s % 256 = divider s := by
    have ht := tuning s h
    omega
  exact ⟨by simp [low], rfl⟩

theorem rx_readback (plan : List (ℕ × ℕ)) (read : ℕ → Option ℕ) :
    plan.all (fun p => decide (read p.1 = some p.2)) = true ↔
      ∀ p ∈ plan, read p.1 = some p.2 := by
  simp [List.all_eq_true]

/-- Model of the Arm and Stream poll branch after lock qualification.
    Other commands always revoke capture on entry. -/
def rxAccept (poll valid qualified adc settled stream arm : Bool)
    (event : Option ℕ) (epoch : ℕ) : Bool :=
  poll && valid && qualified && adc && settled &&
    (stream || (arm && decide (event = some epoch)))

theorem rx_grant (p v q a i s r : Bool) (event : Option ℕ) (epoch : ℕ) :
    rxAccept p v q a i s r event epoch = true ↔
      p = true ∧ v = true ∧ q = true ∧ a = true ∧ i = true ∧
      (s = true ∨ (r = true ∧ event = some epoch)) := by
  simp [rxAccept, and_assoc]

theorem rx_revoke (p v q a i s r : Bool) (event : Option ℕ) (epoch : ℕ)
    (failed : p = false ∨ v = false ∨ q = false ∨ a = false ∨ i = false) :
    rxAccept p v q a i s r event epoch = false := by
  rcases failed with h|h|h|h|h <;> simp [rxAccept, h]

theorem rx_stale (p v q a i r : Bool) (event : Option ℕ) (epoch : ℕ)
    (stale : event ≠ some epoch) :
    rxAccept p v q a i false r event epoch = false := by
  simp [rxAccept, stale]

/-- Powered oscillator and grounded U5.1 permit the external branch regardless
    of the internal OE request. This is a logic model, not oscillator startup. -/
theorem rx_hold (vcc xo rf rails feed : Bool) :
    let shared := vcc && xo
    let external := shared && !false
    let internal := shared && rf && rails && feed
    external = shared ∧ (rf = false → internal = false) ∧
      (internal = true → external = true ∧ rails = true ∧ feed = true) := by
  cases vcc <;> cases xo <;> cases rf <;> cases rails <;> cases feed <;> decide

theorem rx_status (flags : BitVec 8) (h : flags &&& 0xc0 = 0) :
    (flags &&& 1) ||| (flags &&& 2) ||| (flags &&& 4) |||
      (flags &&& 8) ||| (flags &&& 16) ||| (flags &&& 32) = flags := by
  bv_decide

/-- A lagging control command must not source power backwards at shutdown. -/
theorem pass_shutdown (drop demand headroom : ℝ) (hd : 0 < headroom) :
    let i := min 0.7 (max 0 demand) * min 1 (max 0 (drop / headroom))
    0 ≤ drop * i ∧ (drop ≤ 0 → i = 0) := by
  dsimp
  by_cases h : drop ≤ 0
  · have z : max 0 (drop / headroom) = 0 :=
      max_eq_left (div_nonpos_of_nonpos_of_nonneg h hd.le)
    simp [z]
  · exact ⟨mul_nonneg (le_of_not_ge h) (mul_nonneg
        (le_min (by norm_num) (le_max_left _ _))
        (le_min zero_le_one (le_max_left _ _))), fun q => (h q).elim⟩

theorem rx_block (credit phase : Bool) (sample current : ℕ) :
    (credit && decide (sample = current) && phase) = true ↔
      credit = true ∧ sample = current ∧ phase = true := by
  simp [and_assoc]

/-- Each row consists of register, mask and required masked value.
    A missing observation cannot qualify a receiver epoch. -/
def hseValid (rows : List (ℕ × ℕ × ℕ)) (fault : Bool) : Bool :=
  !fault && rows.all (fun (r,m,v) => decide (r &&& m = v))

theorem hse_readback (rows : List (ℕ × ℕ × ℕ)) (fault : Bool) :
    hseValid rows fault = true ↔
      fault = false ∧ ∀ t ∈ rows, t.1 &&& t.2.1 = t.2.2 := by
  simp [hseValid, List.all_eq_true]

theorem hse_startup (safe ready css timer readback : Bool) :
    (safe && ready && css && timer && readback) = true ↔
    safe = true ∧ ready = true ∧ css = true ∧ timer = true ∧ readback = true := by
  simp [and_assoc]

theorem hse_epoch (present fault grant : Bool) (rows : List (ℕ × ℕ × ℕ))
    (bad : present = false ∨ fault = true) :
    (present && hseValid rows fault && grant) = false := by
  rcases bad with h|h <;> simp [hseValid, h]

theorem frame_ticks :
    (3 : ℚ) * 25000000 / 750 = 100000 ∧ (25000000 : ℚ) / 750 ≠ 33333 := by
  norm_num

theorem tim2_wrap (n : ℕ) :
    n * 4294967296 + 4294967295 + 1 = (n + 1) * 4294967296 := by ring

theorem tim2_us (t : ℕ) : t % 25 + 25 * (t / 25) = t :=
  Nat.mod_add_div t 25

theorem tim2_reject (a b : ℕ) (pending : Bool) :
    (decide (a = b) && !pending) = true ↔ a = b ∧ pending = false := by simp

theorem land_spread (rho len w thick : ℝ) (hw : w ≠ 0) (ht : thick ≠ 0) :
    rho * len / (w * thick) * (w * thick) = rho * len := by
  field_simp

/-- Frequencies in Hz. Zone 3 preserves order. The two adjacent real-sampling
    images coincide after folding, so the analog preselector is essential. -/
theorem ifd_band (f : ℝ) (h₁ : 1850000000 ≤ f) (h₂ : f ≤ 2100000000) :
    375000000 ≤ f - 1475000000 ∧ f - 1475000000 ≤ 625000000 ∧
    1475000000 / 4 + 6250000 ≤ f - 1475000000 ∧
    f - 1475000000 < 1475000000 / 2 ∧
    850000000 ≤ 2 * 1475000000 - f ∧ 2 * 1475000000 - f ≤ 1100000000 ∧
    2325000000 ≤ 3 * 1475000000 - f ∧ 3 * 1475000000 - f ≤ 2575000000 ∧
    (f - 1475000000) - 500000000 = f - 1975000000 ∧
    -147500000 + 22500000 ≤ f - 1975000000 ∧
    f - 1975000000 ≤ 147500000 - 22500000 := by
  repeat' apply And.intro
  all_goals linarith

/-- Positive exponential, wrapped negative shift. Nearest basic-mode word
    leaves less than a tenth of one Hz at nominal reference frequency. -/
theorem ifd_nco :
    (975000000 * 2^32 + 1475000000 / 2) / (1475000000 : ℕ) = 2839046179 ∧
    (2839046179 * 1475000000 : ℕ) = 975000000 * 2^32 + 425000000 ∧
    (425000000 : ℚ) / 2^32 < 1 / 10 ∧
    (500000000 : ℚ) + 2839046179 * 1475000000 / 2^32 - 1475000000 =
      425000000 / 2^32 := by norm_num

/-- Values in Hz, SYSREF at half the multiframe rate. -/
theorem ifd_clock :
    (25000000 : ℕ) * 59 = 1475000000 ∧
    (2950000000 : ℕ) / 2 = 1475000000 ∧
    (2950000000 : ℕ) / 16 = 184375000 ∧
    (1475000000 : ℚ) / 4 / 2 / 32 = 2 * (2950000000 / 1024) ∧
    (1475000000 : ℚ) / 4 * (4 / 5) = 295000000 := by norm_num

/-- IQ words include overrange bits. The PCIe ceiling omits packet overhead. -/
theorem ifd_transport :
    (1475000000 : ℕ) / 4 = 368750000 ∧
    (368750000 : ℕ) * 2 * (15 + 1) = 1475000000 * 8 ∧
    (1475000000 : ℕ) * 10 = 4 * 3687500000 ∧
    (1475000000 : ℕ) * 60 = 88500000000 ∧
    (8000000000 : ℕ) * 4 * 128 / (130 * 8) = 3938461538 ∧
    (1475000000 : ℕ) * (65536 + 64) < 1800000000 * 65536 ∧
    (1800000000 : ℕ) < 3938461538 := by norm_num

/-- Nominal published waveform grid, no assertion of on-air timing. -/
theorem ifd_grid :
    (240000000 : ℚ) / 1024 / 2 = 234375 / 2 ∧
    (368750000 : ℚ) / 750 = 491666 + 2 / 3 ∧
    (368750000 : ℚ) * 3 / 750 = 1475000 ∧
    (368750000 : ℚ) * 192 / 295 = 240000000 := by norm_num

/-- For the chord (x,y) and half sweep (cosine c, sine s), the two tangent
    directions are rotations by minus/plus that half sweep. -/
theorem ifd_tangent (x y c s : ℝ) (unit : c^2 + s^2 = 1) :
    (x*c+y*s)^2 + (y*c-x*s)^2 = x^2 + y^2 ∧
    (x*c-y*s)^2 + (y*c+x*s)^2 = x^2 + y^2 ∧
    (-x)*c + (-y)*(-s) = -(x*c-y*s) ∧
    (-y)*c - (-x)*(-s) = -(y*c+x*s) := by
  have eq : (x^2 + y^2) * (c^2 + s^2) = x^2 + y^2 := by rw [unit, mul_one]
  refine ⟨?_, ?_, ?_, ?_⟩
  · exact Eq.trans (by ring : _ = (x^2 + y^2) * (c^2 + s^2)) eq
  · exact Eq.trans (by ring : _ = (x^2 + y^2) * (c^2 + s^2)) eq
  · ring
  · ring

/-- Straight segments are accepted only on opposite rays at the common vertex. -/
theorem ifd_straight (x y u v : ℝ) (h : 0 < x*x+y*y) :
    (x*v = y*u ∧ x*u+y*v < 0) ↔ ∃ k : ℝ, k < 0 ∧ u = k*x ∧ v = k*y := by
  constructor
  · rintro ⟨cross, dot⟩
    refine ⟨(x*u+y*v)/(x*x+y*y), div_neg_of_neg_of_pos dot h, ?_, ?_⟩
    · field_simp
      nlinarith [congrArg (fun t : ℝ => t*y) cross]
    · field_simp
      nlinarith [congrArg (fun t : ℝ => t*x) cross]
  · rintro ⟨k, neg, rfl, rfl⟩
    constructor
    · ring
    · nlinarith [mul_neg_of_neg_of_pos neg h]

theorem ifd_arc_join (dot cross : ℝ) (h : dot < 0) :
    |cross| * 10000 ≤ -dot ↔ |cross| / (-dot) ≤ 1 / 10000 := by
  rw [div_le_div_iff₀ (neg_pos.mpr h) (by norm_num), one_mul]

/-- Signed segment parameters given the nonzero common determinant. -/
theorem ifd_param_range (n d : ℝ) (hd : d ≠ 0) :
    (min 0 d ≤ n ∧ n ≤ max 0 d) ↔ (0 ≤ n/d ∧ n/d ≤ 1) := by
  rcases lt_or_gt_of_ne hd with h | h
  · rw [min_eq_right h.le, max_eq_left h.le, le_div_iff_of_neg h, div_le_iff_of_neg h]
    simp [and_comm]
  · rw [min_eq_left h.le, max_eq_right h.le, le_div_iff₀ h, div_le_iff₀ h]
    simp

theorem ifd_param_tip (n d : ℝ) (hd : d ≠ 0) :
    (n = 0 ∨ n = d) ↔ (n/d = 0 ∨ n/d = 1) := by
  rw [div_eq_iff hd, div_eq_iff hd, zero_mul, one_mul]

/-- With A as origin, R = B-A, Q = C-A and S = D-C.
    The signed parameters give the unique intersection of nonparallel lines. -/
theorem ifd_intersection (x y u v a b t w : ℝ) (h : x*v-y*u ≠ 0) :
    (t*x = a+w*u ∧ t*y = b+w*v) ↔
    (t = (a*v-b*u)/(x*v-y*u) ∧ w = (a*y-b*x)/(x*v-y*u)) := by
  constructor
  · rintro ⟨hx, hy⟩
    rw [eq_div_iff h, eq_div_iff h]
    constructor
    · linear_combination v * hx - u * hy
    · linear_combination y * hx - x * hy
  · rintro ⟨rfl, rfl⟩
    constructor <;> field_simp <;> ring

/-- On a nonvertical line different points cannot share x.
    Swap x and y to use this statement for vertical lines. -/
theorem ifd_project_unique (x y a b c d : ℝ) (hx : x ≠ 0)
    (hp : a*y-b*x = 0) (hq : c*y-d*x = 0) (he : a = c) : b = d := by
  subst c
  exact mul_right_cancel₀ hx (by linarith)

/-- Positive length on the selected axis is equivalent to a shared open interval. -/
theorem ifd_open_overlap (a b c d : ℝ) :
    max (min a b) (min c d) < min (max a b) (max c d) ↔
    ∃ p : ℝ, (min a b < p ∧ p < max a b) ∧ (min c d < p ∧ p < max c d) := by
  constructor
  · intro h
    obtain ⟨p, hl, hr⟩ := exists_between h
    exact ⟨p, ⟨(max_lt_iff.mp hl).1, (lt_min_iff.mp hr).1⟩,
      (max_lt_iff.mp hl).2, (lt_min_iff.mp hr).2⟩
  · rintro ⟨p, ⟨ha,hb⟩, hc,hd⟩
    exact lt_trans (max_lt ha hc) (lt_min hb hd)

/-- Bound for determinants of coordinate differences in nanometres. -/
theorem ifd_det_bound (x y u v : ℤ)
    (hx : |x| ≤ 4000000000) (hy : |y| ≤ 4000000000)
    (hu : |u| ≤ 4000000000) (hv : |v| ≤ 4000000000) :
    |x*v-y*u| ≤ 32000000000000000000 ∧ 32000000000000000000 < (2:ℤ)^127 := by
  constructor
  · apply le_trans (abs_sub _ _)
    rw [abs_mul, abs_mul]
    exact add_le_add (mul_le_mul hx hv (abs_nonneg _) (by norm_num))
      (mul_le_mul hy hu (abs_nonneg _) (by norm_num))
  · norm_num

-- V2 uses the same RF slots as V1 with the eight KTD1025QA catalog LOs.
def v2Lo (s : ℕ) := rf s - 2000

theorem v2_bands (s : ℕ) (h : 1 ≤ s ∧ s ≤ 8) :
    v2Lo s = 8825 + 250 * (s - 1) ∧ v2Lo s + 25 = lo s ∧
    v2Lo s * 1000000 = 25000000 * (353 + 10 * (s - 1)) ∧
    6700 ≤ v2Lo s - 2125 ∧ v2Lo s - 1875 ≤ 8700 ∧
    v2Lo s - 2000 - 125 = v2Lo s - 2125 ∧ v2Lo s - 2000 + 125 = v2Lo s - 1875 ∧
    rf s - 125 = v2Lo s + 1875 ∧ rf s + 125 = v2Lo s + 2125 ∧
    rf s - 120 = v2Lo s + 1880 ∧ rf s + 120 = v2Lo s + 2120 ∧
    v2Lo s - 1875 < 10700 ∧ rf s + 125 ≤ 12700 := by
  unfold v2Lo lo rf
  omega

theorem ifd_v2_band (f : ℝ) (h₁ : 1875000000 ≤ f) (h₂ : f ≤ 2125000000) :
    400000000 ≤ f - 1475000000 ∧ f - 1475000000 ≤ 650000000 ∧
    1475000000 / 4 + 31250000 ≤ f - 1475000000 ∧
    f - 1475000000 < 1475000000 / 2 ∧
    825000000 ≤ 2 * 1475000000 - f ∧ 2 * 1475000000 - f ≤ 1075000000 ∧
    2300000000 ≤ 3 * 1475000000 - f ∧ 3 * 1475000000 - f ≤ 2550000000 ∧
    (f - 1475000000) - 525000000 = f - 2000000000 ∧
    -147500000 + 22500000 ≤ f - 2000000000 ∧
    f - 2000000000 ≤ 147500000 - 22500000 := by
  repeat' apply And.intro
  all_goals linarith

theorem ifd_v2_nco :
    (950000000 * 2^32 + 1475000000 / 2) / (1475000000 : ℕ) = 2766250123 ∧
    (2766250123 * 1475000000 : ℕ) = 950000000 * 2^32 + 225000000 ∧
    (225000000 : ℚ) / 2^32 < 1 / 10 ∧
    (525000000 : ℚ) + 2766250123 * 1475000000 / 2^32 - 1475000000 =
      225000000 / 2^32 := by norm_num

-- Mixing with the other revision cuts into the nominal 295 MHz output band.
theorem ifd_wrong_mode :
    (650000000 : ℕ) - 500000000 > 147500000 ∧
    (525000000 : ℕ) - 375000000 > 147500000 ∧
    (2125000000 : ℕ) - 1850000000 = 275000000 := by norm_num

theorem v2_clock :
    (1000000 : ℚ) < 25000000 / 15 ∧ (25000000 : ℚ) / 15 < 2000000 ∧
    (25000000 : ℚ) / 15 * 144 = 240000000 ∧
    (25000000 : ℕ) * 144 = 240000000 * 15 ∧
    (240000000 : ℕ) = 60000000 * 4 ∧ (240000000 : ℕ) = 48000000 * 5 := by
  norm_num

-- Ideal, resolved Boolean levels only. An inactive fourth channel requires the pull-down.
theorem v2_gate (deny request healthy onReq : Bool) :
    let grant := if deny then false else request
    let enabled := grant && healthy
    (enabled && onReq) = true ↔
      deny = false ∧ request = true ∧ healthy = true ∧ onReq = true := by
  cases deny <;> cases request <;> cases healthy <;> cases onReq <;> decide

-- Direct IF samples, exact period-59 negative mixer and decimation by four.
theorem sdr_mixer (f c step : ℝ) (hs : c = 1475 + 25 * step) :
    (f - 1475) - 1475 * step / 59 = f - c := by
  linarith

theorem sdr_period (n k : ℕ) :
    ((n + 59) * k) % 59 = (n * k) % 59 ∧
    ((n * k % 59) + k) % 59 = ((n + 1) * k) % 59 := by
  constructor
  · rw [add_mul, Nat.add_mul_mod_self_left]
  · rw [Nat.mod_add_mod, add_mul, one_mul]

theorem sdr_modes :
    (1975 : ℕ) = 1475 + 25 * 20 ∧ (2000 : ℕ) = 1475 + 25 * 21 ∧
    (1475000000 : ℕ) = 8 * 184375000 ∧
    (1475000000 : ℕ) * 5 = 2 * 3687500000 ∧
    (3687500000 : ℕ) * 8 * 8 = 1475000000 * 16 * 10 ∧
    (184375000 : ℕ) * 2 = 368750000 := by norm_num

-- One symmetric pair in the folded integer FIR; center remains unpaired.
theorem sdr_fold (x y h : ℤ) : h * (x + y) = h*x + h*y := by ring

theorem sdr_dc (pairs : ℤ) : 2*pairs + (131072 - 2*pairs) = 131072 := by ring

theorem sdr_centers (m : ℕ) :
    192 + 4*m - 96 = 96 + 4*m ∧ 192 + 4*(m+16384) = 192 + 4*m + 65536 := by
  omega

-- Round the magnitude to nearest, ties away from zero, before restoring the sign.
theorem sdr_round (x : ℕ) :
    ((x + 4096) / 8192) * 8192 ≤ x + 4096 ∧
    x ≤ ((x + 4096) / 8192) * 8192 + 4096 ∧
    ((x + 32768) / 65536) * 65536 ≤ x + 32768 ∧
    x ≤ ((x + 32768) / 65536) * 65536 + 32768 := by omega

theorem sdr_pack (x b : ℕ) (hx : x < 32768) (hb : b < 2) :
    (2*x + b) / 2 = x ∧ (2*x+b) % 2 = b ∧ 2*x+b < 65536 := by omega

theorem sdr_fifo :
    (16384 : ℕ) * 4 + 64 = 65600 ∧
    (1073741824 : ℕ) / 65600 = 16368 ∧
    (1073741824 : ℕ) % 65600 = 1024 ∧
    (262144 : ℕ) = 4 * 65536 ∧
    (368750000 : ℕ) * 65600 = 24190000000000 ∧
    (24190000000000 : ℕ) < 1800000000 * 16384 ∧
    (368750000 : ℕ) * 1800 ≤ 40512085 * 16384 ∧
    (40512085 : ℕ) * 65600 = 2657592776000 := by norm_num

theorem sdr_consecutive (a b t u q r : ℕ)
    (ha : a + 16384 = b) (ht : t + 65536 = u) (hq : q + 1 = r) :
    b > a ∧ u > t ∧ r > q ∧ u - t = 4 * (b - a) ∧ t + 4 * 16383 < u := by omega

-- Raw tick of the newest word determines the entire 193-word validity window.
theorem sdr_flag (hit k : ℕ) (h : hit ≤ 192 + 4*k) :
    192 + 4*k - hit < 193 ↔ 4*k ≤ hit := by omega

theorem sdr_clip (x : ℤ) :
    -16384 ≤ min 16383 (max (-16384) x) ∧
    min 16383 (max (-16384) x) ≤ 16383 ∧
    (min 16383 (max (-16384) x) = x ↔ -16384 ≤ x ∧ x ≤ 16383) := by omega

-- Any taps with this checked l1 bound and bounded mixer output fit a 34-bit sum.
theorem sdr_accum (h x : Fin 193 → ℤ)
    (hh : ∑ i, |h i| ≤ 260816) (hx : ∀ i, |x i| ≤ 16384) :
    |∑ i, h i * x i| < 2^33 := by
  calc
    _ ≤ ∑ i, |h i * x i| := Finset.abs_sum_le_sum_abs _ _
    _ ≤ ∑ i, |h i| * 16384 := by
      apply Finset.sum_le_sum
      intro i _
      rw [abs_mul]
      exact mul_le_mul_of_nonneg_left (hx i) (abs_nonneg _)
    _ = (∑ i, |h i|) * 16384 := (Finset.sum_mul _ _ _).symm
    _ < 2^33 := by omega

-- The blocker and the wanted tone have opposite phase modulo integer turns.
theorem sdr_alias (n : ℕ) :
    (2400 / 1475 : ℝ) * n = -(2025 / 1475 : ℝ) * n + ((3*n : ℕ) : ℝ) ∧
    (2025 : ℕ) - 1975 = 50 ∧ 2025 - 2000 = 25 := by
  push_cast
  constructor
  · ring
  · norm_num

-- AD9699 zone 2. Left/right edges stay in order under the negative FTW.
theorem adi_sideband (f c : ℝ) :
    (f - 2950) - (c - 2950) = f - c ∧
    (2950 - f) + f = 2950 := by constructor <;> ring

theorem adi_bands :
    (1850 : ℕ) > 1475 ∧ 2125 < 2950 ∧
    (2950 : ℕ) - 1975 = 25 * 39 ∧ 2950 - 2000 = 25 * 38 ∧
    2950 - 2125 = 825 ∧ 2950 - 1850 = 1100 ∧
    2400 - 2000 > 125 ∧ 2400 - 1975 > 125 := by norm_num

theorem adi_tuning (m : ℕ) (h : m = 39 ∨ m = 38) :
    let q := (m * 2^48 + 59) / 118
    0 < q ∧ q < 2^47 ∧ 118*q ≤ m*2^48 + 59 ∧
    m*2^48 ≤ 118*q + 59 ∧
    ((m = 39 ∧ 2^48-q = 188445111526626) ∨ (m = 38 ∧ 2^48-q = 190830492685191)) := by
  rcases h with rfl | rfl <;> norm_num

theorem adi_link :
    (25 : ℕ) * 118 = 2950 ∧
    2950000000 = 8 * 368750000 ∧
    368750000 * 2 * 16 * 10 = 2 * 7375000000 * 8 ∧
    7375000000 = 40 * 184375000 ∧
    368750000 = 32 * 11523437 + 16 ∧
    2950000000 * 32 * 4 = 368750000 * 1024 ∧
    368750000 * 8 = 295000000 * 10 ∧
    295000000 = 250000000 + 2 * 22500000 := by norm_num

theorem adi_ticks (q t : ℕ) :
    (t + 8*(q+16384)) - (t + 8*q) = 131072 ∧
    t + 8*(q+16383) < t + 8*(q+16384) ∧
    131072 * 1475 = 65536 * 2950 := by omega

-- For x = angular frequency squared, D(x) is the numerator of
-- |L|^2 - 1 after multiplying by x^2 (1 + b^2 x).
def pllResidual (g a b x : ℝ) : ℝ :=
  g^2 * (1 + a^2*x) - x^2 * (1 + b^2*x)

theorem adi_pll_order (g a b x y : ℝ) (hx : 0 < x) (hxy : x < y) :
    x * pllResidual g a b y < y * pllResidual g a b x := by
  have hy : 0 < y := lt_trans hx hxy
  rw [← sub_pos]
  have he : y * pllResidual g a b x - x * pllResidual g a b y =
      (y - x) * (g^2 + x*y + b^2*x*y*(x+y)) := by unfold pllResidual; ring
  rw [he]
  exact mul_pos (sub_pos.mpr hxy) (by positivity)

theorem adi_pll_nominal :
    let a : ℝ := 560 * 22 / 10^9
    let b := a * 680 / 22680
    let g : ℝ := 256 / 100000 * 37500000 / (118 * (22680 / 10^12))
    0 < pllResidual g a b (443000^2) ∧ pllResidual g a b (444000^2) < 0 := by
  norm_num [pllResidual]

/-- Nine qualified levels. A committed condition may never silently disappear. -/
def bootPhase (s w : ℕ) : ℕ :=
  if 256 ≤ w then 7 else if w % 2 = 0 then 0 else
  if s = 7 ∨ w % (2^(s+1)) ≠ 2^(s+1)-1 then 7 else
  if s = 6 then (if w = 255 then 6 else 7) else
  if w % (2^(s+2)) = 2^(s+2)-1 ∧ (s ≠ 5 ∨ w ≥ 128) then s+1 else s

def bootEnable (s : ℕ) : ℕ :=
  match s with
  | 0 => 16
  | 1 | 2 => 24
  | 3 => 40
  | 4 => 72
  | 5 => 136
  | 6 => 264
  | _ => 528

theorem boot_address (s w : ℕ) (hs : s < 8) (hw : w < 512) :
    s*512+w < 4096 ∧ (s*512+w)/512 = s ∧ (s*512+w)%512 = w := by omega

theorem boot_fault (s w : ℕ) (h : 256 ≤ w) :
    bootPhase s w = 7 := by simp [bootPhase, h]

theorem boot_sticky (w : ℕ) (h : w % 2 = 1) :
    bootPhase 7 w = 7 := by simp [bootPhase, h]

theorem boot_transfer (s w : ℕ) (hs : s < 8) :
    bootPhase s w = 6 ↔ (s = 5 ∨ s = 6) ∧ w = 255 := by
  have enum : s = 0 ∨ s = 1 ∨ s = 2 ∨ s = 3 ∨ s = 4 ∨ s = 5 ∨ s = 6 ∨ s = 7 := by omega
  constructor
  · intro h
    rcases enum with rfl|rfl|rfl|rfl|rfl|rfl|rfl|rfl <;>
      norm_num [bootPhase] at h <;> split_ifs at h <;> omega
  · rintro ⟨rfl|rfl, rfl⟩ <;> decide

theorem boot_range (s w : ℕ) (hs : s < 8) :
    bootPhase s w < 8 := by
  unfold bootPhase
  split_ifs <;> omega

theorem boot_encoding (s : ℕ) (hs : s < 8) :
    let data := s + bootEnable s
    data < 1024 ∧ data % 8 = s ∧ (data / 256 % 2 = 1 ↔ s = 6) ∧
      (data / 512 = 1 ↔ s = 7) ∧ (data / 8 % 2 = 1 ↔ 0 < s ∧ s < 7) := by
  have enum : s = 0 ∨ s = 1 ∨ s = 2 ∨ s = 3 ∨ s = 4 ∨ s = 5 ∨ s = 6 ∨ s = 7 := by omega
  rcases enum with rfl|rfl|rfl|rfl|rfl|rfl|rfl|rfl <;> decide

/-- Two-node contribution to the resistor grid and its dissipated power. -/
theorem grid_kcl (g u v : ℝ) (hg : 0 ≤ g) :
    g*(u-v) + g*(v-u) = 0 ∧
    u*(g*(u-v)) + v*(g*(v-u)) = g*(u-v)^2 ∧ 0 ≤ g*(u-v)^2 := by
  exact ⟨by ring, by ring, mul_nonneg hg (sq_nonneg _)⟩

theorem grid_limit (supply floor load path : ℝ) (hi : 0 < load) :
    floor ≤ supply - load * path ↔ path ≤ (supply - floor) / load := by
  rw [le_div_iff₀ hi, mul_comm path load]
  constructor <;> intro h <;> linarith

/-- A pending request starts the watchdog even when the digital PG is low
    and the ROM is still in phase zero. A held level is not progress. -/
def sessionProgress (old : Option ℕ) (t : ℕ) (request changed header : Bool) : Option ℕ :=
  if request then
    if old.isNone || changed || header then some t else old
  else none

theorem session_pending (t u : ℕ) :
    sessionProgress none t true false false = some t ∧
    sessionProgress (some t) u true false false = some t ∧
    sessionProgress (some t) u false false false = none := by
  simp [sessionProgress]

theorem session_deadline (start prev now limit : ℕ) (h : start ≤ prev) :
    (prev < now ∧ now - start < limit) ↔ (prev < now ∧ now < start + limit) := by omega

/-- Once the first failed observation is latched, all suffix actions are safe. -/
def sessionLatch (old bad : Bool) := old || bad

theorem session_latch (suffix : List Bool) :
    suffix.foldl sessionLatch true = true ∧ 7 + bootEnable 7 = 535 := by
  induction suffix with
  | nil => decide
  | cons b bs ih => simpa [sessionLatch] using ih

def sessionFresh (prev next w : ℕ) : Prop :=
  prev = next ∨ next < 3 ∨ 5 < next ∨ w / 2^(next+1) % 2 = 0

theorem session_issue (prev next w : ℕ) (a : prev ≠ next) (b : 3 ≤ next)
    (c : next ≤ 5) (d : sessionFresh prev next w) :
    w / 2^(next+1) % 2 = 0 := by unfold sessionFresh at d; omega

/-- Qualified header acceptance is restricted to one established diagnostic epoch. -/
def sessionHeader (s w health : ℕ) (ok identity diag : Prop) : Prop :=
  ok ∧ identity ∧ diag ∧ s = 6 ∧ bootPhase s w = 6 ∧ health = 255

theorem session_grant (s w health : ℕ) (ok identity diag : Prop) (hs : s < 8) :
    sessionHeader s w health ok identity diag ↔
    ok ∧ identity ∧ diag ∧ s = 6 ∧ w = 255 ∧ health = 255 := by
  unfold sessionHeader
  rw [boot_transfer s w hs]
  tauto

theorem session_adi_block (a b t u q r : ℕ)
    (ha : a + 16384 = b) (ht : t + 131072 = u) (hq : q + 1 = r) :
    b > a ∧ u > t ∧ r > q ∧ u - t = 8 * (b - a) ∧ t + 8 * 16383 < u := by omega

theorem session_transport :
    184375000 * 8 = 368750000 * 4 ∧
    184375000 * 8 * 16384 < 368750000 * 65600 ∧
    250000000 * 16 * 16384 > 368750000 * 65600 ∧
    250000000 * 59 = 184375000 * 80 ∧
    20 * 184375000 < 4096 * 1000000 ∧ 4096 * 1000000 < 24 * 184375000 := by
  norm_num

theorem session_fifo_step (entered read pending : ℕ)
    (conserved : entered = read + pending) (available : 0 < pending) :
    entered = read + 1 + (pending - 1) ∧
    entered + 1 = read + (pending + 1) ∧
    (pending + 1 ≤ 4096 ↔ pending < 4096) := by omega

-- LUT fields are checked against the generated pin table separately.
theorem aux_gain (loss echo : ℕ) (h : loss ≤ 63) :
    63 - loss ≤ 63 ∧ (echo = 63 - loss ↔ echo + loss = 63) := by omega

theorem aux_polarity (a b : ℕ) (ha : a ≤ 1) (hb : b ≤ 1) :
    a + 2*b ≤ 3 ∧ (a + 2*b = 2 ↔ a = 0 ∧ b = 1) ∧
    (a + 2*b = 1 ↔ a = 1 ∧ b = 0) ∧
    (a + 2*b = 3 ↔ a = 1 ∧ b = 1) := by omega

theorem aux_stuck (a b c d : ℕ) (ha : a ≤ 1) (hc : c ≤ 1)
    (stuck : a = c ∨ b = d) :
    ¬ (a + 2*b = 2 ∧ c + 2*d = 1) := by omega

theorem aux_direction (d r : ℕ)
    (profile : (d = 0 ∧ r = 0) ∨ (d = 0 ∧ r = 3) ∨
      (d = 15 ∧ r = 0) ∨ (d = 2 ∧ r = 1) ∨ (d = 8 ∧ r = 4)) :
    d &&& r = 0 ∧ d < 16 ∧ r < 16 := by
  rcases profile with ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ <;> decide

theorem aux_inhibit (clock adc echo active : Prop) :
    ¬ (clock ∧ adc ∧ echo ∧ active) ↔ ¬clock ∨ ¬adc ∨ ¬echo ∨ ¬active := by
  tauto

theorem bank_ftw (f : ℕ) (pos : 0 < f) (hi : f < 2950000000) :
    let x := f * 281474976710656
    let w := (x + 1475000000) / 2950000000
    0 < w ∧ w < 281474976710656 ∧
      w * 2950000000 ≤ x + 1475000000 ∧ x < w * 2950000000 + 1475000000 := by
  dsimp
  omega

theorem bank_alias (x y : ℕ) (hx : x < 2950000000) (hy : y < 2950000000) :
    min x (2950000000 - x) = min y (2950000000 - y) ↔
    x = y ∨ x = 2950000000 - y := by omega

theorem bank_transport (n d g : ℕ)
    (cfg : (n = 1 ∧ d = 8 ∧ g = 16) ∨ (n = 2 ∧ d = 16 ∧ g = 16) ∨
           (n = 4 ∧ d = 24 ∧ g = 12)) :
    20*n*g = 40*d ∧ 2*(2*n)*8 = 16*(2*n) ∧
    128*d ≤ 4094 ∧ 2950000000*4*n < 2000000000*d ∧
    6750000000*d ≤ 2950000000*20*n ∧ 2950000000*20*n ≤ 13500000000*d := by
  rcases cfg with ⟨rfl,rfl,rfl⟩ | ⟨rfl,rfl,rfl⟩ | ⟨rfl,rfl,rfl⟩ <;> norm_num

-- R in ohms. SET in microamps. At 30 milliohms the largest ADC load
-- (518.4 mA) drops 15552 microvolts. This is a DC endpoint check only.
theorem ifd_trim_dc :
    let lo : ℚ := 9760 * (999/1000)^2 + 62 * (99/100)^2
    let hi : ℚ := 9760 * (1001/1000)^2 + 62 * (101/100)^2
    950625 < 99 * lo - 2000 - 15552 ∧
      101 * hi + 2000 < 999375 ∧
      312000 * (1 + (19100 * 101) / (10000 * 99)) < 99 * lo - 2000 := by
  norm_num

-- One new entry at the front keeps the previous log intact.
theorem patch_log_step (patch : ℕ) (entry : String) (history : List String)
    (h : history.length = patch + 1) :
    (entry :: history).length = (patch + 1) + 1 ∧
      (entry :: history).tail = history := by
  simp [h]

-- SLIF 3: 2 x 64-bit PG242 beats, lane 0 below lane 1. VC order
-- is I0,Q0,I1,Q1,... . First sample octet on the link is the MSB.
def rxByte (n i : ℕ) : ℕ :=
  let frame := i / (4*n)
  let vc := (i / 2) % (2*n)
  let oct := frame * 2*n + 2*(vc % n) + 1 - i % 2
  oct / 4 * 8 + vc / n * 4 + oct % 4

def hostByte (n j : ℕ) : ℕ :=
  let lane := j / 4 % 2
  let oct := j / 8 * 4 + j % 4
  let vc := lane * n + (oct / 2) % n
  oct / (2*n) * (4*n) + 2*vc + 1 - oct % 2

set_option maxRecDepth 4096 in
set_option maxHeartbeats 800000 in
theorem transport_bytes (n : ℕ) (h : n = 1 ∨ n = 2 ∨ n = 4) :
    ∀ i : Fin 16, rxByte n i.val < 16 ∧ hostByte n i.val < 16 ∧
      hostByte n (rxByte n i.val) = i.val ∧ rxByte n (hostByte n i.val) = i.val := by
  rcases h with rfl | rfl | rfl <;> decide

theorem transport_budget (n d : ℕ)
    (cfg : (n = 1 ∧ d = 8) ∨ (n = 2 ∧ d = 16) ∨ (n = 4 ∧ d = 24)) :
    let frames := 16384 / n
    frames * n * 4 = 65536 ∧ frames % 32 = 0 ∧
    (frames*d = 131072 ∨ frames*d = 98304) ∧
    2950000000 * 65600 < 2000000000 * (frames*d) ∧
    2950000000 * (8192 + 4) < 250000000 * (frames*d) ∧
    (n = 4 → 2950000000 * (4096 + 4) * 2 < 250000000 * (frames*d)) := by
  rcases cfg with ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ <;> decide

theorem transport_time (seq f d origin : ℕ) (hf : 0 < f) (hd : 0 < d) :
    (seq+1)*f = seq*f+f ∧
    origin + (seq+1)*f*d = origin + seq*f*d + f*d ∧
    origin + (seq*f + (f-1))*d < origin + (seq+1)*f*d := by
  rw [Nat.add_mul, one_mul, Nat.add_mul]
  have gap : (f-1)*d < f*d := Nat.mul_lt_mul_of_pos_right (show f-1 < f by omega) hd
  rw [Nat.add_mul]
  exact ⟨rfl, by omega, by omega⟩

theorem transport_extract (t k n : ℕ) (hk : k < n) (ht : t < 16384 / n) :
    t*n+k < 16384 ∧ (t*n+k) / n = t ∧ (t*n+k) % n = k := by
  have hn : 0 < n := by omega
  have h : (t+1)*n ≤ 16384 := (Nat.le_div_iff_mul_le hn).mp ht
  rw [Nat.add_mul, one_mul] at h
  have hq : (t*n + k) / n = t := by
    apply Nat.div_eq_of_lt_le
    · exact Nat.le_add_right _ _
    · rw [Nat.add_mul, one_mul]
      omega
  have hm := Nat.mod_add_div (t*n+k) n
  rw [hq, Nat.mul_comm n t] at hm
  exact ⟨by omega, hq, by omega⟩

/- IFD U5. Integer MHz equals cycles per microsecond. -/
theorem clock_mode (d gt : ℕ) (mode :
    (d = 8 ∧ gt = 16) ∨ (d = 16 ∧ gt = 16) ∨ (d = 24 ∧ gt = 12)) :
    let timer := 128*d
    let wait := (6*timer + 2949) / 2950
    25*118 = 2950 ∧ timer % 2 = 0 ∧ timer ≤ 4094 ∧
    timer = 4*(32*d) ∧ timer % gt = 0 ∧ 2950 ≤ 4*timer ∧
    (wait-1)*2950 < 6*timer ∧ 6*timer ≤ wait*2950 := by
  rcases mode with ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩ <;> decide

theorem clock_interval (prev start finish delay : ℕ) :
    (prev ≤ start ∧ delay ≤ start-prev ∧ start ≤ finish ∧ finish ≤ 100000) ↔
    (prev + delay ≤ start ∧ start ≤ finish ∧ finish ≤ 100000) := by omega

set_option maxRecDepth 4096 in
theorem clock_alarm (b : Fin 256) :
    (b.val &&& 23 = 5) ↔
    (b.val % 2 = 1 ∧ b.val / 2 % 2 = 0 ∧ b.val / 4 % 2 = 1 ∧ b.val / 16 % 2 = 0) := by
  revert b
  decide

theorem clock_trace {α : Type} (matchesRow : α → Bool) (xs ys : List α) (bad : α)
    (rejected : matchesRow bad = false) :
    (xs ++ bad :: ys).all matchesRow = false := by
  simp [rejected]

theorem clock_step_drop (i r : ℚ) (hi : 0 ≤ i ∧ i ≤ 1) (hr : 0 ≤ r ∧ r ≤ 30/1000) :
    3.135 < 3.261733 - i*r ∧ 3.338333 - i*r < 3.465 ∧
    (4.992727 - 3.3)*i ≤ 1.692727 := by
  have hlo := mul_nonneg hi.left hr.left
  have hhi := mul_le_mul hi.right hr.right hr.left (by norm_num)
  constructor
  · linarith
  constructor <;> linarith [hi.right]

theorem ifd_load_ratio (z r : ℚ) (hz : 0 < z) (hr : 0 < r) :
    let x := 18000*r/(18000+r)
    (x-z)/(x+z) = (18000*r-z*(18000+r))/(18000*r+z*(18000+r)) := by
  dsimp
  have ha : 0 < (18000:ℚ) + r := by linarith
  have hb : 0 < (18000:ℚ)*r + z*(18000+r) :=
    add_pos (mul_pos (by norm_num) hr) (mul_pos hz ha)
  have hc : 0 < (18000:ℚ)*r/(18000+r) + z :=
    add_pos (div_pos (mul_pos (by norm_num) hr) ha) hz
  apply (div_eq_div_iff hc.ne' hb.ne').mpr
  field_simp
  left
  ring

theorem ifd_load_grid (i : Fin 9) :
    let z : ℤ := 90 + 10*(i.val / 3 : ℕ)
    let r : ℤ := 99 + (i.val % 3 : ℕ)
    let a := 18000*r
    let b := z*(18000+r)
    0 < a+b ∧ a+b < 4000000 ∧
    1000*|a-b| < (if z = 100 then 8 else 56)*(a+b) := by
  revert i
  decide

theorem ifd_rear_geometry :
    300 ≤ (580-260 : ℕ) ∧ (580-260 : ℕ) ≤ 400 ∧
    800 ≤ (580+260 : ℕ) ∧ (580+260 : ℕ) ≤ 900 ∧
    250 ≤ (300 : ℕ) ∧ (300 : ℕ) ≤ 350 ∧
    (721 : ℕ)^2 < 510^2+510^2 ∧ (510 : ℕ)^2+510^2 < 722^2 := by decide

-- Foil and dimensions in micrometres. Equality at either threshold fails.
theorem ifd_stencil_ratios (a p w t : ℚ) (hp : 0 < p) (ht : 0 < t) :
    (a / (p*t) > 33/50 ∧ w/t > 3/2) ↔ (50*a > 33*(p*t) ∧ 2*w > 3*t) := by
  change ((33:ℚ)/50 < a/(p*t) ∧ (3:ℚ)/2 < w/t) ↔ _
  rw [lt_div_iff₀ (mul_pos hp ht), lt_div_iff₀ ht]
  constructor <;> rintro ⟨x,y⟩ <;> constructor <;> linarith

theorem ifd_stencil_bound (a p w t : ℕ) (ha : a ≤ 4294967295)
    (hp : p ≤ 4294967295) (hw : w ≤ 4294967295) (ht : t ≤ 1000) :
    50*a < 2^48 ∧ p*t < 2^48 ∧ 33*(p*t) < 2^48 ∧ 2*w < 2^48 ∧ 3*t < 2^48 := by
  have h := Nat.mul_le_mul hp ht
  omega

-- A parallel strip retaining a core after two conservative wall offsets
-- satisfies the strict ratio. Polygon offsets are checked separately.
theorem ifd_stencil_neck (w t : ℚ) (ht : 0 < t) (h : 2*(3*t/4 + 1) ≤ w) :
    w/t > 3/2 := by
  change (3:ℚ)/2 < w/t
  rw [lt_div_iff₀ ht]
  linarith

theorem ifd_stencil_step (l r : ℤ) :
    (∃ x : ℤ, 1500 ≤ x-l ∧ 1500 ≤ r-x) ↔ 3000 ≤ r-l := by
  constructor
  · rintro ⟨x,hx,hy⟩
    omega
  · exact fun h => ⟨l+1500, by omega, by omega⟩

-- Slot width and independent pad widths in micrometres. Positive offset
-- moves the slot to the right. Signed nanometres also represent overlap.
def ifdKeyLeft (l s d : ℤ) := (3000 - s - l + 2*d) * 500
def ifdKeyRight (r s d : ℤ) := (3000 - s - r - 2*d) * 500

theorem ifd_key_nominal (d : ℤ) :
    min (ifdKeyLeft 700 1900 d) (ifdKeyRight 700 1900 d) = 200000 - 1000 * |d| := by
  unfold ifdKeyLeft ifdKeyRight
  rcases le_total 0 d with hd|hd
  · rw [abs_of_nonneg hd, min_eq_right (by omega)]
    omega
  · rw [abs_of_nonpos hd, min_eq_left (by omega)]
    omega

theorem ifd_key_limit (l r s d : ℤ) (hl : 650 ≤ l) (hr : 650 ≤ r) (hs : 1840 ≤ s) :
    min (ifdKeyLeft l s d) (ifdKeyRight r s d) ≤ 255000 := by
  unfold ifdKeyLeft ifdKeyRight
  omega

theorem ifd_key_width_extremes :
    ifdKeyLeft 750 1960 0 = 145000 ∧ ifdKeyRight 650 1840 0 = 255000 ∧
    (7560 : ℤ) + 950 - 100 ≥ 8400 ∧ (9100 : ℤ) - 280 - (7560+950) ≥ 300 := by decide

-- AD9699 cold-start contract. Addresses and values are decimal integers
-- here. These statements do not assert that an SPI transaction took place.
theorem adc_lane_mask (lane : Fin 8) :
    ((252 : ℕ) / 2^lane.val) % 2 = if lane.val < 2 then 0 else 1 := by
  revert lane
  decide

theorem adc_multiframe (n d : ℕ)
    (h : (n = 1 ∧ d = 8) ∨ (n = 2 ∧ d = 16) ∨ (n = 4 ∧ d = 24)) :
    6750*d ≤ 2950 * 20 * n ∧ 2950 * 20 * n ≤ 13500*d ∧
    (2*n*32) % 4 = 0 ∧ 128*d = 4*(32*d) ∧
    256*d ≤ 2950*((256*d+2949)/2950) ∧
    2950*((256*d+2949)/2950) < 256*d+2950 := by
  omega

theorem adc_ddc_byte (i j : ℕ) (hi : i < 4) (hj : j < 6) :
    790 ≤ 784 + 32*i + 6 + j ∧ 784 + 32*i + 6 + j ≤ 891 ∧
    784 + 32*i + 6 + j < 784 + 32*i + 13 ∧ 8*j + 7 < 48 := by
  omega

theorem adc_ilas_checksum (n lid : ℕ) (hn : 1 ≤ n) (hn' : n ≤ 4) (hl : lid < 2) :
    (lid + 1 + 1 + (2*n-1) + 31 + (2*n-1) + 1 + 14 + 1 + 15 + 1) % 256 =
    63 + 4*n + lid ∧ 63 + 4*n + lid < 256 := by
  omega

-- Rev. B table 35. Reserved setup/hold encodings are never accepted.
theorem adc_capture_window (v : ℕ) (hv : v < 256) :
    ((v/16 ≤ 8 ∧ v%16 = 8) ∨ (v/16 = 8 ∧ (v%16 = 0 ∨ 9 ≤ v%16))) ↔
    ((v ≤ 136 ∧ v%16 = 8) ∨ v = 128 ∨ (137 ≤ v ∧ v ≤ 143)) := by
  omega

theorem adc_time_guard (prev first last delay : ℕ)
    (h : prev ≤ first ∧ delay ≤ first-prev ∧ first ≤ last ∧ 24 ≤ last-first ∧ last ≤ 100000) :
    prev + delay + 24 ≤ last ∧ first < last ∧ prev ≤ 99976 := by
  omega

-- A trace must match in order. Even an extra trailing event is a failure.
def adcMatch {α β : Type} (accept : α → β → Prop) : List α → List β → Prop
  | [], [] => True
  | a::xs, b::ys => accept a b ∧ adcMatch accept xs ys
  | _, _ => False

theorem adc_event_count {α β : Type} (accept : α → β → Prop) (xs : List α) (ys : List β)
    (h : adcMatch accept xs ys) : xs.length = ys.length := by
  induction xs generalizing ys with
  | nil => cases ys <;> simp_all [adcMatch]
  | cons x xs ih =>
    cases ys with
    | nil => simp [adcMatch] at h
    | cons y ys =>
      simp only [adcMatch] at h
      exact congrArg Nat.succ (ih ys h.2)

theorem adc_trace_gate (u5 adc ilas : Option Bool) :
    (([u5, adc, ilas].contains (some false) = false ∧
      [u5, adc, ilas].contains none = false) ↔
     (u5 = some true ∧ adc = some true ∧ ilas = some true)) := by
  rcases u5 with _ | (_|_) <;> rcases adc with _ | (_|_) <;> rcases ilas with _ | (_|_) <;> decide

-- U19 SET tail after the PGFB transition. Time in us, voltage in mV.
-- This bounds an ideal first-order model, conditional on the stated limits.
theorem clk_set_range :
    (33000 : ℚ) * (1001/1000) * (10025/10000) * (1265/1000) ≤ 42000 ∧
    (3253 : ℚ) ≤ 33000 * (999/1000) * (9975/10000) * (99/1000) - 2 ∧
    (33000 : ℚ) * (1001/1000) * (10025/10000) * (101/1000) + 2 ≤ 3347 ∧
    (2770 : ℚ) ≤ 292 * (1 + 887/100 * (99/101)^2) - 25 * 88700 * (101/100)^2 / 1000000 ∧
    (312 : ℚ) * (1 + 887/100 * (101/99)^2) + 25 * 88700 * (101/100)^2 / 1000000 ≤ 3195 := by
  norm_num

theorem clk_decay (t τ : ℝ) (ht : 100000 ≤ t) (hpos : 0 < τ) (hτ : τ ≤ 42000) :
    Real.exp (-(t / τ)) ≤ 1/8 := by
  have scale : ((14 : ℕ) : ℝ) * (1/6) ≤ t / τ := by
    rw [le_div_iff₀ hpos]
    norm_num
    linarith
  have h : (8 : ℝ) ≤ Real.exp (t / τ) := by
    calc
      (8 : ℝ) ≤ (1/6 + (1:ℝ))^14 := by norm_num
      _ ≤ Real.exp (1/6)^14 := pow_le_pow_left₀ (by norm_num) (Real.add_one_le_exp _) _
      _ = Real.exp (((14 : ℕ) : ℝ) * (1/6)) := (Real.exp_nat_mul _ 14).symm
      _ ≤ Real.exp (t / τ) := Real.exp_le_exp.mpr scale
  rw [Real.exp_neg, ← one_div]
  exact one_div_le_one_div_of_le (by norm_num) h

theorem clk_tail (t τ trip settled drop : ℝ)
    (ht : 100000 ≤ t) (hp : 0 < τ) (hτ : τ ≤ 42000)
    (hg : 2770 ≤ trip ∧ trip ≤ 3195) (hv : 3253 ≤ settled ∧ settled ≤ 3347)
    (hd : 0 ≤ drop ∧ drop ≤ 30) :
    let pin := settled - (settled - trip) * Real.exp (-(t / τ)) - drop
    3135 < pin ∧ pin < 3465 := by
  have d : 0 ≤ settled - trip := by linarith
  have a := mul_le_mul_of_nonneg_left (clk_decay t τ ht hp hτ) d
  have b := mul_nonneg d (Real.exp_pos (-(t / τ))).le
  dsimp
  constructor <;> linarith

theorem clk_rail_gate (pg stable finish : ℕ) (hp : pg ≤ stable) (hs : stable ≤ finish)
    (hr : finish ≤ 200000) :
    (100000 ≤ finish - pg ∧ 10000 ≤ finish - stable) ↔
    (pg + 100000 ≤ finish ∧ stable + 10000 ≤ finish ∧ pg ≤ 100000 ∧ pg ≤ stable) := by
  omega

theorem clk_ramp_fault (w : Fin 256) :
    ((w.val % 128 = 127 ∧ 128 ≤ w.val) ↔ w.val = 255) := by
  omega

theorem clk_spi_guard (start finish previous gap frames latest : ℕ)
    (hc : previous ≤ start ∧ gap ≤ start - previous ∧ start ≤ finish)
    (hf : frames * 24 ≤ finish - start ∧ finish ≤ latest) :
    previous + gap + frames * 24 ≤ latest := by
  omega

-- U24 input margins (mV), allowing independent IO and gate supply corners.
theorem clk_wake_input (bank gate : ℚ) (hb : 1710 ≤ bank)
    (hg : 1710 ≤ gate ∧ gate ≤ 1890) :
    31.5 ≤ bank - 450 - 0.65 * gate ∧ 148.5 ≤ 0.35 * gate - 450 := by
  constructor <;> linarith

-- R104 in ohms. Conditional on at most 20 uA aggregate additional load
-- and the U24 low-output guarantee at 100 uA. Not a leakage measurement.
theorem clk_wake_pull (r : ℚ)
    (hr : 47000 * 0.99^2 ≤ r ∧ r ≤ 47000 * 1.01^2) :
    1220 < 3135 - 20 * r / 1000 ∧ 3465000 / r + 20 < 100 ∧ (100 : ℚ) < 240 := by
  refine ⟨by linarith, ?_, by norm_num⟩
  rw [← lt_sub_iff_add_lt, div_lt_iff₀ (by linarith : 0 < r)]
  linarith

theorem clk_wake_code (request feedback : Fin 2) :
    (request.val + 2 * feedback.val = 2 ↔ request.val = 0 ∧ feedback.val = 1) ∧
    (request.val + 2 * feedback.val = 1 ↔ request.val = 1 ∧ feedback.val = 0) := by
  omega

theorem clk_wake_sequence (wake next : ℕ)
    (h : wake ≤ next ∧ 20 ≤ next - wake) :
    wake + 20 ≤ next ∧
    (∀ i : Fin 14, 0xc8 + 10 * i.val ≤ 0x14a) ∧
    (∀ i j : Fin 14, 0xc8 + 10 * i.val = 0xc8 + 10 * j.val → i = j) := by
  refine ⟨by omega, fun i => by omega, fun i j e => ?_⟩
  apply Fin.ext
  omega

theorem clk_pll1_quiet (before afterWake enabled final : Fin 256)
    (h : before.val % 2 = 0 ∧ afterWake.val % 2 = 0 ∧
         enabled.val % 64 = 0x2e ∧ final.val % 64 = 0x2e) :
    before.val % 2 + afterWake.val % 2 + enabled.val % 2 + final.val % 2 = 0 ∧
    (final.val / 2) % 2 = 1 ∧ (final.val / 8) % 4 = 1 := by
  omega

theorem cfg_pull_load (v a b c d : ℚ)
    (hv : 0 ≤ v ∧ v ≤ 1890)
    (ha : 2400 * (99/100)^2 ≤ a) (hb : 4700 * (99/100)^2 ≤ b)
    (hc : 4700 * (99/100)^2 ≤ c) (hd : 2400 * (99/100)^2 ≤ d) :
    v/a + v/b + v/c + v/d < 2.428 := by
  have small (r : ℚ) (hr : 2400 * (99/100)^2 ≤ r) : v/r < 0.8035 := by
    apply (div_lt_iff₀ (by linarith : 0 < r)).mpr
    linarith
  have large (r : ℚ) (hr : 4700 * (99/100)^2 ≤ r) : v/r < 0.4105 := by
    apply (div_lt_iff₀ (by linarith : 0 < r)).mpr
    linarith
  linarith [small a ha, large b hb, large c hc, small d hd]

-- Receiver only. µA units, simultaneous maxima used as a stress vector.
-- Unknown overhead and derating must both fit the unallocated current.
theorem clk_split_budget (aux derating : ℕ) :
    let other : ℕ := 250 + 37 + 500 + 125 + 80 + 80 + 500 + 500
    let pre : ℕ := 483900 + 33500 + 996 + 62570
    other = 2072 ∧ 225 + other = 2297 ∧ (225 : ℕ) < 1000 ∧
    1000 * other + pre = 2652966 ∧
    (1000 * other + pre + aux + derating ≤ 4000000 ↔ aux + derating ≤ 1347034) := by
  dsimp
  omega

-- R38 sets a nominal source, not the guaranteed remote voltage. Voltage in mV.
theorem clk_split_set (err drop : ℚ) (he : |err| ≤ 3 / 100)
    (hd : 0 ≤ drop ∧ drop ≤ 109) :
    let source : ℚ := 600 * (1 + 60400 / 13200)
    3345 < source ∧ source < 3346 ∧
    3135 ≤ source * (1 + err) - drop ∧ source * (1 + err) - drop ≤ 3465 := by
  obtain ⟨l,u⟩ := abs_le.mp he
  dsimp
  constructor
  · norm_num
  constructor
  · norm_num
  constructor <;> linarith

-- A good channel can never mask a missing, inverted or drifting companion.
theorem clk_split_interval (a b c d : ℕ) :
    (a ≤ b ∧ c ≤ d ∧ max b d ≤ 3465000 ∧ 3135000 ≤ min a c) ↔
      (3135000 ≤ a ∧ a ≤ b ∧ b ≤ 3465000) ∧
      (3135000 ≤ c ∧ c ≤ d ∧ d ≤ 3465000) := by
  omega

theorem clk_split_hold (pastV pastC nowV nowC : Bool) :
    ((pastV && !nowV) || (pastC && !nowC)) = false ↔
    (pastV = true → nowV = true) ∧ (pastC = true → nowC = true) := by
  cases pastV <;> cases pastC <;> cases nowV <;> cases nowC <;> decide

theorem clk_pair_gate :
    (225+250+37+500+125+80+80+500+500 : ℕ) = 2297 ∧
    1000 < (2297 : ℕ) ∧ (3:ℕ)*24 ≤ 96 ∧ (6:ℕ)*24 ≤ 192 ∧
    (∀ i : Fin 7, (3 / 2^i.val) % 2 = if i.val < 2 then 1 else 0) := by
  decide

-- A hypothetical 1 A source feeding the sum of the nine maximum currents.
-- Ideal capacitance in uF, voltage drop in mV, excess in mA, time in us.
theorem clk_charge_deficit (cap : ℚ) (h : 0 < cap ∧ cap ≤ 44) :
    0 < cap * (3300 - 3135) / (2297 - 1000) ∧
    cap * (3300 - 3135) / (2297 - 1000) < 6 := by
  constructor <;> linarith

theorem clk_combined_gate (pre link : Option Bool) :
    (match pre, link with
     | some false, _ | _, some false => some false
     | some true, some true => some true
     | _, _ => none) = some true ↔ pre = some true ∧ link = some true := by
  rcases pre with _ | (_|_) <;> rcases link with _ | (_|_) <;> decide

-- C96. Projected pad centres and via offsets in nanometres. This is not
-- the length through the board or an inductance calculation.
theorem clk_vco_placement :
    (54884 : ℕ)^2 + 200000^2 < 208000^2 ∧
    (6529884 : ℕ)^2 + 5100000^2 > 8285000^2 ∧
    (50550000 : ℕ) - 49750000 = 800000 ∧
    (50550000 : ℕ) - 49610000 = 940000 ∧
    (800000 : ℕ) > 270002 + 200000 + 300000 ∧ (54884 : ℕ) < 249999 := by
  decide

-- U25. The lower 3.5% limit at maximum R110 (0.1%, 25 ppm/K,
-- 100 K excursion) is floored to whole mA. Retain the lower software limit.
theorem entry_load_floor :
(4500000 : ℕ) * 965 * 10000 / (2490 * 1001 * 10025) = 1737 ∧
    ((4500000 : ℕ) * 1035 * 10000 + 2490 * 999 * 9975 - 1) /
      (2490 * 999 * 9975) = 1878 ∧
    (1696 : ℕ) < 1737 ∧ (1878 : ℕ) < 2100 := by decide

-- U25 startup. The mean potential defined by the stored charge sits
-- between the two rails whenever current through R111 is forward.
theorem entry_charge_mean (a b u v : ℚ) (ha : 0 < a) (hb : 0 < b) (h : v ≤ u) :
    v ≤ (a*u+b*v)/(a+b) ∧ (a*u+b*v)/(a+b) ≤ u := by
  rw [le_div_iff₀ (add_pos ha hb), div_le_iff₀ (add_pos ha hb)]
  constructor
  · linarith [mul_le_mul_of_nonneg_left h ha.le]
  · linarith [mul_le_mul_of_nonneg_left h hb.le]

-- A positive floor for the net input current gives a bound on time
-- spent in each voltage interval. This also covers a partial interval.
theorem entry_charge_time (q i t budget width cap : ℚ)
    (ht : 0 ≤ t) (hi : 0 < budget) (hfloor : budget ≤ i)
    (hcharge : i*t ≤ q) (hcap : q ≤ cap*width) :
    t ≤ cap*width/budget := by
  rw [le_div_iff₀ hi, mul_comm]
  exact (mul_le_mul_of_nonneg_right hfloor ht).trans (hcharge.trans hcap)

theorem entry_charge_demand (m k : ℕ) (hm : m < 1736) (hk : k ≤ 5) :
    m*k ≤ ((m*k+4)/5)*5 ∧ (m*k+4)/5 < 1736 := by
  have := Nat.mul_le_mul_left m hk
  omega

def chargeSpan (cap width budget : ℕ) : ℕ :=
  (cap*width + budget - 1) / budget

theorem entry_charge_round (cap width budget : ℕ) (h : 0 < budget) :
    cap*width ≤ chargeSpan cap width budget * budget ∧
    chargeSpan cap width budget * budget < cap*width + budget := by
  unfold chargeSpan
  have hr := Nat.mod_lt (cap*width+budget-1) h
  have he := Nat.div_add_mod (cap*width+budget-1) budget
  rw [Nat.mul_comm budget] at he
  omega

theorem entry_charge_six (actual bound : Fin 6 → ℚ) (ramp delay : ℚ)
    (hr : ramp ≤ delay) (h : ∀ j, actual j ≤ bound j) :
    ramp + ∑ j, actual j ≤ delay + ∑ j, bound j :=
  add_le_add hr (Finset.sum_le_sum fun j _ => h j)

theorem entry_charge_width (cap width : ℕ) (hc : cap ≤ 1000) (hw : width ≤ 7560) :
    cap*width + 1736 < 2^32 ∧ 4294967295 + 6*(cap*width+1736) < 2^64 := by
  have := Nat.mul_le_mul hc hw
  omega

theorem entry_charge_230 :
    (1737 : ℕ)*230 ≤ 400*1000 ∧
    (39000 : ℕ)*98*997*1425 / (100*1000*5500) = 9872 ∧
    ((39000 : ℕ)*102*1003*1575 + 450000000 - 1) / 450000000 = 13965 ∧
    60 + chargeSpan 230 1000 1436 + chargeSpan 230 1000 1136 +
    chargeSpan 230 1000 836 + chargeSpan 230 1000 536 +
    chargeSpan 230 1000 236 + chargeSpan 230 7560 236 = 9473 ∧
    (9473 : ℕ) < 9872 := by decide

-- Constant worst pulse, one of sixteen intervals. Monotonicity allows
-- the rounded upper result to replace the previous exact voltage.
theorem entry_rc_step (p v upper x : ℝ) (hv : v ≤ upper) (hp : upper ≤ p)
    (hx : 0 ≤ x) :
    p - (p-v)*Real.exp (-x) ≤ upper + (p-upper)*min x 1 ∧
    upper ≤ upper + (p-upper)*min x 1 ∧ upper + (p-upper)*min x 1 ≤ p := by
  have h : 1 - min x 1 ≤ Real.exp (-x) := by
    rcases le_total x 1 with h|h
    · rw [min_eq_left h]
      linarith [Real.add_one_le_exp (-x)]
    · rw [min_eq_right h]
      linarith [Real.exp_pos (-x)]
  have h₁ := mul_le_mul_of_nonneg_left h (sub_nonneg.mpr hp)
  have h₂ := mul_le_mul_of_nonneg_right (sub_le_sub_left hv p) (Real.exp_pos (-x)).le
  have h₃ := mul_le_mul_of_nonneg_left (min_le_right x (1:ℝ)) (sub_nonneg.mpr hp)
  have h₄ := le_min hx (show (0:ℝ) ≤ 1 by norm_num)
  have h₅ := mul_nonneg (sub_nonneg.mpr hp) h₄
  exact ⟨by linarith, by linarith, by linarith⟩

-- Charge redistribution at isolation. Both R111 and the original
-- no-damping control are passive in this no-load idealization.
theorem entry_rc_tail (p u b c : ℚ) (hb : 0 < b) (hc : 0 < c) :
    u + (p-u)*c/(b+c) = (b*u+c*p)/(b+c) := by
  have h := add_pos hb hc
  field_simp
  ring

theorem entry_rc_round (d k a : ℕ) (ha : 0 < a) (hk : k ≤ a) :
    d*k ≤ ((d*k+a-1)/a)*a ∧ (d*k+a-1)/a ≤ d := by
  have h := Nat.mod_lt (d*k+a-1) ha
  have g := Nat.div_add_mod (d*k+a-1) a
  rw [Nat.mul_comm a] at g
  constructor
  · omega
  · apply Nat.lt_succ_iff.mp
    rw [Nat.div_lt_iff_lt_mul ha, Nat.succ_mul]
    have := Nat.mul_le_mul_left d hk
    omega

theorem entry_rc_width (d k a : ℕ) (hd : d ≤ 60000000)
    (hk : k ≤ a) (ha : a ≤ 5184000) :
    d*k + a < 2^64 ∧ d + 4294967295 < 2^64 := by
  have := Nat.mul_le_mul hd (le_trans hk ha)
  omega

-- Sum and product of the two RC time constants used in the simulator.
theorem entry_rc_poles (r s a b t : ℚ)
    (ht : t^2 = (r*(a+b)+s*b)^2 - 4*r*s*a*b) :
    let slow := (r*(a+b)+s*b+t)/2
    let fast := (r*(a+b)+s*b-t)/2
    slow + fast = r*(a+b)+s*b ∧ slow*fast = r*s*a*b := by
  dsimp
  constructor
  · ring
  · linarith

theorem entry_slot_power (hi ma other : ℕ) :
    (hi * ma + 999) / 1000 + other ≤ 25000 ↔
    hi * ma + 1000 * other ≤ 25000000 := by omega

theorem entry_bounds (hi ma other : ℕ) (hv : hi ≤ 4294967295)
    (hi' : ma ≤ 4294967295) (hp : other ≤ 4294967295) :
    hi * ma + 999 < 18446744073709551616 ∧
    (hi * ma + 999) / 1000 + other < 18446744073709551616 := by
  have hm := Nat.mul_le_mul hv hi'
  omega

theorem entry_chain (slot ramp link : Option Bool) :
    let start := match ramp, link with
      | some false, _ | _, some false => some false
      | some true, some true => some true
      | _, _ => none
    (match slot, start with
     | some false, _ | _, some false => some false
     | some true, some true => some true
     | _, _ => none) = some true ↔
    slot = some true ∧ ramp = some true ∧ link = some true := by
  exact (clk_combined_gate _ _).trans (and_congr_right fun _ => clk_combined_gate ramp link)

-- R107/R108 in kΩ, comparator in mV, signed leakage in 100 nA.
-- Bounds cover the entire intervals, not only the enumerated endpoints.
theorem entry_divider (x y v i : ℚ)
    (hx : 470 * 999 / 1000 * 9975 / 10000 ≤ x ∧ x ≤ 470 * 1001 / 1000 * 10025 / 10000)
    (hy : 59 * 999 / 1000 * 9975 / 10000 ≤ y ∧ y ≤ 59 * 1001 / 1000 * 10025 / 10000)
    (hi : -1 ≤ i ∧ i ≤ 1) :
    let mv := v * (1 + x / y) + i * x / 10
    (1470 ≤ v ∧ v ≤ 1530 → 13051 ≤ mv ∧ mv ≤ 13851) ∧
    (1420 ≤ v ∧ v ≤ 1480 → 12606 ≤ mv ∧ mv ≤ 13400) := by
  have xp : 0 < x := by linarith
  have yp : 0 < y := by linarith
  have pos := div_pos xp yp
  have low := mul_le_mul_of_nonneg_left hy.1 pos.le
  have high := mul_le_mul_of_nonneg_left hy.2 pos.le
  have eq := div_mul_cancel₀ x yp.ne'
  have mi := mul_le_mul_of_nonneg_right hi.1 xp.le
  have ma := mul_le_mul_of_nonneg_right hi.2 xp.le
  have gain : 0 < 1 + x / y := by linarith
  dsimp
  constructor <;> intro hv <;> constructor
  · linarith only [mul_le_mul_of_nonneg_right hv.1 gain.le, mi, high, eq, hx.1]
  · linarith only [mul_le_mul_of_nonneg_right hv.2 gain.le, ma, low, eq, hx.2]
  · linarith only [mul_le_mul_of_nonneg_right hv.1 gain.le, mi, high, eq, hx.1]
  · linarith only [mul_le_mul_of_nonneg_right hv.2 gain.le, ma, low, eq, hx.2]

-- Integer implementation. Divide only after including signed leakage.
theorem entry_rounding :
    let lo := 999 * 9975
    let hi := 1001 * 10025
    let lower := fun v : ℕ =>
      (v * (470 * lo + 59 * hi) * 100000000 - 470 * lo * (59 * hi)) / (59 * hi * 100000000)
    let upper := fun v : ℕ =>
      (v * (470 * hi + 59 * lo) * 100000000 + 470 * hi * (59 * lo) +
       59 * lo * 100000000 - 1) / (59 * lo * 100000000)
    lower 1470 = 13051 ∧ upper 1530 = 13851 ∧
    lower 1420 = 12606 ∧ upper 1480 = 13400 ∧
    (13051 : ℕ) - 12960 = 91 ∧ (14000 : ℕ) - 13851 = 149 := by decide

-- 1 mV/µs times 1 ns = 1 µV. Strict guard retains positive headroom.
theorem entry_surge (initial rise slew delay extra : ℕ)
    (h₀ : initial ≤ 13851000) (hr : rise ≤ slew * delay)
    (hb : slew * delay + extra < 149000) :
    initial + rise + extra ≤ 13851000 + slew * delay + extra ∧
    13851000 + slew * delay + extra < 14000000 := by omega

theorem entry_surge_width (slew delay extra : ℕ) (hs : slew ≤ 4294967295)
    (hd : delay ≤ 4294967295) (he : extra ≤ 4294967295) :
    13851000 + slew * delay + extra < 18446744073709551616 := by
  have hm := Nat.mul_le_mul hs hd
  omega

end LNB
