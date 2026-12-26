"""Independent Gerber topology test. Solid positive copper, before drill subtraction.
Join plated centres across four layers. Use native EDA probe positions with A4 pin names.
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
z = ZipFile(root/'fabrication/A4/A4-Gerber.zip')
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
with (root/'pcb/A4-review/A4-crossings.csv').open() as f:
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
    ps=list(sh.get_parts(poly))
    indexes[s]=(len(pieces),sh.STRtree(ps))
    pieces.extend(ps)
    assert outline.covers(poly) and poly.distance(outline.boundary) >= .3
    assert mounts.distance(poly) >= 2.6, (s,mounts.distance(poly))
    print(s,len(ps),'to edge',round(poly.distance(outline.boundary),4))
    if s=='G1':
        ground=max(ps,key=lambda p:p.area)
        # The signal barrels require an antipad. Keep the rest of the path over L2.
        for x,y in [(31.25,41.04),(44.45,23.25)]:
            assert abs(sh.Point(x,y).distance(ground)-1.23154) < .002
            for dx in (-2.54,2.54):
                for dy in (-2.54,2.54):
                    assert ground.contains(sh.Point(x+dx,y+dy))
        for path in [[(31.25,36.979),(31.25,39.80)],[(35.819,23.251),(43.21,23.251)]]:
            print('under launch',sh.LineString(path).difference(ground).length)
            assert ground.contains(sh.LineString(path))
    if s=='GTL':
        for path in [[(30.5,39.6),(32,39.6)],[(30.5,38.2),(32,38.2)],
                     [(41,22.5),(41,24)],[(42.75,22.5),(42.75,24)]]:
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
n,groups=connected_components(coo_matrix(([1]*len(rows),(rows,cols)),shape=(len(pieces),)*2),directed=False)
print('plated',len(rows)//3,'groups',n)
by_pin = {a['ref']+'_'+a['pin']:a['net'] for a in csv.DictReader((root/'pcb/A4-pins.csv').open())}
seen=defaultdict(set)
pins=json.loads((root/'pcb/A4-review/A4-probe.json').read_bytes())['pins']['rows']
assert set(by_pin)=={row[1]for row in pins}
for row in pins:
    _,pin,x,y,side,kind,net=row[:7]
    assert by_pin[pin]==net or by_pin[pin]=='-',(pin,net,by_pin[pin])
    group=groups[island(x*.0254,y*.0254,{'T':'GTL','B':'GBL'}[side])]
    seen[pin if by_pin[pin]=='-' else net].add(group)
print('split',[(k,list(v))for k,v in seen.items()if len(v)!=1][:10])
shorts=[[k for k,v in seen.items()if i in v] for i in range(n)]
print('merged',[v for v in shorts if len(v)>1][:5], 'no pin',shorts.count([]))
assert len(rows)==482*3 and len(by_pin)==474 and len(seen)==112
assert all(len(v)==1 for v in seen.values()) and all(len(v)==1 for v in shorts)
print(len(seen),'nets inc NC',len(by_pin),'contacts')
