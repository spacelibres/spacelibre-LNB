"""Optional ngspice sensitivity test. Ideal controlled sources, not vendor models."""
from pathlib import Path
import csv
import json
import math
from itertools import product
import re
import shutil
import subprocess
import sys
import tempfile

if not __debug__:
    raise RuntimeError("Run with assertions enabled")
root = Path(__file__).resolve().parents[1] / "hardware/ifd/adi"
sch = json.loads((root/"review/native.json").read_bytes())["components"]
parts = {c["props"]["Designator"]: c for c in sch.values()}
with (root/"power.csv").open(encoding="utf8") as f:
    loads = list(csv.DictReader(f))
spice = shutil.which("ngspice_con") or shutil.which("ngspice")
if not spice:
    raise SystemExit("ngspice is required for this separate simulation")
if len(sys.argv) > 2:
    raise SystemExit("usage: check_ifd_power.py [fresh-Gerber.zip]")
if len(sys.argv) == 2:
    # Same physical copper and probe checks as the standalone DC audit.
    from check_ifd_dc import forward_mohm, feed_mv
else:
    forward_mohm = {}


def pin(r, k):
    return parts[r]["pinInfoMap"][str(k)]["net"]


def resistor(idx):
    return float(parts["R"+str(idx)]["props"]["Value"].removesuffix("R"))


def simulate(deck):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/"test.cir"
        path.write_text(deck+"\n.end\n",encoding="ascii")
        log = subprocess.check_output([spice,"-b",path.name], cwd=folder, stderr=subprocess.STDOUT,
                                      text=True,errors="replace",timeout=60)
        if any(x in log.lower() for x in ("failed", "error", "aborted", "timestep too small")):
            raise RuntimeError(log[-1200:])
        return {name:float(v) for name,v in re.findall(r"(?m)^(m\w+)\s*=\s*([-+\deE.]+)",log)}


# External configuration pulls only. Start at zero volts and release with
# no other load. 70% of the rail is a comparison level, not a pin spec.
assert [resistor(i) for i in range(44,48)]==[2400,4700,4700,2400]
assert [pin(f"R{i}",1) for i in range(44,48)]==["QSPI_CS_N","QSPI_D2","QSPI_D3","CFG_PROG_N"]
assert all(pin(f"R{i}",2)=="V1V8_IO" for i in range(44,48))
sink_ma = sum(1890/(resistor(i)*.99**2) for i in range(44,48))
assert sink_ma<2.428
for ohm in sorted({resistor(i) for i in range(44,48)}):
    delays = []
    for supply,scale,pf in product((1.71,1.89),(.99**2,1.01**2),(5,15,30)):
        r = ohm*scale
        obs = simulate(f"""External pull release
Vio io 0 {supply}
Rpull io pad {r}
Cpad pad 0 {pf}p IC=0
.tran 0.1n 500n UIC
.meas tran mrise WHEN v(pad)={.7*supply} RISE=1""")
        assert abs(obs["mrise"]+math.log(.3)*r*pf*1e-12)<1e-10
        delays.append(obs["mrise"]*1e9)
    print("SIM config",ohm,"ohm cases",len(delays),"release70_ns",min(delays),max(delays),
          "four_pull_max_mA",round(sink_ma,6))

# GPIO3 sensitivity only. A 1 kohm switch reproduces 0.10 V at 100 uA,
# not the transient I/V curve of the Nexperia part. Apply the additional
# leakage against the intended state, with the supply already established.
assert parts["U24"]["props"]["Manufacturer Part"]=="74LVC1G06GW,125"
assert [pin("U24",i) for i in range(2,6)]==["F_CLK_WAKE","GND","CLK_SLEEP","V1V8_IO"]
assert [pin("R104",i) for i in (1,2)]==["CLK_SLEEP","V3V3_CLK"]
assert resistor(104)==47000 and resistor(90)==10000
events = []
for supply,scale,pf,leak in product((3.135,3.465),(.99**2,1.01**2),(5,20,100),(0,20)):
    r = resistor(104)*scale
    obs = simulate(f"""GPIO3 sleep / wake / sleep
Vclk rail 0 {supply}
Vwake wake 0 PULSE(0 1.8 2u 2n 2n 24u 60u)
R104 rail pad {r}
Cpad pad 0 {pf}p
S24 pad 0 wake 0 od
.model od SW(Ron=1000 Roff=1e12 Vt=0.9 Vh=0)
Iextra pad 0 PULSE({leak}u {-leak}u 2u 2n 2n 24u 60u)
.tran 2n 48u
.meas tran minitial FIND v(pad) AT=1u
.meas tran mrun FIND v(pad) AT=22u
.meas tran mreturn FIND v(pad) AT=46u
.meas tran mwake WHEN v(pad)=0.24 FALL=1
.meas tran msleep WHEN v(pad)=1.22 RISE=1""")
    assert obs["minitial"]>=1.22 and obs["mreturn"]>=1.22 and obs["mrun"]<=.1
    down,up = obs["mwake"]*1e6-2,obs["msleep"]*1e6-26
    assert 0 < down < 20 and 0 < up < 20
    events.append((down,up,obs["mrun"],obs["mreturn"]))
print("SIM GPIO3 cases",len(events),"max_wake_us max_sleep_us max_low_V min_return_V",
      *(round(f(v),6) for f,v in zip((max,max,max,min),zip(*events),strict=True)))


# Normalized differential step, hypothetical matched source and lossless
# 500 ps line. First return at the sending end occurs 1 ns after launch.
# Do not use this fixture as a model of the LVDS driver or measured S11.
for ref in ("R102","R103"):
    assert parts[ref]["props"]["Manufacturer Part"]=="ERJ-1GNF1000C"
    assert parts[ref]["props"]["Value"]=="100R"
for z0 in (90,100,110):
    for rt in (None,99,100,101):
        termination = "" if rt is None else f"Rend load 0 {rt}"
        step = simulate(f"""Resistive ADC fixture
Vstep src 0 PULSE(0 1 1n 100p 100p 10n 20n)
Rsource src launch {z0}
Tpair launch 0 load 0 Z0={z0} TD=500p
Rtyp load 0 18000
{termination}
.tran 2p 3n
.meas tran minc FIND v(launch) AT=1.5n
.meas tran mret FIND v(launch) AT=2.5n""")
        assert abs(step["minc"]-.5)<1e-6
        gamma = step["mret"]/step["minc"]-1
        y = 1/18000+(1/rt if rt else 0)
        assert abs(gamma-(1-z0*y)/(1+z0*y)) < 2e-6
        print("SIM resistive only",z0,rt,"gamma",round(gamma,7))

# U5 open-drain readback into SN74AXC4T774. No package or IBIS model.
# R_on = 60 ohm (typical), B inputs have a typical 71k pulldown.
for ref, net in [(63, "PLL2_LOCK"), (88, "CLK_SDIO")]:
    assert [pin("R"+str(ref),i) for i in (1,2)] == [net, "V3V3_CLK"]
    edges = []
    for supply in (3.135, 3.465):
        for scale in (.99,1.01):
            pu = resistor(ref)*scale
            assert supply/pu < .005
            for pf in (10,50,100):
                result = simulate(f"""U5 OD {net}
Vcc rail 0 {supply}
Rpu rail line {pu}
Rin line 0 71k
Cl line 0 {pf}p
Vctrl ctrl 0 PULSE(1 0 1u 1n 1n 2u 4u)
Sout line 0 ctrl 0 drain
.model drain SW(Ron=60 Roff=1e10 Vt=0.5 Vh=0)
.tran .1n 2.1u
.meas tran mlow FIND v(line) AT=.8u
.meas tran mhigh FIND v(line) AT=2u
.meas tran medge WHEN v(line)=2 RISE=1""")
                assert result["mlow"] < .8 and result["mhigh"] > 2
                edges.append((result["medge"]-1e-6)*1e9)
    print("SIM OD",net,"corners",len(edges),"max_to_VIH_ns",round(max(edges),2))

# Prior unprotected capacitive branch only. 50 milliohm lumped fixture is a sensitivity input.
cin = [r for r in parts if r.startswith("C") and r!="C219" and pin(r,1)=="VIN12_F"]
assert len(cin)==8 and all(parts[r]["props"]["Value"]=="22uF" and pin(r,2)=="GND" for r in cin)
for us in (100,1000,5000):
    z = simulate(f"""12V source ramp {us}us
V1 slot 0 PWL(0 0 {us}u 12)
Rfixture slot fused 0.05
Cbulk fused 0 {22*len(cin)}u
.tran 0.2u 6m
.meas tran minput MIN i(V1)""")
    print("SIM input-only ramp_us",us,"peak_A",-z["minput"])

# Separate branch with U25. One smooth reference ramp (typical only),
# one low limit and one large on-resistance. Timed enable is a stimulus.
# A current source charges C220 until VIN - VOUT falls to 400 mV.
# In these constant load tests a missed deadline latches the switch off.
assert resistor(110)==2490 and resistor(109)==150000
assert resistor(111)==.33 and [pin("R111",n) for n in (1,2)]==["SW_OUT","VIN12_F"]
for ref,net,value in (("C218","FUSE_OUT","470nF"), ("C219","SW_OUT","4.7uF"),
                      ("C220","SW_TSTART","39nF")):
    assert pin(ref,1)==net and pin(ref,2)=="GND" and parts[ref]["props"]["Value"]==value
assert all(pin("U25",i)=="FUSE_OUT" for i in (1,2,3))
assert all(pin("U25",i)=="SW_OUT" for i in (13,14,15))
limit = 4500*.965/(resistor(110)*1.001*1.0025)
assert parts["C220"]["props"]["Manufacturer Part"]=="GCM21B5C2A393GE02L"
assert parts["C220"]["props"]["Tolerance"]=="2%"
high_limit = 4500*1.035/(resistor(110)*.999*.9975)
# Compare timing only. CLMODE, operation blanking and load limits do not change.
def charge(volts,cap,amps,rd,nf,tol,longest=False,short=None,staged=False):
    ct = nf*((1+tol)*1.003 if longest else (1-tol)*.997)
    vt,ua,ilim = (1.575,4.5,high_limit) if longest else (1.425,5.5,limit)
    blank_us = ct*vt/ua*1000
    shunt = f"Rshort {short} 0 .001" if short else ""
    # A test stimulus, not a claim that RUN1/2 are independently switchable.
    # Ramp from 1.5 A to the operating ceiling only after 12 ms.
    load = "PWL(0 1.50 28.1m 1.50 28.2m 1.696)" if staged else str(amps)
    stop = 16100+blank_us
    sw = simulate(f"""U25 charge / load stress
Vslot slot 0 PWL(0 0 100u {volts})
Rsource slot vin 0.05
C218 vin 0 .47u
Vgate gate 0 PWL(0 0 16100u 0 16160u 1)
C220 timer 0 {ct}n
Vbias bias 0 1
Rpull bias latch_n 10k
Sfault latch_n 0 timer 0 latched OFF
.model latched SW(Ron=.1 Roff=1e12 Vt={(vt-.1)/2} Vh={(vt+.1)/2})
Bcharge 0 timer I=(v(latch_n)>.5 && time>16100u && v(vin)-v(out)>.4) ? {ua}u : -v(timer)/260
Btrip trip 0 V=(v(latch_n)<.5) ? 1 : 0
Bswitch vin feed I=(v(trip)>.5) ? 0 : min(v(gate)*{ilim},max(0,(v(vin)-v(out))/.230))
Vprobe feed out 0
C219 out 0 4.7u
R111 out bus {rd}
Cout bus 0 {cap-4.7}u
Vload load 0 {load}
{shunt}
Bload bus 0 I=v(load)*min(1,max(0,v(bus)/5))
Rleak out 0 1Meg
.tran .25u 34m
.meas tran mpeak MAX i(Vprobe)
.meas tran mslot MIN i(Vslot)
.meas tran mgap FIND par('v(vin)-v(out)') AT={stop-.1}u
.meas tran mreset FIND v(timer) AT=34m
.meas tran mpeakcap MAX v(timer)
.meas tran mtrip MAX v(trip)
.meas tran mfinish FIND v(trip) AT=34m
.meas tran mend FIND v(bus) AT=34m
.meas tran mdiss INTEG par('v(vin,out)*i(Vprobe)') FROM=16.1m TO=34m
.meas tran mrd INTEG par('v(out,bus)*v(out,bus)/{rd}') FROM=16.1m TO=34m
.meas tran mcut FIND i(Vprobe) AT=34m""")
    assert abs(sw["mpeak"]-ilim)<1e-4 and ilim-1e-4 < -sw["mslot"] < ilim+.001
    cut = sw["mtrip"]>.5
    assert cut==(sw["mfinish"]>.5)==(sw["mgap"]>.4)
    assert abs(sw["mreset"])<1e-4
    if staged:
        assert not cut and sw["mpeakcap"]<vt
    if cut:
        assert abs(sw["mpeakcap"]-vt)<.001
        assert (short or amps>1.35) and sw["mend"]<1 and abs(sw["mcut"])<1e-6
    else:
        assert amps<2 and sw["mgap"]<.4 and abs(sw["mend"]-(volts-amps*(.28+rd)))<.002
    assert sw["mgap"]>0 and sw["mdiss"]>0
    print("SIM", "entry" if nf==39 and not (short or staged) else "comparison", "V uF A",volts,cap,amps,"peak_A",sw["mpeak"],"slot_A",-sw["mslot"],
          "gap_at_deadline_V",sw["mgap"],"timer_cut",cut,"end_V",sw["mend"],"rd",rd,
          "U25_mJ",round(1000*sw["mdiss"],4),"R111_mJ",round(1000*sw["mrd"],4),
          "C220_nF",nf,"deadline_us",round(blank_us,3),"short",short,"staged",staged,
          "timer_peak_V",sw["mpeakcap"])
    return cut,sw


for volts,cap,amps,rd in product((11.04,12,12.96),(22*len(cin)+4.7,220),(0,1,1.25,1.35,1.5,2),(.324,.336)):
    cut,_ = charge(volts,cap,amps,rd,39,.02)
    assert cut == (amps==2)
    if amps==1.5:
        prior,_ = charge(volts,cap,amps,rd,22,.05)
        assert prior == (volts!=11.04 or cap==220)

# Stress above the original bulk capacitance, including a delayed load.
for volts,rd in product((11.04,12,12.96),(.324,.336)):
    assert not charge(volts,230,1.5,rd,39,.02)[0]
    assert charge(volts,230,1.696,rd,39,.02)[0]
    assert not charge(volts,230,1.696,rd,39,.02,staged=True)[0]
# Hard short before and after R111 at the opposite timer and ILIM corner.
# No thermal shutdown, fast-trip dynamics or pulse rating assumed here.
for rd,node in product((.324,.336),("out","bus")):
    before = None
    for nf,tol in ((22,.05),(39,.02)):
        cut,sw = charge(12.96,230,0,rd,nf,tol,longest=True,short=node)
        assert cut and sw["mend"]<.001
        if before is not None:
            assert sw["mdiss"] > before
        before = sw["mdiss"]

# Historical no-damping control. # Actual R107/R108 drive a hysteretic detector. No scheduled turn-off.
# The voltage source is applied *after* F1, not a model of the slot.
# A matched line delays only the detector logic. No recovery timing model.
assert [resistor(i) for i in (107,108)]==[470000,59000]
assert pin("R107",1)=="FUSE_OUT" and pin("R108",2)=="GND"
assert pin("R107",2)==pin("R108",1)==pin("U25",5)=="SW_OV"
for rt,corner in product((475000,resistor(107)),(-1,1)):
    # Old 475k and present 470k. Combine adverse leakage with both
    # resistor and comparator endpoints. Ratio errors are independent.
    upper = rt*(1+corner*.001)*(1+corner*.0025)
    lower = resistor(108)*(1-corner*.001)*(1-corner*.0025)
    trip = (1.50+.03*corner)*(1+upper/lower)+corner*100e-9*upper
    tau = upper*lower/(upper+lower)
    # Sweep a transport delay, not the datasheet test into a 1k load.
    # Ignore the current limit for this independent voltage stress.
    for slope,pf,delay,uf in product((.01,.1,1),(2,20),(1.3,5,15),(90,180.7)):
        end = 5+(15-12.96)/slope
        res = simulate(f"""R107 R108 OVLO sensitivity
Vfused vin 0 PWL(0 12.96 5u 12.96 {end}u 15 {end+20}u 15
+ {end+23}u 12.96 {end+48}u 12.96 {end+51}u 12)
R107 vin sense {upper}
R108 sense 0 {lower}
Ileak sense 0 {corner*100}n
Cpar sense 0 {pf}p
Vlogic ref 0 1
Rpull ref ok 1k
Sdet ok 0 sense 0 ov
.model ov SW(Ron=.01 Roff=1e12 Vt={1.475+corner*.03} Vh=.025)
Ebuf driver 0 ok 0 1
Tdelay driver 0 gate 0 Z0=50 TD={delay}u
Rend gate 0 50
Bpass vin out I=(v(gate)>.5) ? max(0,(v(vin)-v(out))/.13) : 0
Cbulk out 0 {uf}u
Rdc out 0 1Meg
.tran {min(10,.8/slope)}n {end+70}u
.meas tran mnormal MIN v(ok) TO=5u
.meas tran mdet WHEN v(ok)=.5 FALL=1
.meas tran mopen WHEN v(gate)=.5 FALL=1
.meas tran mout MAX v(out) TO={end+19}u
.meas tran mback FIND v(ok) AT={end+46}u
.meas tran mfinal FIND v(ok) AT={end+68}u""")
        assert res["mnormal"]>.99 and res["mfinal"]>.99
        assert (res["mback"]>.99)==(corner==1)
        # RC response to a ramp on the divider. All trips must occur
        # on the rising ramp for these stimuli.
        dt = res["mdet"]*1e6-5
        rc = tau*pf*1e-6
        assert 0 < dt < end-5
        assert abs(12.96+slope*(dt-rc*(1-math.exp(-dt/rc)))-trip)<.002
        assert abs((res["mopen"]-res["mdet"])*1e6-delay)<.015
        # Independent RC solution up to opening, including a possible
        # flat top. Neglect only 1 MΩ bleed (< 2 µV while tracking).
        elapsed = res["mopen"]*1e6-5
        linear = min(elapsed,end-5)
        out_rc = .13*uf
        lag = slope*out_rc*(-math.expm1(-linear/out_rc))
        expected = 12.96+slope*linear-lag*math.exp(-(elapsed-linear)/out_rc)
        assert abs(expected-res["mout"])<.002
        print("SIM OV ohm corner V/us pF delay_us uF",rt,corner,slope,pf,delay,uf,
              "trip_us",round(dt,5),"peak_V",res["mout"],"recovered_at_12V96",res["mback"]>.99)

# Reuse the same comparator and delayed trip as the historical control.
# C219 remains at U25. The eight module input capacitors follow R111.
# Compute the two-pole response independently at isolation and include
# charge redistribution afterwards. No reverse current or RLC parasitics.
def series_peak(slope, trip_us, switch_ohm, rd, local, downstream):
    b = switch_ohm*(local+downstream)+rd*downstream
    d = math.sqrt(b*b-4*switch_ohm*rd*local*downstream)
    slow,fast = (b+d)/2,(b-d)/2
    def ramp(t):
        # Unit ramp and its first derivative at the bus.
        t = max(0,t)
        a = -math.expm1(-t/slow)
        c = -math.expm1(-t/fast)
        return t-(slow**2*a-fast**2*c)/d, (slow*a-fast*c)/d
    t0,v0 = ramp(trip_us)
    t1,v1 = ramp(trip_us-(15-12.96)/slope)
    bus = 12.96+slope*(t0-t1)
    delta = rd*downstream*slope*(v0-v1)
    return bus,bus+local/(local+downstream)*delta

def check_series(corner,slope,pf,delay,cap,local,ron,rd):
    up = resistor(107)*(1+corner*.001)*(1+corner*.0025)
    low = resistor(108)*(1-corner*.001)*(1-corner*.0025)
    bulk = cap-local
    end = 5+(15-12.96)/slope
    # Sustain the fault until charge sharing settles. Do not let a
    # falling-edge re-enable hide the peak following disconnection.
    m = simulate(f"""U25 split output and R111
Vfused vin 0 PWL(0 12.96 5u 12.96 {end}u 15)
R107 vin sense {up}
R108 sense 0 {low}
Ileak sense 0 {corner*100}n
Cpar sense 0 {pf}p
Vlogic ref 0 1
Rpull ref ok 1k
Sdet ok 0 sense 0 ov
.model ov SW(Ron=.01 Roff=1e12 Vt={1.475+corner*.03} Vh=.025)
Ebuf driver 0 ok 0 1
Tdelay driver 0 gate 0 Z0=50 TD={delay}u
Rend gate 0 50
Bpass vin sw I=(v(gate)>.5) ? max(0,(v(vin)-v(sw))/{ron}) : 0
C219 sw 0 {local}u
R111 sw bus {rd}
Cbus bus 0 {bulk}u
Rdc bus 0 1Meg
.tran {min(10,.8/slope)}n {end+60}u
.meas tran mdet WHEN v(ok)=.5 FALL=1
.meas tran mopen WHEN v(gate)=.5 FALL=1
.meas tran mcut FIND v(bus) WHEN v(gate)=.5 FALL=1
.meas tran mpeak MAX v(bus)
.meas tran mlocal MAX v(sw)
.meas tran mrpeak MAX par('(v(sw)-v(bus))*(v(sw)-v(bus))/{rd}')
.meas tran menergy INTEG par('(v(sw)-v(bus))*(v(sw)-v(bus))/{rd}')""")
    assert abs((m["mopen"]-m["mdet"])*1e6-delay)<.015
    bus,peak = series_peak(slope,m["mopen"]*1e6-5,ron,rd,local,bulk)
    assert abs(bus-m["mcut"])<.002 and abs(peak-m["mpeak"])<.002,(m,bus,peak)
    assert m["mcut"]<=m["mpeak"]+.0001 and m["mpeak"]<=m["mlocal"]+.0001
    assert 0 < m["menergy"] and 0 < m["mrpeak"]
    print("SIM series",corner,slope,pf,delay,cap,local,ron,rd,"peak_V",m["mpeak"],
          "open_V",m["mcut"],"local_V",m["mlocal"],"R_W",m["mrpeak"],"R_uJ",round(m["menergy"]*1e6,4))
    return m["mpeak"]

for corner,slope,pf,delay,cap in product((-1,1),(.01,.1,1),(2,20),(1.3,5,15),(90,180.7)):
    assert check_series(corner,slope,pf,delay,cap,4.7,.13,resistor(111)) < 14
# 1 milliohm is a stress assumption, NOT a guaranteed RON minimum.
negative = []
for slope,cap,ron in product((.01,.1,1),(55,65,75,90,180.7),(.001,.06,.13,.23)):
    peak = check_series(1,slope,20,15,cap,6,ron,.324)
    if cap>=90:
        assert peak < 14
    elif peak>=14:
        negative.append((slope,cap,ron))
assert (1,75,.001) in negative

# LTM4644 nominal TRACK/SS. Comparators use 90% rising and a hypothetical
# 12 ms host permission. Deliberately avoid attributing a PCIe timing to it.
lines = ["IFD tracking model", "Vhost host 0 PWL(0 0 12m 0 12.001m 1.8 24m 1.8 24.001m 0)"]
vout = []
for j,r in enumerate([30,31,32,36,37,38,39]):
    ss = pin(f"U{7 if j<3 else 8}",["A6","G6","K6","A6","D6","G6","K6"][j])
    assert ss == ["U7_SS1","U7_SS3","U7_SS4","U8_SS1","U8_SS2","U8_SS3","U8_SS4"][j]
    cap = next(c for c in parts if c.startswith("C") and pin(c,1)==ss)
    assert parts[cap]["props"]["Value"]=="10nF"
    rate = 2 if j==0 else 1
    vout.append(.6*(1+60400/(rate*resistor(r))))
    condition = ["time>1u","v(g0)>0.5","v(g1)>0.5","v(g1)>0.5"]+["v(host)>1 && v(g2)>0.5 && v(g3)>0.5"]*3
    lines += [f"Bss{j} 0 ss{j} I=({condition[j]}) ? (v(ss{j})<0.6 ? {2.5*rate}u : 0) : -v(ss{j})/1k",
              f"C{j} ss{j} 0 10n",f"R{j} ss{j} 0 1G",
              f"Breg{j} out{j} 0 V=min(1,v(ss{j})/0.6)*{vout[j]}",
              f"Bok{j} g{j} 0 V=(v(out{j})>{.9*vout[j]}) ? 1 : 0",
              f".meas tran mt{j} WHEN v(g{j})=0.5 RISE=1"]
lines += [".tran 1u 25m", ".meas tran moff FIND v(out4) AT=24.9m"]
pg = simulate("\n".join(lines))
times = [round(pg[f"mt{j}"]*1000,4) for j in range(7)]
assert times[0] < times[1] < min(times[2:4]) <= max(times[2:4]) < 12 < min(times[4:])
assert pg["moff"]<.01
print("SIM CH1+2,3,4 / CH1,2,3,4","nominal_V",[round(v,6) for v in vout],"90pct_ms",times)

# Isolate permission versus power-good propagation in the same ideal deck.
# Fault injection clamps a PG output, not the regulated supply. There is no
# automatic U6 response here. Do not infer rail shutdown from ANA_PG alone.
def gate_test(fault=None, host=True, start_ms=17):
    scenario = []
    for line in lines:
        if line.startswith(".meas"):
            continue
        if not host and line.startswith("Vhost "):
            line = "Vhost host 0 0"
        if fault is not None and line.startswith(f"Bok{fault} "):
            line = line.replace("V=(", f"V=(time<{start_ms}m && ")
        scenario.append(line)
    for j in range(7):
        scenario.append(f".meas tran mbefore{j} FIND v(g{j}) AT=16m")
        scenario.append(f".meas tran mafter{j} FIND v(g{j}) AT=20m")
    for j in (4,5,6):
        scenario.append(f".meas tran mpeak{j} MAX v(out{j}) FROM=1u TO=24m")
    values = simulate("\n".join(scenario))
    before, after = (tuple(values[f"m{when}{j}"]>.5 for j in range(7))
                     for when in ("before","after"))
    return before,after,max(values[f"mpeak{j}"] for j in (4,5,6))


digital_only = (True,)*4 + (False,)*3
before,after,peak = gate_test(host=False)
assert before==after==digital_only and peak<.01
for fault,down in enumerate(({0,1,2,3,4,5,6},{1,2,3,4,5,6},{2,4,5,6},{3,4,5,6},{4},{5},{6})):
    before,after,peak = gate_test(fault)
    expected = tuple(j not in down for j in range(7))
    assert all(before) and after==expected and peak>4.9,(fault,before,after)
    if fault<4:
        before,after,peak = gate_test(fault,start_ms=0)
        assert before==after==expected and peak<.01,(fault,before,after)
print("SIM PG clamp: 1 permission denial, 4 cold faults, 7 running faults OK")

pre_reg = {pin("U8", ball): vout[idx] for idx,ball in enumerate(("D1","G1","K1"),4)}
assert set(pre_reg)=={"PRE2V4","V3V3_CLK","V5_IF"}
assert abs(pre_reg["V5_IF"]-4.992727)<1e-6
assert resistor(38)==13200 and parts["R38"]["props"]["Manufacturer Part"]=="RT0603BRD0713K2L"
assert abs(pre_reg["V3V3_CLK"]-3.345455)<1e-6


# Test the joint U8 CH3 load. Thevenin source errors and added impedances
# below are deliberately chosen sensitivity inputs, not LTM4644 limits.
clock_ma = next(float(x["table_max_mA"]) for x in loads if x["load"].startswith("U5 VCC2"))
pre_ma = sum(float(x["table_max_mA"]) for x in loads
             if x["proposed_source"].split()[0] in ("U13","U14"))
assert (clock_ma,round(pre_ma,3))==(2072,580.966)
print("CALC U8 CH3 subtotal_mA",round(clock_ma+pre_ma,3),
      "nameplate_remaining_mA_before_aux_and_derating",round(4000-clock_ma-pre_ma,3),
      "added_LDO_W",round((vout[5]-3.016)*pre_ma/1000,6))
if forward_mohm:
    # Equivalent drop for the specified simultaneous currents only.
    delta = max(v for step in (.075,.060) for p,v in feed_mv["V3V3_CLK",step].items()
                if p.startswith("U5_"))
    rated = (clock_ma+pre_ma)/1000
    for extra in (0,10,20):
        extremes = []
        for cap,rise in product((10,30,60),(True,False)):
            mr = delta/rated + extra
            start,end = (.1*rated,rated) if rise else (rated,.1*rated)
            v = vout[5]*(.97 if rise else 1.03)
            m = simulate(f"""CH3 point sensitivity
Vsrc in 0 {v}
Rfeed in mid {mr}m
Lfeed mid pad 1n
Resr pad c 5m
Ceff c 0 {cap}u
Iload pad 0 PWL(0 {start} 1u {start} 1.1u {end})
.tran 2n 100u
.meas tran mlimit {'MIN' if rise else 'MAX'} v(pad) FROM=1u TO=100u
.meas tran mdc FIND v(pad) AT=100u""")
            assert abs(m["mdc"]-(v-end*mr/1000)) < .0001
            extremes.append(m["mlimit"])
        assert 3.135 <= min(extremes) <= max(extremes) <= 3.465, (extra,extremes)
        print("SIM CH3 extra_mOhm",extra,"cases",len(extremes),"min_max_V",
              min(extremes),max(extremes),"in_window",min(extremes)>=3.135 and max(extremes)<=3.465)


def clock_ramp():
    """U19 at PG transition. Sensitivity only, no claim of actual start current."""
    assert (resistor(81),resistor(82),resistor(83))==(33000,88700,10000)
    for r,mpn in [("R81","RT0603BRD0733KL"),("R82","RC0603FR-0788K7L"),
                  ("R83","RC0603FR-0710KL"),("C198","GRM188R71A105KA61D"),
                  ("C200","GRM21BR60J226ME39L"),("C201","GRM21BR60J226ME39L")]:
        assert parts[r]["props"]["Manufacturer Part"]==mpn
    assert pin("U19",6)=="ANA_PG" and pin("U19",7)=="GND"
    assert pin("C198",1)==pin("U19",9)=="U19_SET"
    assert pin("C198",2)==pin("R83",2)=="GND"
    assert all([pin(r,1),pin(r,2)]==["V3V3_VCO","GND"] for r in ("C200","C201"))

    # RC divider 1% plus 100 ppm/K x 100 K. Independent endpoint signs.
    # PGFB bias is a +/-25 nA sensitivity, not a guaranteed bound.
    trips = []
    for a,b,c,d in product((-1,1),repeat=4):
        top = resistor(82)*(1+.01*a)**2
        bottom = resistor(83)*(1+.01*b)**2
        trips.append((.302+.010*c)*(1+top/bottom)+d*25e-9*top)
    assert 2.77 <= min(trips) < 3.135 < max(trips) <= 3.195
    # Fast-start has ended. Test the RC tail only, starting from the earliest
    # PG point. Independent current, resistor, offset and CSET corners.
    # Subtract 30 mV at the load (1 A x 30 mOhm) for this screen.
    results = []
    for i,r,o,c in product((-1,1),repeat=4):
        ohms = resistor(81)*(1+.001*r)*(1+.0025*r)
        cap = (1+.10*c)*(1+.15*c)
        current = (100+i)*1e-6
        offset = .002*o
        final = ohms*current+offset
        assert 3.253 <= final <= 3.347 and ohms*cap < 42000
        m = simulate(f"""U19 tail after PGFB crossing
Iset 0 s {current}
Rset s 0 {ohms}
Cset s 0 {cap}u IC={min(trips)-offset}
Ereg out 0 s 0 1
Voff reg out {offset}
Rpath reg pin 30m
Iout pin 0 1
.tran 10u 101m uic
.meas tran mtime WHEN v(pin)=3.135 RISE=1
.meas tran m90 FIND v(pin) AT=90m
.meas tran m100 FIND v(pin) AT=100m""")
        tau = ohms*cap*1e-6
        expected = tau*math.log((final-min(trips))/(final-3.165))
        assert abs(m["mtime"]-expected) < 2e-6
        for ms in (90,100):
            calc = final-.030-(final-min(trips))*math.exp(-ms*.001/tau)
            assert abs(m["m"+str(ms)]-calc) < .00001
        assert 3.135 <= m["m90"] <= m["m100"] < 3.465
        results.append(m)
    print("SIM U19 tail",len(results),"PGFB_V",round(min(trips),6),round(max(trips),6),
          "max_to_3V135_ms",round(1000*max(m["mtime"] for m in results),4),
          "min90_V",min(m["m90"] for m in results),"min100_V",min(m["m100"] for m in results))
    # Historical single-rail counterexample. Ideal 1 A contribution for this
    # experiment only. LT3041's internal limit is NOT specified as 1 A.
    excess = sum((225,250,37,500,125,80,80,500,500))*.001 - 1
    for cap in (10,22,44):
        m = simulate(f"""U19 hypothetical charge deficit
Cbank pin 0 {cap}u IC=3.3
Ideficit pin 0 {excess}
.tran 1n 6u uic
.meas tran mtime WHEN v(pin)=3.135 FALL=1""")
        t_us = m["mtime"]*1e6
        assert abs(t_us-cap*(3.3-3.135)/excess) < .0001
        print("SIM historical unsplit charge deficit only",cap,"uF","to_3V135_us",round(t_us,5))


def clock_sweep(low, high, vmin, vmax, vin):
    # U5 VCO pin alone, followed by an independent full-rated source stress.
    assert [pin("U19", k) for k in [1,7,12,13,14]] == ["V5_IF","GND"]+["V3V3_VCO"]*3
    assert pin("U5",10)==pin("C96",1)=="V3V3_VCO"
    assert all(pin("U5",i)=="V3V3_CLK" for i in [17,21,26,38,41,51,57,68])
    assert all(pin(r,15)=="V3V3_CLK" for r in ("U17","U18"))
    assert resistor(81)==33000 and pin("R81",2)=="GND"
    for peak in (.225, 1.):
        results = []
        for mr in (5,30):
            for cap in (10,22,44):
                for rising in (True,False):
                    start,stop,v = (.1*peak,peak,low) if rising else (peak,.1*peak,high)
                    m = simulate(f"""U19 assumed aggregate step
Vset reg 0 {v}
Rloop reg mid {mr}m
Lloop mid ball 1n
Resr ball cc 5m
Ceff cc 0 {cap}u
Iload ball 0 PWL(0 {start} 1u {start} 1.1u {stop})
.tran 1n 50u
.meas tran mball {'MIN' if rising else 'MAX'} v(ball) FROM=1u TO=50u
.meas tran mdc FIND v(ball) AT=50u""")
                    assert abs(m["mdc"]-(v-stop*mr/1000))<.0001
                    assert vmin <= m["mball"] <= vmax, (peak,mr,cap,rising,m)
                    results.append(m["mball"])
        print("SIM U19 sensitivity only",len(results),"cases peak_A",peak,
              "min_V",min(results),"max_V",max(results),
              "CALC nominal_drop_W",round((vin-3.3)*peak,6))


# SET current, offset and BOM-specific resistor extrema. DC lower bound then a
# lumped 1 nH, 10 uF effective capacitor with 5 mOhm ESR and a 100 ns step.
for j,ref in enumerate(["U10","U11","U12","U13","U14","U19"]):
    r = 66 + 3*j
    assert pin("R"+str(r),1)==pin(ref,9) and pin("R"+str(r+1),1)==pin(ref,13)
    assert pin("R"+str(r+1),2)==pin("R"+str(r+2),1)==pin(ref,8)
    rail = pin(ref,13)
    rset = resistor(r)
    rmin, rmax = rset*.999, rset*1.001
    if j < 3:
        trim = 99+j
        assert pin(f"R{r}",2)==pin(f"R{trim}",1)==f"TRIM{10+j}"
        assert pin(f"R{trim}",2)=="GND"
        assert parts[f"R{r}"]["props"]["Manufacturer Part"]=="RQ73C1J9K76BTD"
        assert parts[f"R{trim}"]["props"]["Manufacturer Part"]=="RC0603FR-0762RL"
        assert (rset,resistor(trim))==(9760,62)
        # |delta T| <= 100 C from 25 C covers -40 to +125 C. Opposing
        # endpoint tests include independent initial tolerance and TCR.
        rmin = rmin*(1-10e-6*100)+resistor(trim)*.99*(1-100e-6*100)
        rmax = rmax*(1+10e-6*100)+resistor(trim)*1.01*(1+100e-6*100)
        rset += resistor(trim)
    low = 99e-6*rmin-.002
    high = 101e-6*rmax+.002
    # RC0603FR divider elements have 1% initial tolerance, not 0.1%.
    for idx in (r+1,r+2):
        assert parts[f"R{idx}"]["props"]["Manufacturer Part"].startswith("RC0603FR-")
    trip = .312*(1+resistor(r+1)*1.01/(resistor(r+2)*.99))
    group = [row for row in loads if row["proposed_source"].split()[0]==ref]
    vmin = max(float(x["design_min_V"]) for x in group)
    vmax = min(float(x["design_max_V"]) for x in group)
    assert trip < low and vmin < low < high < vmax,ref
    print("CALC",ref,rail,"set_V",round(low,6),round(high,6),"divider_max_V",round(trip,6))
    assert pin(ref,1)==pin(ref,2)
    vin = pre_reg[pin(ref,1)]
    assert vin > high
    if ref == "U19":
        clock_ramp()
        clock_sweep(low,high,vmin,vmax,vin)
    if not all(row["table_max_mA"] for row in group):
        print("SKIP worst-case load missing",rail)
        continue
    imax = sum(float(row["table_max_mA"])*.001 for row in group)
    print("CALC loss_W",round((vin-.0001*rset)*imax,5),
          "max_DC_loop_mOhm",round((low-vmin)*1e3/imax,3))
    series = [5,30]
    if forward_mohm:
        # These return/contact increments are sensitivity inputs, not measured resistance.
        series.extend(forward_mohm[rail,.060 if ref=="U19" else .045]+extra for extra in (0,5,10))
    for mr in series:
        m = simulate(f"""LDO load step {ref}
Vset reg 0 {low}
Rloop reg mid {mr}m
Lloop mid ball 1n
Resr ball cc 5m
Ceff cc 0 10u
Iload ball 0 PWL(0 {imax*.1} 1u {imax*.1} 1.1u {imax})
.tran 1n 50u
.meas tran mball MIN v(ball) FROM=1u TO=50u
.meas tran mdc FIND v(ball) AT=50u""")
        assert abs(m["mdc"]-(low-mr*.001*imax))<.0001
        print("SIM",rail,mr,"mOhm min_V",m["mball"],"margin_mV",round(1e3*(m["mball"]-vmin),3))
        if j < 3:
            # High SET corner and reverse step check for load-release overshoot.
            fall = simulate(f"""ADC load release {ref}
Vset reg 0 {high}
Rloop reg mid {mr}m
Lloop mid ball 1n
Resr ball cc 5m
Ceff cc 0 10u
Iload ball 0 PWL(0 {imax} 1u {imax} 1.1u {imax*.1})
.tran 1n 50u
.meas tran mpeak MAX v(ball) FROM=1u TO=50u
.meas tran mdc FIND v(ball) AT=50u""")
            assert abs(fall["mdc"]-(high-mr*.001*imax*.1))<.0001
            print("SIM release",rail,mr,"mOhm max_V",fall["mpeak"],
                  "margin_mV",round(1e3*(vmax-fall["mpeak"]),3))
            assert m["mball"] >= vmin and fall["mpeak"] <= vmax, (ref, mr)
