"""Optional offline check of the actual eight-layer EDA export, before etching or drill subtraction.
Pass the path to a fresh unmodified Gerber ZIP including FlyingProbeTesting.json.
Requires gerbonara, shapely 2 and scipy. Never writes production data.
"""
import sys
from pathlib import Path
import csv, json, math, re
from collections import defaultdict
from zipfile import ZipFile
import shapely as sh
from gerbonara.rs274x import GerberFile
root = Path(__file__).resolve().parents[1]/'hardware/ifd/adi'
if not __debug__:
    raise RuntimeError('Requires Python assertions')
z = ZipFile(sys.argv[1])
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

indexes = {}
pieces = []
for name in ('GTL', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'GBL'):
    poly = sh.union_all([geometry(o) for o in objects(name)])
    parts = sh.get_parts(poly)
    indexes[name] = len(pieces), sh.STRtree(parts)
    pieces.extend(parts)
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
assert len(vias) == 4
for x,y in vias:
    rows.append(island(x,y,'GTL'))
    cols.append(island(x,y,'G1'))
n,groups=connected_components(coo_matrix(([1]*len(rows),(rows,cols)),shape=(len(pieces),)*2),directed=False)

assert len(rows) == 1284 * 7 + 4
native = json.loads((root/'review/native.json').read_bytes())['components']
by_pin = {part['props']['Designator']+'_'+pin:info['net']
          for part in native.values() for pin,info in part['pinInfoMap'].items()}
pins = json.loads(z.read('FlyingProbeTesting.json'))['pins']['rows']
assert len(pins) == 2048 and set(by_pin) == {row[1] for row in pins}
# All four rear paste flashes must register to the intended LVDS pads. Treat
# J3 A fingers separately. They are copper contacts, never solder-paste pads.
paste = [geometry(o) for o in objects("GBP")]
mask = sh.union_all([geometry(o) for o in objects("GBS")])
ink = sh.union_all([geometry(o) for o in objects("GBO")])
assert len(paste)==4 and not ink.is_empty
rear = {r[1]:r for r in pins if r[4]=="B" and not r[1].startswith("J3_")}
assert set(rear)=={"R102_1","R102_2","R103_1","R103_2"}
drill_centers = sh.MultiPoint([(float(x),float(y)) for x,y in
                               re.findall(r"X(-?[.0-9]+)Y(-?[.0-9]+)",layer("Drill_PTH_Through.DRL"))])
for ref,(_,_,x,y,side,kind,net,*_) in rear.items():
    assert side=="B" and kind=="SMD" and net==by_pin[ref]
    pt = sh.Point(x*.0254,y*.0254)
    flash, = [g for g in paste if g.contains(pt)]
    assert abs(flash.area-.26*.30)<1e-6 and flash.centroid.distance(pt)<1e-5
    assert mask.covers(flash) and ink.distance(flash)>.10
    assert drill_centers.distance(flash)>.28
    print("rear",ref,net,"ink_to_paste_mm",round(ink.distance(flash),3),
          "nearest_drill_center_mm",round(drill_centers.distance(flash),3))
seen = defaultdict(set)
aliases = {}
members = defaultdict(list)
for _, pin, x, y, side, kind, net, *_ in pins:
    expected = by_pin[pin]
    # The flying probe writer substitutes NET_n for long names. Require
    # a one-to-one mapping, and always group copper by the schematic.
    if expected:
        assert net == expected or re.fullmatch(r"NET_\d+",net)
        assert aliases.setdefault(expected, net) == net
    idx = island(x*.0254, y*.0254, {'T':'GTL','B':'GBL'}[side])
    seen[expected or pin].add(int(groups[idx]))
    members[expected or pin, int(groups[idx])].append(pin)
shorts = [[k for k,v in seen.items() if i in v] for i in range(n)]
print('contacts',len(pins),'groups',n,'no pin',shorts.count([]))
print('split',[(k,sorted(v)[:8]) for k,v in seen.items() if len(v)!=1][:20])
print('merged',[v[:15] for v in shorts if len(v)>1][:10])
for key, names in members.items():
    if len(seen[key[0]]) > 1:
        print(key,len(names),names[:12])
assert len(set(aliases.values())) == len(aliases) == 264
assert len(seen)==264 + 370 and all(len(v)==1 for v in seen.values())
assert all(len(v)==1 for v in shorts), "orphan or merged copper island"
