"""Optional independent electrothermal tests for the A4 PCBA. No hardware access.

Use A4_SIM_OUT with a new directory. Inputs: Rust MCP copper model, CAD probe
coordinates, ngspice deck and the actual fabrication archive. Outputs are only
simulation data. Neither foundry stackup guarantees nor thermometry are inferred.
"""
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / 'hardware/lnb-v1/pcb'
SIM = PCB / 'A4-review/simulation/heating'
FAB = PCB.parent / 'fabrication/A4'
LAYERS = ['GTL','G1','G2','GBL']
# Cases: board VBUS source, cable incl. return, U2 model, ambient, effective
# heat transfer per face, copper reference, U7 mA, switch R, regulator setpoint.
CASES = [
    ('pin_sum',5,.2,0,25,12,55,15,.052,3.3),
    ('typical',5,.2,1.35,25,12,55,15,.052,3.3),
    ('power_max',5,.2,1.50,25,12,65,15,.052,3.3),
    ('hot_still',5.25,.1,1.50,50,7,90,35,.078,3.25875),
    ('low_supply',4.75,.35,1.50,50,12,85,35,.071,3.25875),
    ('hot_cooled',5.25,.1,1.50,50,32,90,35,.078,3.25875),
    ('rf_off',5,.2,0,25,12,25,15,.052,3.3)]
U2 = {3:2,4:56,5:1,12:16,16:80,27:68,28:42,29:30,35:48,37:15}
assert sum(U2.values()) == 358
LDOS = [(3,32,33,.00101),(4,35,36,.2084),(27,94,95,.00101)]
def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()

def model():
    out = subprocess.check_output(['cargo','build','--locked','--features','mcp','--bin','lnb-mcp',
                                   '--message-format=json'],cwd=ROOT,text=True)
    exe = next(m['executable'] for m in map(json.loads,out.splitlines()) if m.get('executable'))
    req = [{"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2025-06-18"}},
           {"jsonrpc":"2.0","method":"notifications/initialized"},
           {"jsonrpc":"2.0","id":1,"method":"tools/call",
            "params":{"name":"lnb_thermal","arguments":{"scenario":0}}}]
    lines = subprocess.check_output([exe],cwd=ROOT,input=''.join(json.dumps(r)+'\n' for r in req),text=True)
    g = json.loads(json.loads(lines.splitlines()[-1])["result"]["content"][0]["text"])["result"]
    assert g["hardware_run"] is False
    assert digest(PCB/'SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2') == g["pcb_sha256"]
    assert digest(FAB/'A4-Gerber.zip') == json.loads((PCB/'A4-review/A4-drc.json').read_text('utf8'))['factory_files']['A4-Gerber.zip']
    assert (len(g['nodes_um']), len(g['edges']), len(g['arc_degrees'])) == (947, 947, 323)
    return g

def electrical(case, g, step=10, envelope=None, shutdown=False):
    name,supply,cable,power,_,_,tc,mc,ron,setv = case
    heavy = mc>15
    rise,cin,cout,clna,lag = envelope or (12.05,5.5,7.5,22,180)
    tend = .024 if shutdown else .1
    args = dict(tend=tend,supply=supply,cable=cable,ena=int(name!='rf_off'),tr=rise/1000,
                ron=ron,lna=.09,clna=clna*1e-6,setv=setv,iq=.0051 if heavy else .003)
    pins = g['pin_nodes']
    deck = (SIM/'startup.cir').read_text('ascii')
    deck = deck.replace('%PARAMS%', '.param '+' '.join(f'{k}={v}' for k,v in args.items()))
    es = []
    for j,(net,a,b,r,w) in enumerate(g['edges']):
        # Check trace resistance against the independent metre form.
        if w:
            u,v = [g['nodes_um'][i] for i in (a,b)]
            area = (35 if u[0]==1 else 15.2)*w*1e-12
            half = math.radians(abs(g['arc_degrees'].get(str(j), 0))) / 2
            length = math.dist(u[1:],v[1:]) * (half/math.sin(half) if half else 1)
            assert abs(1.724e-8*length*1e-6/area-r)<1e-9
        es.append((net,a,b,r*(1+.00393*(tc-20))))
    deck = deck.replace('%ROUTES%','\n'.join(
        f'Rwire{i} n{a} n{b} {r}' for i,(_,a,b,r) in enumerate(es)))
    deck = deck.replace('%MCU%','\n'.join(
        f'Rm{k} @U7_{k} 0 {3.3*5000/mc}' for k in [1,9,24,36,48]))
    loads = []
    for pin,ma in U2.items():
        v = f'v(@U2_{pin})'
        # Constant power sharing above 3.15 V, bounded current below it.
        amp = f'({power}*{ma}/358/max({v},3.15))' if power else f'{ma}m'
        loads.append(f'Bchip{pin} @U2_{pin} 0 I={amp}*sat({v}/3.15)')
    deck = deck.replace('%U2%','\n'.join(loads))
    regs = []
    for u,ci,co,extra in LDOS:
        regs.append(f"""Ri{u}a @U{u}_7 i{u} 0.001
Ri{u}b @U{u}_8 i{u} 0.001
Ro{u}a o{u} @U{u}_1 0.001
Ro{u}b o{u} @U{u}_2 0.001
Ci{u} @C{ci}_1 0 {cin}u
Co{u} @C{co}_1 0 {cout+extra}u
Bcmd{u} t{u} 0 V=min(setv,max(0,v(i{u})-0.15))*sat((v(i{u})-2.1)/0.2)
Rlag{u} t{u} f{u} 1k
Clag{u} f{u} 0 {lag}n
* Pass element cannot supply positive current from VIN below VOUT during rail collapse.
Bpass{u} i{u} s{u} I=min(0.7,max(0,(v(f{u})-v(o{u}))/0.01))*sat((v(i{u})-v(o{u}))/0.15)
Vpass{u} s{u} o{u} 0
Biq{u} i{u} 0 I=iq*sat(v(i{u})/2.3)""")
    deck = deck.replace('%LDOS%','\n'.join(regs)).replace('%STEP%',str(step))
    deck = re.sub(r'@([A-Z0-9_]+)',lambda m:'n'+str(pins[m[1]]),deck)
    assert '%' not in deck and '@' not in deck
    with tempfile.TemporaryDirectory() as work:
        f = Path(work)
        (f/'test.cir').write_text(deck,encoding='ascii')
        res = subprocess.run([shutil.which('ngspice_con') or 'ngspice','-n','-b','test.cir'],
                             cwd=f, capture_output=True,text=True,timeout=180)
        log = res.stdout+res.stderr
        if res.returncode or re.search('failed|aborted|error:|Warning:',log,re.I):
            raise RuntimeError(log[-1400:])
        head,data = (f/'waveform.raw').read_bytes().split(b'Binary:\n',1)
        names=[x.split()[1].lower() for x in head.decode('ascii').split('Variables:')[-1].strip().splitlines()]
        w = dict(zip(names,np.frombuffer(data,dtype='<f8').reshape(-1,len(names)).T,strict=True))
    t=w['time']
    assert abs(t[-1]-.03)<1e-10 and np.all(np.diff(t)>0)
    v=lambda node:w['v('+node+')']
    pn=lambda pin:v('n'+str(pins[pin]))
    amps=lambda source:w['i('+source+')']
    sat=lambda x:np.clip(x,0.,1.)
    source=-amps('vsrc')
    p={'U9':(pn('U9_1')-pn('U9_5'))*amps('v9')+pn('U9_1')**2/200000,
       'U12':(pn('U12_1')-pn('U12_6'))*amps('v12')+pn('U12_6')**2/1e7,
       'J3':sum((v('usb')-pn('J3_'+k))**2/.04 for k in ('A4B9','B4A9')),
       'U7':sum(pn(f'U7_{k}')**2*mc/(3.3*5000) for k in (1,9,24,36,48)),
       'digital_aux':pn('U14_12')**2/1650,
       'R2':(pn('R2_1')-pn('R2_2'))**2/.015,
       'R40':(pn('R40_1')-pn('R40_2'))**2/.015,
       'G1':pn('G1_4')**2/600,
       'U17':pn('U17_16')**2/6600, 'U18':pn('U18_16')**2/6600}
    refgate=args['ena']*sat((t-.021)/1e-5)*sat((tend-.001-t)/1e-5)
    p['R39']=pn('R39_2')**2*refgate/10000
    for d,r in [('U5',15),('R11',150),('R12',51)]:
        p[d]=pn('U5_8')**2*r*refgate/(2*216**2)
    p['U5']+=pn('U5_8')**2/1650
    p['U19']=pn('U19_5')**2/800
    a=pn('U1_8')
    p['R1']=7150*(.0006*sat(a/5))**2
    p['U1']=.09*a*sat(a/3)-p['R1']
    chips={k:pn(f'U2_{k}') for k in U2}
    p['U2']=sum(x*sat(x/3.15)*(power*U2[k]/358/np.maximum(x,3.15) if power else U2[k]*.001)
                for k,x in chips.items())
    for u,*_ in LDOS:
        i,o=v('i'+str(u)),v('o'+str(u))
        p['U'+str(u)]=(i-o)*amps('vpass'+str(u))+i*args['iq']*sat(i/2.3)
        for pin,die in [(7,i),(8,i),(1,o),(2,o)]:
            p['U'+str(u)]+=(pn(f'U{u}_{pin}')-die)**2/.001
    trace = []
    copper = defaultdict(float)
    for net,x,y,r in es:
        branch=(v('n'+str(x))-v('n'+str(y)))/r
        copper[net]+=r*branch**2
        trace.append((net,x,y,r,float(branch[-1]),float(r*branch[-1]**2)))
    p['copper']=sum(copper.values())
    pboard=sum(p.values())
    error=(v('usb')*source-pboard)[-1]
    assert abs(error)<1e-5,(name,error)
    caps={'C45':1.3,'C52':13,'C79':.1,'C99':.1,'C40':clna+.1001,'C73':1.21}
    for _,ci,co,extra in LDOS:
        caps['C'+str(ci)]=cin
        caps['C'+str(co)]=cout+extra
    stored=sum(.5e-6*c*pn(k+'_1')[-1]**2 for k,c in caps.items())
    residual=np.trapezoid(v('usb')*source-pboard,t)-stored
    assert abs(residual)<.005*stored,(name,residual,stored)
    assert min(amps('v9'))>=-1e-7 and max(amps('v9'))<.5
    assert np.isfinite(pboard).all()
    for key,watts in p.items():
        assert min(watts)>-.0001,(key,min(watts),t[np.argmin(watts)])
    if shutdown:
        assert min(pn('G1_4')[t>.002])>3.15 and min(pn('U5_8')[t>.002])>3.15
        assert min(pn('U12_6')[(t>.022)&(t<.023)])>4.5
        assert max(pn('U12_6')[t>.029])<.1 and max(refgate[t>=.023])<1e-8
        assert min(refgate[(t>.022)&(t<.0229)])==1
        return dict(g1_min_V=float(min(pn('G1_4')[t>.002])),
                    u5_min_V=float(min(pn('U5_8')[t>.002])),v5_end_V=float(pn('U12_6')[-1]),
                    samples=[[float(1000*t[j]),float(pn('G1_4')[j]),float(pn('U5_8')[j]),
                              float(pn('U12_6')[j]),float(refgate[j]),float(source[j])]
                             for j in np.searchsorted(t,np.arange(300)*.0001)])
    if name!='rf_off':
        assert abs(float(p['U2'][-1])-(power or 1.1814)) < (1e-5 if power else .05)
    else:
        assert max(p['U2'])<1e-6
        assert max(p['R11'])==0 and max(p['R12'])==0
    assert min(pn('G1_4')[t>=.002])>3.15 and min(pn('U5_8')[t>=.002])>3.15
    return t,p,trace,copper,source,amps('v12'),pn('U12_6'),chips,pn('U1_8'),pn('U9_5'),v('usb'),[v('i'+str(u)) for u,*_ in LDOS], [amps('vpass'+str(u)) for u,*_ in LDOS],stored,residual,pn('G1_4'),pn('U5_8'),amps('v9')


from scipy.sparse import coo_matrix, diags
from scipy.sparse.linalg import splu
from functools import lru_cache

POS = {r['ref']:(float(r['x_mm']),float(r['y_mm']))
       for r in csv.DictReader((PCB/'A4-placement.csv').open(encoding='utf8'))}
POS['digital_aux']=POS['U14']
# Exposed pad dimensions in board axes, otherwise approximate contact area.
FOOT = {'U1':(1.6,1),'U2':(4.6,4.6),'U3':(2.44,1.6),'U4':(2.44,1.6),
        'U27':(1.6,2.44),'U7':(5.6,5.6),'U9':(2.9,1.6),'U12':(2.9,1.6),
        'J3':(8,4),'G1':(3.2,2.5),'U17':(3.6,4.2),'U18':(3.6,4.2)}
WATCH = ['U2','U1','U4','U3','U27','U12','U9','U7','G1','J3','R2']
def contact(x,y,w):
    # Exact overlap with grid intervals in mm.
    return np.maximum(0,np.minimum(x[1:],y+w/2)-np.maximum(x[:-1],y-w/2))

@lru_cache(maxsize=3)
def geometry(dx):
    import check_a4_copper as cam
    import shapely as sh
    nx,ny=round(65/dx),round(55/dx)
    assert nx*dx==65 and ny*dx==55
    sub=25
    xs=-15+(np.arange(nx*sub)+.5)*dx/sub
    ys=-10+(np.arange(ny*sub)+.5)*dx/sub
    f=[]
    for s in LAYERS:
        geom=sh.MultiPolygon(cam.indexes[s][1].geometries)
        sh.prepare(geom)
        sampled=sh.contains_xy(geom,xs[None,:],ys[:,None])
        f.append(sampled.reshape(ny,sub,nx,sub).mean(axis=(1,3)))
        assert abs(f[-1].sum()*dx**2/geom.area-1)<.025,(s,f[-1].sum()*dx**2,geom.area)
    barrels=np.zeros((ny,nx))
    holes=0
    # Exclude the four L1-L2 microvias from the through-board thermal barrels.
    sizes={}
    for row in cam.layer('Drill_PTH_Through.DRL').splitlines():
        if m:=re.fullmatch(r'(T\d+)C([\d.]+)',row):
            sizes[m[1]]=float(m[2])
        elif row in sizes:
            dia=sizes[row]
        if row.startswith('X') and 'G85' not in row:
            x,y=map(float,row[1:].split('Y'))
            barrels[int((y+10)/dx),int((x+15)/dx)]+=math.pi*dia*.02*1e-6
            holes+=1
    assert holes==470,holes
    return nx,ny,np.array(f),barrels

def network(dx,h,scale=1,contacts=()):
    nx,ny,f,barrels=geometry(dx)
    area=(dx*.001)**2
    gap=np.array([99.4,1265,99.4])[:,None,None]*1e-6
    fr=(np.pad(gap,((1,0),(0,0),(0,0)))+np.pad(gap,((0,1),(0,0),(0,0))))/2
    cu=np.array([35,15.2,15.2,35])[:,None,None]*1e-6
    cap=(area*(fr*1850*1000+cu*f*8960*385)).ravel()
    sheet=.3*fr+390*cu*f*scale
    idx=np.arange(cap.size).reshape(4,ny,nx)
    edges=[]
    for axis in (0,1,2):
        a,b=np.moveaxis(idx,axis,0)[:-1],np.moveaxis(idx,axis,0)[1:]
        if axis==0:
            cond=(.3*area+390*barrels)/gap
        else:
            cond=2/(1/sheet.ravel()[a]+1/sheet.ravel()[b])
        edges.append((a.ravel(),b.ravel(),cond.ravel()))
    i,j,v=(np.concatenate(col) for col in zip(*edges))
    assert np.all(v>0)
    sink=np.zeros(cap.size)
    sink[idx[[0,3]]]=h*area
    # Keep the same U1 contact area for comparison across layouts.
    # Assumed 1000 W/m²K contact conductance per square metre.
    for ref in contacts:
        x,y=POS[ref]
        if ref=='U1':
            y-=1.0
        a=contact(np.linspace(-15,50,nx+1),x,10)
        b=contact(np.linspace(-10,45,ny+1),y,4 if ref=='U1' else 10)
        coverage=np.outer(b,a)
        assert abs(coverage.sum()-(40 if ref=='U1' else 100))<1e-8
        sink[idx[3]]+=coverage*(.1/100-h*1e-6)
    links=coo_matrix((-v,(i,j)),shape=(cap.size,cap.size)).tocsc()
    K=links+links.T+diags(sink+np.bincount(i,v,cap.size)+np.bincount(j,v,cap.size))
    assert np.max(abs(K@np.ones(len(cap))-sink))<1e-12
    return K,cap,sink

def deposition(dx,g,keys,trace):
    nx,ny,*_=geometry(dx)
    W=np.zeros((nx*ny*4,len(keys)))
    for j,ref in enumerate(keys):
        if ref=='copper':
            for _,a,b,_,_,p in trace:
                l,x,y=g['nodes_um'][a]
                m,u,v=g['nodes_um'][b]
                n=math.ceil(math.hypot(x-u,y-v)/(dx*200)) if l==m else 3
                frac=(np.arange(n)+.5)/n
                xx=((x+frac*(u-x)+15000)/(dx*1000)).astype(int)
                yy=((y+frac*(v-y)+10000)/(dx*1000)).astype(int)
                z=np.arange(3) if l!=m else (0 if l==1 else 2)
                np.add.at(W[:,j],(z*ny+yy)*nx+xx,p/n)
        else:
            x,y=POS[ref]
            a,b=FOOT.get(ref,(1,.5) if ref.startswith('R') else (2,2))
            xx=contact(np.linspace(-15,50,nx+1),x,a)
            yy=contact(np.linspace(-10,45,ny+1),y,b)
            W[:nx*ny,j]=np.outer(yy,xx).ravel()
        W[:,j]/=W[:,j].sum()
    assert abs(W.sum(axis=0)-1).max()<1e-12
    return W

def factor(K):
    return splu(K.tocsc(),permc_spec='MMD_AT_PLUS_A')

def thermal(dx,case,g,r,scale=1,transient=False,contacts=(),plate_R=0):
    name,_,_,_,amb,h,*_=case
    t,p,trace=r[:3]
    K,C,sink=network(dx,h,scale,contacts)
    W=deposition(dx,g,list(p),trace)
    view=W[:,[list(p).index(k) for k in WATCH]].T
    watts=np.array([a[-1] for a in p.values()])
    heat=W@watts
    lu=factor(K)
    rise=lu.solve(heat)
    # A common finite-temperature spreader: response per kelvin of plate rise.
    pads=np.zeros(len(C))
    for ref in contacts:
        x,y=POS[ref]
        if ref=='U1':
            y-=1.0
        a=contact(np.linspace(-15,50,round(65/dx)+1),x,10)
        b=contact(np.linspace(-10,45,round(55/dx)+1),y,4 if ref=='U1' else 10)
        pads[-a.size*b.size:]+=.001*np.outer(b,a).ravel()
    response=lu.solve(pads)
    delta=plate_R*(pads@rise)/(1+plate_R*(sum(pads)-pads@response))
    rise+=response*delta
    plate_W=pads@(rise-delta)
    assert abs(delta-plate_R*plate_W)<1e-8 and not (contacts and transient)
    assert np.max(abs(K@rise-heat-pads*delta))<1e-9 and rise.min()>-1e-8
    rejected=(sink-pads)@rise+plate_W
    assert abs(rejected-watts.sum())<1e-7
    ny,nx=round(55/dx),round(65/dx)
    top=amb+rise[:ny*nx].reshape(ny,nx)
    y,x=np.unravel_index(np.argmax(top),top.shape)
    result=dict(peak_xy_mm=[-15+(int(x)+.5)*dx,-10+(int(y)+.5)*dx],
                top_max_C=float(top.max()),back_max_C=float(amb+rise[-ny*nx:].max()),
                pad_C=dict(zip(WATCH,amb+view@rise)),heat_rejected_W=rejected)
    if contacts:
        result.update(plate_C=amb+delta,plate_W=plate_W,plate_K_W=plate_R)
    if not transient:
        return result
    # Reciprocity: solve for each probe, then project every independent source.
    parts=(lu.solve(view.T).T@W)*watts
    assert np.max(abs(parts.sum(axis=1)-view@rise))<1e-8
    T=np.zeros_like(C)
    first=W@np.array([np.trapezoid(a,t) for a in p.values()])/t[-1]
    history=[]
    for dt,count in [(.03,1),(.01,7),(.1,9),(.5,18),(1,50),(2,120),(5,60)]:
        advance=factor(K+diags(C/dt))
        for _ in range(count):
            q=first if not history else heat
            prev=T
            T=advance.solve(q+prev*C/dt)
            err=C@(T-prev)+dt*(sink@T-q.sum())
            assert abs(err)<1e-7
            time=round(history[-1][1]+dt,6) if history else .03
            history.append([name,time,amb+max(T[:nx*ny]),*(amb+view@T)])
    assert history[-1][1]==600 and T.max()<=rise.max()+1e-5
    return result,history,parts,top


def outcsv(path,cols,rows):
    with path.open('w',encoding='utf8',newline='') as out:
        w=csv.writer(out,lineterminator='\n')
        w.writerow(cols.split())
        for row in rows:
            w.writerow([f'{v:.10g}' if isinstance(v,(np.floating,float)) else v for v in row])

def crossing(t,y,threshold):
    k=np.flatnonzero(y>=threshold)
    if not k.size:
        return None
    j=k[0]
    assert j and y[j]>y[j-1]
    return float(1000*np.interp(threshold,y[j-1:j+1],t[j-1:j+1]))

def metrics(r):
    t,p,_,cu,I,sw,V,chip,lna,dig,bus,ldos,il,stored,residual,g1,u5,u9=r
    vmin=np.min(list(chip.values()),axis=0)
    board=sum(p.values())
    assert min(dig)>=-1e-6 and dig[-1]>3.2
    return dict(g1_min_2_30_V=min(g1[t>=.002]),u5_min_2_30_V=min(u5[t>=.002]),
                g1_V=g1[-1],u5_V=u5[-1],u9_peak_A=max(u9),cap_mJ=stored*1e3,balance_error_uJ=residual*1e6,board_W=board[-1],peak_board_W=board.max(),usb_V=bus[-1],
                usb_peak_A=I.max(),usb_peak_ms=1000*t[I.argmax()],usb_A=I[-1],
                u12_peak_A=sw.max(),u12_peak_W=max(p['U12']),
                u12_peak_ms=1000*t[p['U12'].argmax()],
                u12_mJ_0_30=1000*np.trapezoid(p['U12'],t),
                u12_mJ_4_20=1000*np.trapezoid(p['U12'][(t>=.004)&(t<=.02)],t[(t>=.004)&(t<=.02)]),
                board_mJ_0_30=1000*np.trapezoid(board,t),
                v5_V=V[-1],lna_V=lna[-1],d3v3_V=dig[-1],
                u2_min_V=vmin[-1],u2_all_3V2_ms=crossing(t,vmin,3.2),
                u2_pin_V={str(k):x[-1] for k,x in chip.items()},
                ldo_min_in_V=min(a[-1] for a in ldos),ldo_peak_A=max(a.max() for a in il),
                W={k:x[-1] for k,x in p.items()},rail_W={k:x[-1] for k,x in cu.items()})

def main():
    if not __debug__:
        raise RuntimeError('Run with assertions')
    out=Path(os.environ['A4_SIM_OUT'])
    out.mkdir(parents=True,exist_ok=False)
    g=model()
    files=[PCB/'A4-placement.csv',PCB/'A4-review/A4-probe.json',FAB/'A4-Gerber.zip',
           SIM/'startup.cir',Path(__file__).resolve(),ROOT/'tools/mcp/src/thermal.rs']
    doc=dict(hardware_run=False,kind='simulation',pcb_sha256=g['pcb_sha256'],
             inputs={str(f.relative_to(ROOT).as_posix()):digest(f) for f in files},
             cases=[],sensitivity=[])
    cycle=electrical(CASES[1],g,step=1,shutdown=True)
    outcsv(out/'clock-shutdown.csv','ms G1_V U5_V V5_V internal_reference_enable USB_A',cycle.pop('samples'))
    doc['clock_shutdown']=cycle
    hist,sources,paths,parts,series=[],[],[],[],[]
    maps={}
    for c in CASES:
        key,vin,rwire,u2,ta,h,tc,mc,ron,setv=c
        print('simulating',key,flush=True)
        r=electrical(c,g)
        t,p,trace,cu,I,sw,V,chip,lna,dig,bus,ldos,il,stored,residual,g1,u5,u9=r
        result,H,P,top=thermal(1,c,g,r,transient=True)
        maps[key]=top
        hist.extend(H)
        case=dict(name=key,source_V=vin,cable_ohm=rwire,u2_total_W_or_pin_sum=u2,ambient_C=ta,
                  h_W_m2K=h,copper_C=tc,mcu_mA=mc,u12_ohm=ron,set_V=setv,**metrics(r),**result)
        print(key,case['top_max_C'],case['pad_C']['U1'],case['pad_C']['U4'],flush=True)
        doc['cases'].append(case)
        for j,(ref,a) in enumerate(p.items()):
            sources.append([key,ref,*POS.get(ref,('','')),a.max(),t[a.argmax()]*1000,
                            np.trapezoid(a,t)*1000,a[-1],result['pad_C'].get(ref,'')])
            parts.append([key,ref,*P[:,j]])
        for j,(net,a,b,rho,current,w) in enumerate(trace):
            paths.append([key,net,*g['nodes_um'][a],*g['nodes_um'][b],
                          g['edges'][j][-1],rho,current,w])
        for k in np.searchsorted(t,np.linspace(0,t[-1],301)):
            series.append([key,t[k]*1000,bus[k],V[k],dig[k],lna[k],min(a[k] for a in chip.values()),
                           I[k],sw[k],*[p[ref][k] for ref in ['U12','U1','U2','U4','copper']]])
        if key in ('typical','hot_still'):
            for dx,factor_ in [(.625,1),(1,.5)]:
                check=thermal(dx,c,g,r,scale=factor_)
                doc['sensitivity'].append(dict(name=key,grid_mm=dx,sheet_scale=factor_,**check))
        if key=='hot_still':
            for refs in [('U2',),('U2','U1','U4')]:
                cooled=thermal(1,c,g,r,contacts=refs)
                doc['sensitivity'].append(dict(name='plate'+str(len(refs)),contacts=refs,**cooled))
            for resistance in (3,8):
                cooled=thermal(1,c,g,r,contacts=refs,plate_R=resistance)
                doc['sensitivity'].append(dict(name=f'plate3_R{resistance}',contacts=refs,**cooled))
        if key in ('hot_still','low_supply'):
            for resistance in (2,3,5):
                zone=['U2','U4','U1','G1']
                check=thermal(1,c,g,r,contacts=zone,plate_R=resistance)
                doc['sensitivity'].append(dict(name=f'{key}_plate4_R{resistance}',contacts=zone,**check))
        if key=='power_max':
            for hh in (7,20,32):
                alt_case=(*c[:5],hh,*c[6:])
                cooled=thermal(1,alt_case,g,r)
                doc['sensitivity'].append(dict(name='power_max_h'+str(hh),h_W_m2K=hh,**cooled))
        if key=='typical':
            typical=r
    for label,step,env in [('half_step',5,None),('fast_large_C',10,(9.64,11,11,26.4,100)),
                           ('slow_small_C',10,(14.46,3.3,3.3,10,300))]:
        print('checking',label,flush=True)
        alt=metrics(electrical(CASES[1],g,step,env))
        if step==5:
            for field in ['board_W','usb_peak_A','u12_peak_W','u12_mJ_0_30','u2_all_3V2_ms']:
                assert abs(alt[field]/doc['cases'][1][field]-1)<.01,(field,alt[field])
        doc['sensitivity'].append(dict(name=label,step_us=step,envelope=env,**alt))
    outcsv(out/'temperature.csv','case time_s top_max_C '+' '.join(WATCH),hist)
    outcsv(out/'components.csv','case source x_mm y_mm peak_W peak_ms energy_0_30_mJ steady_W local_board_C',sources)
    outcsv(out/'coupling.csv','case source '+' '.join(WATCH),parts)
    outcsv(out/'routes.csv','case rail start_layer x0_um y0_um end_layer x1_um y1_um width_um R_ohm current_A steady_W',paths)
    outcsv(out/'startup.csv','case ms J3_V V5_V D3V3_V LNA_V U2_min_V USB_A U12_A U12_W U1_W U2_W U4_W copper_W',series)
    (out/'summary.json').write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf8',newline='\n')
    draw(out,maps,doc['cases'],typical,hist)


def draw(out,maps,cases,typical,history):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,
                         'text.color':'#182947','axes.labelcolor':'#223a55','axes.titleweight':'bold',
                         'xtick.color':'#475975','ytick.color':'#475975','axes.edgecolor':'#adc0d4'})
    fig,axs=plt.subplots(1,2,figsize=(12.8,6.15))
    fig.subplots_adjust(left=.055,right=.89,top=.81,bottom=.14,wspace=.16)
    fig.text(.052,.918,'A4    /    Steady-state PCB temperature',fontsize=19,weight='bold')
    fig.text(.052,.864,'SIMULATION     •     Top view, J1 above and USB-C below     •     Surface model, not junction temperature',fontsize=11)
    for ax,i,title in zip(axs,(1,3),('25 °C ambient    /    5.00 V    /    h = 12','50 °C ambient    /    5.25 V    /    h = 7')):
        c=cases[i]
        img=ax.imshow(maps[c['name']],origin='lower',extent=(-15,50,-10,45),cmap='inferno',
                      vmin=40,vmax=math.ceil(maps['hot_still'].max()/5)*5,interpolation='nearest')
        ax.set_title(title,loc='left',pad=10,fontsize=11)
        ax.set_xlabel('x (mm)')
        if i==1:
            ax.set_ylabel('y (mm)')
        for ref,off in [('U2',(-9,0)),('U1',(0,5)),('U4',(-9,0)),('U3',(-6,3)),
                        ('U12',(6,4)),('U9',(6,-2)),('U7',(4,-4)),('U27',(-1,-5))]:
            x,y=POS[ref]
            w,l=FOOT[ref]
            ax.add_patch(Rectangle((x-w/2,y-l/2),w,l,fill=False,lw=1.0,edgecolor='white'))
            ax.annotate(f"{ref}  {c['pad_C'][ref]:.0f}°",(x,y),xytext=(x+off[0],y+off[1]),
                        color='white',ha='center',va='center',fontsize=8.8,
                        bbox=dict(boxstyle='round,pad=.22',fc='#13233a',ec='none',alpha=.92),
                        arrowprops=dict(arrowstyle='-',color='white',lw=.75))
    fig.colorbar(img,cax=fig.add_axes([.915,.18,.015,.59]),label='Board surface (°C)')
    fig.text(.055,.032,'Labels show footprint averages.    |    1 mm grid    |    h in W/(m²·K) per face    |    Beyond rated conditions, values are extrapolations.',fontsize=9)
    fig.savefig(out/'heatmap.png',dpi=150)
    plt.close(fig)
    fig,axs=plt.subplots(1,2,figsize=(12.8,5.3))
    fig.subplots_adjust(left=.07,right=.975,top=.78,bottom=.17,wspace=.23)
    fig.text(.057,.905,'A4    /    Cold start and sustained load',fontsize=19,weight='bold')
    fig.text(.057,.842,'SIMULATION     •     5 V supply, 25 °C ambient, U2 at 1.35 W     •     RF enable requested at 4 ms in this test only',fontsize=11)
    t,p=typical[:2]
    H=np.array([x[1:] for x in history if x[0]=='typical'])
    for ref,colour in [('U2','#b12b41'),('U1','#c87a0e'),('U4','#007d76'),('U12','#3f57b4')]:
        axs[0].plot(t*1000,p[ref],color=colour,label=ref,lw=2)
        axs[1].plot(H[:,0],H[:,2+WATCH.index(ref)],color=colour,label=ref,lw=2)
    for ax,xl,yl in zip(axs,['Time since VBUS ramp began (ms)','Time since VBUS ramp began (s)'],
                             ['Component power (W)','Local board temperature (°C)']):
        ax.grid(alpha=.22)
        ax.set(xlabel=xl,ylabel=yl)
        ax.legend(frameon=False,ncol=2,loc='upper left')
    axs[0].set(xlim=(0,30),ylim=(0,1.53))
    axs[1].set(xlim=(0,600),ylim=(20,100))
    fig.savefig(out/'startup.png',dpi=150)
    plt.close(fig)

if __name__=='__main__':
    main()
