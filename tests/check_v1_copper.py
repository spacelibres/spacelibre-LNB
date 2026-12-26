"""Independent Gerber topology test. Solid positive copper, before drill subtraction.
Join through holes across four layers and blind holes across L1/L2. Use native EDA probe positions with V1 pin names.
This tests net partitions, not etch tolerance, RF performance or factory acceptance.
"""
from pathlib import Path
import csv, json, math, re
from collections import defaultdict
from zipfile import ZipFile
import shapely as sh
from gerbonara.rs274x import GerberFile
root = Path(__file__).resolve().parents[1]/'hardware/lnb-v1'
if not __debug__:
    raise RuntimeError('Requires Python assertions')
z = ZipFile(root/'fabrication/V1/V1-Gerber.zip')
def layer(s):
    return z.read(next(f for f in z.namelist() if f.endswith(s))).decode()
def objects(s):
    return GerberFile.from_string(layer('.'+s)).objects

def shape(g):
    t=type(g).__name__
    if t=='ArcPoly':
        return sh.Polygon(g.outline).buffer(0)
    if t=='Circle':
        return sh.Point(g.x,g.y).buffer(g.r)
    if t=='Line':
        return sh.LineString([(g.x1,g.y1),(g.x2,g.y2)]).buffer(g.width/2)
    if t=='Rectangle':
        # The solder-mask roundrect macro also uses 90, 180 and 270 degree bars.
        assert abs(math.remainder(g.rotation, math.pi/2)) < 1e-10
        if g.rotation:
            return sh.Polygon(g.to_arc_poly().outline)
        return sh.box(g.x-g.w/2,g.y-g.h/2,g.x+g.w/2,g.y+g.h/2)
    raise ValueError(str(g)[:120])

def geometry(o):
    assert o.polarity_dark
    if type(o).__name__=='Arc':
        return sh.LineString([(o.x1,o.y1)]+[(i.x2,i.y2)for i in o.approximate(max_error=.001)]).buffer(o.aperture.diameter/2)
    return sh.union_all([shape(g)for g in o.to_primitives()])

from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from test_pcb import records, endpoints, path_mm

board=list(records())

# JLCPCB HDI rule subset, mm. Native nets distinguish same-net from foreign copper.
# Only tracks and vias. No pad, pour, process tolerance or impedance guarantee.
def hdi_distances():
    vias = [(v['netName'], sh.Point(v['centerX']*.0254, v['centerY']*.0254),
             v['holeDiameter']*.0254, v['viaDiameter']*.0254, v['ruleName']=='L1-L2')
            for k,_,v in board if k=='VIA']
    wires = [(v['netName'], v['layerId'], sh.LineString([(p.real,p.imag) for p in path_mm(v)]),
              v['width']*.0254) for k,_,v in board if k in ('LINE','ARC')]
    index = sh.STRtree([w[2] for w in wires])
    assert sum(b for _,_,_,_,b in vias)==4
    assert min(w[-1] for w in wires) >= .0762
    foreign = []
    for name,point,diam,land,blind in vias:
        assert land-diam >= (.15 if blind else .10)
        assert .075 <= diam <= .125 if blind else diam >= .15
        if blind:
            assert diam > .0994
        for i in index.query(point.buffer(.85)):
            net,layer,path,width = wires[i]
            if name==net or (blind and layer not in (1,15)):
                continue
            foreign.append(point.distance(path)-(diam+width)/2)
    assert min(foreign) >= .15
    edge = min(min(p.x+15,50-p.x,p.y+10,45-p.y)-d/2 for _,p,d,_,b in vias if b)
    assert edge >= .35
    print('HDI minimum track, hole to foreign track, blind to edge (mm)',
          min(w[-1] for w in wires), min(foreign), edge)
    for same,limit in ((True,.13),(False,.24)):
        gap = min(p.distance(q)-(d+e)/2 for n,p,d,_,b in vias if b
                  for m,q,e,_,_ in vias if (n==m)==same and p!=q)
        print('blind to via same net',same,'(mm)',gap)
        assert gap >= limit

hdi_distances()

traces=[v for k,_,v in board if k in ('LINE','ARC') and v['netName']!='GND']
paths=[sh.LineString([(p.real,p.imag) for p in path_mm(v)]) for v in traces]
tree=sh.STRtree(paths)
points=set()
overlaps={}
for i,a in enumerate(paths):
    for j in tree.query(a,predicate='intersects'):
        if j<=i:
            continue
        u,v=traces[i],traces[j]
        x=a.intersection(paths[j])
        if u['layerId']==v['layerId']:
            # Branches have an endpoint on the other conductor. No hidden same-net crosses.
            assert u['netName']==v['netName'] and x.geom_type=='Point'
            assert min(abs(complex(x.x,x.y)-p) for t in (u,v) for p in endpoints(t)) < .0002
        elif {u['layerId'],v['layerId']}=={1,2} and u['netName']!=v['netName']:
            pair=tuple(t['netName'] for t in sorted([u,v], key=lambda t:t['layerId']))
            for hit in sh.get_parts(x):
                if hit.geom_type=='Point':
                    points.add((*pair,round(hit.x,5),round(hit.y,5)))
                else:
                    overlaps[pair]=overlaps.get(pair,0)+hit.length
with (root/'pcb/V1-review/V1-crossings.csv').open() as f:
    expected={(r['top_net'],r['bottom_net'],float(r['x_mm']),float(r['y_mm']))
              for r in csv.DictReader(f)}
assert points==expected
print('projected points',len(points),'shared projections mm',overlaps)

indexes = {}
pieces=[]
outline=sh.box(-15,-10,50,45)
mounts=sh.MultiPoint([(-12,42),(47,42),(-12,-7),(47,-7)])
for side in ('GTO','GBO','GTS','GBS'):
    assert min(mounts.distance(geometry(o)) for o in objects(side)) >= 2.6, side
for s in ['GTL','G1','G2','GBL']:
    artwork=objects(s)
    arcs=[o for o in artwork if type(o).__name__=='Arc']
    layer_id={'GTL':1,'G1':15,'G2':16,'GBL':2}[s]
    for kind,_,v in board:
        if kind!='ARC' or v['layerId']!=layer_id:
            continue
        a,b=endpoints(v)
        match=next((o for o in arcs if abs(complex(o.x1,o.y1)-a)<.00002
                    and abs(complex(o.x2,o.y2)-b)<.00002
                    and abs(o.aperture.diameter-v['width']*.0254)<.00002
                    and (v['angle']<0)==o.clockwise),None)
        assert match is not None,(s,v['netName'],a,b)
        radius=abs(b-a)/(2*math.sin(math.radians(abs(v['angle']))/2))
        assert abs(math.hypot(match.cx,match.cy)-radius)<.00003
        arcs.remove(match)
    shapes=[geometry(o) for o in artwork]
    poly=sh.union_all(shapes)
    if s=='GTL':
        exported=sh.union_all([a.buffer(t['width']*.0127)
                               for a,t in zip(paths,traces) if t['netName']=='CLK_25'])
        assert poly.buffer(.0011).covers(exported)
        openings=sh.union_all([geometry(o) for o in objects('GTS')])
        hits=[g for g in sh.get_parts(openings) if g.intersects(exported)]
        assert len(hits)==2
        for xy in [(1.26,21.044),(37.70,-5.00)]:
            assert any(g.covers(sh.Point(*xy)) for g in hits)
        hse=sh.union_all([a.buffer(t['width']*.0127)
                         for a,t in zip(paths,traces) if t['netName']=='HSE_25'])
        assert poly.buffer(.0011).covers(hse)
        hits=[g for g in sh.get_parts(openings) if g.intersects(hse)]
        assert len(hits)==2
        for xy in [(6.25,21.467),(11,11.125)]:
            assert any(g.covers(sh.Point(*xy)) for g in hits)
    ps=list(sh.get_parts(poly))
    indexes[s]=(len(pieces),sh.STRtree(ps))
    pieces.extend(ps)
    assert outline.covers(poly) and poly.distance(outline.boundary) >= .3
    assert mounts.distance(poly) >= 2.6, (s,mounts.distance(poly))
    print(s,len(ps),'to edge',round(poly.distance(outline.boundary),4))
    if s=='G1':
        ground=max(ps,key=lambda p:p.area)
        # Include the full nominal conductor width, even on the long J4 leg.
        clocks={'XO_OUT','REF_IN','CLK_BUF','REF_AC','CLK_DRV','CLK_25','HSE_25','FPC_DRV'}
        exported=sh.union_all([a for a,t in zip(paths,traces) if t['netName']=='CLK_25'])
        measured=ground.boundary.distance(exported)
        saved=json.loads((root/'pcb/V1-review/V1-drc.json').read_bytes())['clock_export']
        print('CLK_25 minimum', measured)
        assert measured>.15 and abs(measured-saved['min_centerline_to_ground_boundary_mm'])<.000051
        for t,trace in zip(traces,paths):
            if t['netName'] in clocks:
                assert t['layerId']==1 and ground.covers(trace.buffer(t['width']*.0127)), t
                assert ground.boundary.distance(trace) > .15, t
        # Two isolated L2 escapes. Check both sides and the return under each L1 run.
        # Exclude unrelated antipads and annuli from the local component count.
        escapes=set()
        for x,y,dx,dy in [(31.25,40.64,0,-1),(44.05,23.251,-1,0)]:
            link=sh.LineString([(x,y),(x+1.15*dx,y+1.15*dy)])
            escape,=[part for part in ps if part.contains(link)]
            assert escape!=ground and escape.distance(ground)>.25
            assert link.buffer(.131).covers(escape)
            escapes.add(escape)
            for off in [-.5,.5]:
                assert ground.contains(sh.LineString([(x+dy*off+t*dx,y-dx*off+t*dy)
                                                       for t in (0,1.15)]))
        assert len(escapes)==2
        for path in [[(31.25,36.979),(31.25,39.10)],[(35.819,23.251),(42.51,23.251)]]:
            assert ground.contains(sh.LineString(path))
    if s=='GTL':
        from shapely.affinity import translate, rotate
        # I-PEX drawing 20981 Rev.6 p.3. Compare artwork in the J1 orientation.
        masks={ext:sh.union_all([geometry(o) for o in objects(ext)]) for ext in ('GTS','GTP')}
        opening=sh.box(-1.1,-1.05,1.1,1.05)
        void=sh.Polygon([(-.75,.4),(-.55,.65),(.55,.65),(.75,.4),(.75,-.4),(.55,-.65),
                         (.32,-.65),(.17,-.8),(-.17,-.8),(-.32,-.65),(-.55,-.65),(-.75,-.4)])
        land=sh.box(-.13,-.62,.13,-.20)
        for x,y,angle in [(31.25,41.04,0),(44.45,23.251,90)]:
            def local(copper):
                area=copper.intersection(sh.box(x-1.16,y-1.16,x+1.16,y+1.16))
                return rotate(translate(area,-x,-y),angle,origin=(0,0))
            mask=local(masks['GTS'])
            assert mask.symmetric_difference(opening).area<.0001
            exposed=local(poly).intersection(mask)
            assert exposed.symmetric_difference(opening.difference(void).union(land)).area<.0001
            paste=local(masks['GTP'])
            assert len(sh.get_parts(paste))==5 and paste.difference(exposed).area<.0001
            assert abs(paste.area-1.626575)<.0001
            assert paste.intersection(void).symmetric_difference(sh.box(-.1,-.56,.1,-.26)).area<.0001
        for path in [[(30.5,38.7),(32,38.7)],[(30.5,38.2),(32,38.2)],
                     [(41,22.5),(41,24)],[(42,22.5),(42,24)]]:
            parts=list(sh.get_parts(sh.LineString(path).intersection(poly)))
            assert len(parts)==3 and abs(parts[1].length-.168)<.0001
            for other in (parts[0],parts[2]):
                assert abs(other.distance(parts[1])-.25654)<.0001

def island(x,y,s):
    offset,tree=indexes[s]
    matches=tree.query(sh.Point(x,y),predicate='intersects')
    assert len(matches)==1,(x,y,s)
    return int(matches[0])+offset
rows=[]
cols=[]
for hole in layer('Drill_PTH_Through.DRL').splitlines():
    if not hole.startswith('X'):
        continue
    coords = re.findall(r'X(-?[.0-9]+)Y(-?[.0-9]+)',hole)
    p = sh.MultiPoint([(float(x),float(y)) for x,y in coords]).centroid
    u=[island(p.x,p.y,s)for s in indexes]
    rows.extend(u[:-1])
    cols.extend(u[1:])
blind=layer('Drill_PTH_Top_to_Inner1.DRL').splitlines()
assert [l for l in blind if l.startswith("T")]==["T01C0.10000","T01"]
vias=[tuple(map(float,l[1:].split("Y"))) for l in blind if l.startswith("X")]
assert sorted(vias)==[(31.25,39.49),(31.25,40.64),(42.9,23.251),(44.05,23.251)]
for x,y in vias:
    rows.append(island(x,y,'GTL'))
    cols.append(island(x,y,'G1'))
n,groups=connected_components(coo_matrix(([1]*len(rows),(rows,cols)),shape=(len(pieces),)*2),directed=False)
print('through',(len(rows)-4)//3,'blind',len(vias),'groups',n)
by_pin = {a['ref']+'_'+a['pin']:a['net'] for a in csv.DictReader((root/'pcb/V1-pins.csv').open())}
seen=defaultdict(set)
pins=json.loads((root/'pcb/V1-review/V1-probe.json').read_bytes())['pins']['rows']
assert set(by_pin)=={row[1]for row in pins}
for row in pins:
    _,pin,x,y,side,kind,net=row[:7]
    assert by_pin[pin]==net or by_pin[pin]=='-',(pin,net,by_pin[pin])
    group=groups[island(x*.0254,y*.0254,{'T':'GTL','B':'GBL'}[side])]
    seen[pin if by_pin[pin]=='-' else net].add(group)
print('split',[(k,list(v))for k,v in seen.items()if len(v)!=1][:10])
shorts=[[k for k,v in seen.items()if i in v] for i in range(n)]
print('merged',[v for v in shorts if len(v)>1][:5], 'no pin',shorts.count([]))
assert len(rows)==474*3+4 and len(by_pin)==483 and len(seen)==113
assert all(len(v)==1 for v in seen.values()) and all(len(v)==1 for v in shorts)
print(len(seen),'nets inc NC',len(by_pin),'contacts')
