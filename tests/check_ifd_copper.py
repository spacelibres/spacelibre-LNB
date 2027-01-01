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
# The three 3.18 mm internal cutouts are pairs of clockwise GKO semicircles.
# Read the cutter centreline, not the aperture stroke used to display it.
cutouts = [(7.5, 9.35), (7.5, 94.75), (154., 105.)]
outline = objects("GKO")
arcs = [o for o in outline if type(o).__name__ == "Arc"]
assert len(arcs) == 8
for x, y in cutouts:
    sides = [o for o in arcs if math.dist((o.x1+o.cx, o.y1+o.cy), (x,y)) < 1e-5]
    assert len(sides) == 2
    for sign in (-1, 1):
        assert any(o.clockwise and math.dist((o.x1, o.y1), (x+sign*1.59, y)) < 1e-5
                   and math.dist((o.x2, o.y2), (x-sign*1.59, y)) < 1e-5 for o in sides)
assert any(o.clockwise is False and math.dist((o.x1,o.y1),(58.1,7.56)) < 1e-5
           and math.dist((o.x2,o.y2),(56.2,7.56)) < 1e-5
           and math.dist((o.cx,o.cy),(-.95,0)) < 1e-5 for o in arcs)
# Use the actual routed perimeter, including both open-ended notches.
# Check the six circular cutter arcs separately, without chord error.
rim = []
for o in outline:
    if type(o).__name__ == "Arc":
        if any(math.dist((o.x1+o.cx, o.y1+o.cy), c) < 1e-5 for c in cutouts):
            continue
        # Keep both recorded endpoints exact. Trigonometric reconstruction
        # of the last chord can leave a floating-point gap in a closed loop.
        chords = list(o.approximate(max_error=.0001))
        rim.append(sh.LineString([(o.x1, o.y1)] + [(i.x2, i.y2) for i in chords[:-1]]
                                 + [(o.x2, o.y2)]))
    else:
        assert type(o).__name__ == "Line"
        rim.append(sh.LineString([(o.x1, o.y1), (o.x2, o.y2)]))
perimeter = sh.line_merge(sh.MultiLineString(rim))
assert perimeter.is_ring
board = sh.Polygon(perimeter)
assert board.bounds == (0, 0, 160, 111.15)

# A matching library title alone cannot establish the U6 assembly geometry.
# Require one positive, circular flash at every ball on each physical film.
ball_centres = {(66.5+i, 31.5+j) for i in range(26) for j in range(26)}
for film, diameter in (("GTL", .50), ("GTS", .65), ("GTP", .50)):
    found = set()
    for o in objects(film):
        if type(o).__name__ != "Flash" or (o.x, o.y) not in ball_centres:
            continue
        assert (o.x, o.y) not in found and o.polarity_dark
        assert type(o.aperture).__name__ == "CircleAperture" and not o.aperture.hole_dia
        assert o.aperture.diameter == diameter, (film, o.x, o.y, o.aperture)
        found.add((o.x, o.y))
    assert found == ball_centres, (film, len(found))
print("U6 676 circular flashes per film, GTL/GTS/GTP mm 0.50/0.65/0.50")
# Compare the 64 contiguous contact rectangles to the actual union of copper.
# A slanting feed protruding from a pad also fails this check.
entry = sh.box(45,0,79.3,5.60)
windows = sh.union_all([sh.box(45,0,56.2,5.66),sh.box(58.1,0,79.3,5.66)])
hole_gaps = []
edge_gaps = []
for name in ('GTL', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'GBL'):
    poly = sh.union_all([geometry(o) for o in objects(name)])
    assert board.covers(poly), name
    rest = poly
    hole_gaps.extend(poly.distance(sh.Point(x, y))-1.59 for x,y in cutouts)
    if name in ("GTL", "GBL"):
        side = "B" if name=="GTL" else "A"
        lands = []
        for i in range(1,33):
            x = 45.65 + i-1 + (2 if i >= 12 else 0)
            y = 2.40 if side+str(i) in ("A1","B31") else 1.40
            lands.append(sh.box(x-.35,y,x+.35,5.60))
        assert poly.intersection(entry).symmetric_difference(sh.union_all(lands)).area < 1e-5, side
        # Record the known failing contacts, never exempt their entire region.
        for i in (10, 11):
            assert abs(poly.intersection(lands[i]).distance(perimeter)-.20) < 1e-6
        rest = poly.difference(sh.union_all(lands[10:12]))
        # At the heel only a 60 um strip of centred feed can emerge.
        assert poly.intersection(windows).difference(sh.union_all(
            [sh.box(a, b, c, 5.66) for a,b,c,_ in (p.bounds for p in lands)])).area < 1e-5
        for suffix in ("S","P","O"):
            near = [geometry(o) for o in objects(name[:2]+suffix) if o.bounding_box()[0][1] < 5.7]
            exposed = sh.union_all(near).intersection(sh.box(44.9,0,79.4,5.7))
            if suffix == "S":
                assert exposed.symmetric_difference(windows).area < 1e-5
            else:
                assert exposed.is_empty, (side, suffix)
    else:
        assert poly.disjoint(windows), name
    edge_gaps.append(rest.distance(perimeter))
    assert edge_gaps[-1] >= .30-1e-6, (name, edge_gaps[-1])
    parts = sh.get_parts(poly)
    indexes[name] = len(pieces), sh.STRtree(parts)
    pieces.extend(parts)
assert len(hole_gaps) == 24 and min(hole_gaps) >= .35, hole_gaps
print("GKO to copper mm, J3 A11/A12/B11/B12 FAIL 0.20 < 0.30, remaining L1-L8",
      *(round(g, 4) for g in edge_gaps))
print("J3", "64 lands, 4 windows, 3 tooling positions, minimum hole clearance mm", round(min(hole_gaps),5))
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

assert len(rows) == 1302 * 7 + 4
native = json.loads((root/'review/native.json').read_bytes())['components']
by_pin = {part['props']['Designator']+'_'+pin:info['net']
          for part in native.values() for pin,info in part['pinInfoMap'].items()}
pins = json.loads(z.read('FlyingProbeTesting.json'))['pins']['rows']
assert len(pins) == 2098 and set(by_pin) == {row[1] for row in pins}
from check_ifd_stencil import inspect
inspect(root, pins, objects, geometry, layer)
# Check rear LVDS loads, VCO bypass and GPIO3 isolation. Treat
# J3 A fingers separately. They are copper contacts, never solder-paste pads.
paste = [geometry(o) for o in objects("GBP")]
mask = sh.union_all([geometry(o) for o in objects("GBS")])
ink = sh.union_all([geometry(o) for o in objects("GBO")])
assert len(paste)==15 and not ink.is_empty
rear = {r[1]:r for r in pins if r[4]=="B" and not r[1].startswith("J3_")}
assert set(rear)=={f"U24_{i}" for i in range(1,6)} | {"R104_1","R104_2","C217_1","C217_2"} | {"R102_1","R102_2","R103_1","R103_2","C96_1","C96_2"}
drill_centers = sh.MultiPoint([(float(x),float(y)) for x,y in
                               re.findall(r"X(-?[.0-9]+)Y(-?[.0-9]+)",layer("Drill_PTH_Through.DRL"))])
for ref,(_,_,x,y,side,kind,net,*_) in rear.items():
    assert side=="B" and kind=="SMD"
    if ref=="U24_1":
        assert not by_pin[ref] and re.fullmatch(r"NET_\d+",net)
        assert sum(r[6]==net for r in pins)==1
    else:
        assert net==by_pin[ref]
    pt = sh.Point(x*.0254,y*.0254)
    flash, = [g for g in paste if g.contains(pt)]
    area = .26*.30
    if ref.startswith("C217_"):
        area = .50*.54
    elif ref.startswith("R104_"):
        area = .85*.93
    elif ref.startswith("U24_"):
        area = .8385*.31501  # 5-decimal Gerber aperture for SOT353-1
    if ref.startswith("C96_"):
        area = .50*.54
        assert pt.distance(sh.Point(49.695116 if ref=="C96_1" else 48.854884,50.55))<.0001
        assert net==("V3V3_VCO" if ref=="C96_1" else "GND")
    assert abs(flash.area-area)<1e-6 and flash.centroid.distance(pt)<1e-5
    assert mask.covers(flash) and ink.distance(flash)>.10
    assert drill_centers.distance(flash)>.28
    print("rear",ref,net,"ink_to_paste_mm",round(ink.distance(flash),3),
          "nearest_drill_center_mm",round(drill_centers.distance(flash),3))
# Inspect manufacturing output, including overlapping stencil flashes that
# disappear if merged first. These are DFM screens, not assembly guarantees.
entry = {r[1]: r for r in pins if r[1].startswith(("U25_", "C218_", "C219_", "C220_",
                                                  "R105_", "R106_", "R107_", "R108_", "R109_", "R110_", "R111_"))}
assert len(entry) == 41


def top_near(suffix):
    return [geometry(o) for o in objects(suffix) if o.bounding_box()[0][0] < 122 and
            o.bounding_box()[1][0] > 104 and o.bounding_box()[0][1] < 33 and o.bounding_box()[1][1] > 12]


front_ink = sh.union_all(top_near("GTO"))
front_mask = sh.union_all(top_near("GTS"))
front_paste = top_near("GTP")
ep = sh.box(112-1.425,22-1.425,112+1.425,22+1.425)
windows = [g for g in front_paste if g.intersects(ep)]
expected_windows = [sh.box(x-.55,y-.55,x+.55,y+.55) for x in (111.3,112.7) for y in (21.3,22.7)]
assert len(windows)==4 and all(any(g.symmetric_difference(w).area<1e-5 for g in windows) for w in expected_windows)
assert not front_ink.is_empty and front_mask.covers(ep)
gaps = []
for key, (_,_,x,y,side,kind,*_) in entry.items():
    assert side=="T" and kind=="SMD"
    pt = sh.Point(x*.0254,y*.0254)
    opening, = [g for g in sh.get_parts(front_mask) if g.contains(pt)]
    gaps.append(opening.distance(front_ink))
    flashes = [g for g in front_paste if opening.intersects(g)]
    assert len(flashes)==(4 if key=="U25_21" else 1)
    assert all(opening.covers(g) and drill_centers.distance(g)>.28 for g in flashes)
    if key!="U25_21":
        assert flashes[0].centroid.distance(pt)<1e-5
assert min(gaps)>.15
print("entry stencil windows",len(windows),"coverage_pct",round(sum(g.area for g in windows)/ep.area*100,3),
      "ink_to_mask_mm",round(min(gaps),4))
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
assert len(set(aliases.values())) == len(aliases) == 272
assert len(seen)==272 + 363 and all(len(v)==1 for v in seen.values())
assert all(len(v)==1 for v in shorts), "orphan or merged copper island"
# Look up each native junction on its own copper layer. Bare-track is
# a residual category, not a claim about solder mask or an exposed pad.
with (root/"review/junctions.csv").open(encoding="utf8", newline="") as f:
    junctions = list(csv.DictReader(f))
assert len(junctions) == 121
for rec in junctions:
    net, tag = rec["net"], rec["anchor"]
    x, y = (int(rec[k])/1e6 for k in ("x_nm","y_nm"))
    film = ("GTL","G1","G2","G3","G4","G5","G6","GBL")[int(rec["layer"])-1]
    assert groups[island(x,y,film)] in seen[net], rec
    anchor = "track"
    if drill_centers.distance(sh.Point(x,y)) < 1e-5:
        anchor = "via"
    elif film in ("GTL","GBL"):
        for p in pins:
            if p[4] != film[1]:
                continue
            # Conservative disk around the probe position, not a bounding
            # box which could extend beyond a rounded corner.
            if math.dist((x,y), (p[2]*.0254,p[3]*.0254)) < min(p[9],p[10])*.0127-.001:
                assert by_pin[p[1]] == net, rec
                anchor = p[1]
                break
    assert anchor == tag, (rec, anchor)
print("junctions on named copper", len(junctions))
# Check the relocated U1 bypass and the three retained pull-downs.
for pin,x,y in [("C60_1",19.1,69.42988),("C60_2",19.1,70.27012),
                ("R17_1",24.417185,61.1),("R18_1",24.417185,62.5),("R19_1",24.417185,63.9)]:
    p, = [p for p in pins if p[1] == pin]
    assert math.dist((x,y),(p[2]*.0254,p[3]*.0254)) < 1e-5
    assert groups[island(x,y,"GTL")] in seen[by_pin[pin]]
assert drill_centers.distance(sh.Point(18.35,70.27012)) < 1e-5
for film in ("GTL","G1","G3","G6"):
    assert groups[island(18.35,70.27012,film)] in seen["GND"]
for cap, x, pin, net in (("C176",29.9,"U18_15","V3V3_CLK"), ("C177",26.3,"U18_16","V1V8_IO")):
    assert by_pin[pin] == by_pin[cap+"_1"] == net
    assert by_pin[cap+"_2"] == "GND"
    for terminal,y in (("_1",55.92),("_2",57.48)):
        p, = [p for p in pins if p[1] == cap+terminal]
        assert p[4]=="T" and math.dist((x,y),(p[2]*.0254,p[3]*.0254))<1e-5
    assert drill_centers.distance(sh.Point(x,58.3))<1e-5
    for film in ("GTL","G1","G3","G6"):
        assert groups[island(x,58.3,film)] in seen["GND"]
# Both ends of the straight input transition and twelve return holes.
assert {(8.81,79.4),(10.06,79.4)}.issubset(vias)
launch = island(8.81,79.4,"G1")
assert launch==island(10.06,79.4,"G1") and groups[launch] in seen["IF_IN"]
for tag,x0,x1,radius in (("G1",8.81,10.06,.064),("GTL",10.06,13.18492,.089)):
    index = island(x0,79.4,tag)
    assert groups[index] in seen["IF_IN"]
    assert pieces[index].covers(sh.LineString([(x0,79.4),(x1,79.4)]).buffer(radius,cap_style="flat"))
for xs,ys in [((7.95,8.85,9.70,10.55),(77.45,81.36)),((6.93,9.86),(78.32,80.47))]:
    for x in xs:
        for y in ys:
            assert drill_centers.distance(sh.Point(x,y))<1e-5,(x,y)
            assert groups[island(x,y,"GTL")]==groups[island(x,y,"G1")] in seen["GND"]
print("J1 straight IF transition and twelve return holes verified")
# No copper bypass of F1, U25 or R111. Check both ends of each
# local via rather than relying on another connection to the same net.
assert len(set.union(*(seen[k] for k in ("SLOT12","FUSE_OUT","SW_OUT","VIN12_F"))))==4
for k in (1,2,3):
    assert by_pin["U25_"+str(k)]==by_pin["F1_2"]=="FUSE_OUT"
    assert by_pin["U25_"+str(k+12)]==by_pin["C219_1"]==by_pin["R111_1"]=="SW_OUT"
assert by_pin["R111_2"]==by_pin["U7_B3"]==by_pin["U8_B3"]=="VIN12_F"
for x,y0,net,w in [(111.28,26.25,"SW_OUT",1.05),(117.23,27.80,"VIN12_F",1.55)]:
    top = island(x,30.45,"GTL")
    assert groups[top] in seen[net]
    assert pieces[top].covers(sh.box(x-w/2+.0001,y0,x+w/2-.0001,30.45))
    land = sh.box(x-.775,28.65,x+.775,32.25)
    assert pieces[top].covers(land.buffer(-.0001))
    assert sum(g.symmetric_difference(land).area<1e-5 for g in front_paste)==1
assert island(111.28,30.45,"GTL")==island(111.28,26.25,"GTL")==island(111,23.925,"GTL")
for net,exit_layer,points in [
    ("GND","G1",[(x,y) for x in (110.22,113.78) for y in (20.22,23.78)]),
    ("VIN12_F","GBL",[(x,27.80) for x in (116.60,117.23,117.86)])]:
    top = island(*points[0],"GTL")
    if net=="GND":
        assert top==island(112,22,"GTL") and pieces[top].covers(ep.buffer(-.0001))
    for x,y in points:
        assert drill_centers.distance(sh.Point(x,y))<1e-5
        assert island(x,y,"GTL")==top and groups[top]==groups[island(x,y,exit_layer)]
        assert groups[top] in seen[net]
print("entry F1 U25 R111 separate islands, EP to L2 and output to L8 verified")
# Positive and negative checks at actual plated holes in the exported L5 copper.
feeds = {"V5_IF":[(134.7,38.4),(32.6,38.5)],
         "V3V3_VCO":[(35.7,37.5),(49.75,49.75)],
         "V3V3_CLK":[(133.4,42.8),(43.8201,50.42),(43.6001,47.14),
                     (43.6001,44.64),(44.8201,39.14),(48.21,39.8201),
                     (57.3299,43.08),(57.3299,44.79),(57.3299,49.19)]}
for name,holes in feeds.items():
    region = island(*holes[0],"G4")
    assert groups[region] in seen[name]
    for x,y in holes:
        assert drill_centers.distance(sh.Point(x,y)) < .0002
        assert island(x,y,"G4")==region and groups[island(x,y,"GTL")]==groups[region]
assert len({next(iter(seen[name])) for name in feeds})==3
print("L5 U8 CH4, U19 and U8 CH3 feeds continuous and separate")
# UG575, unused external diode pins. Verify the local L1 escape and
# its actual plated return into L2, not only membership in the GND net.
returns = [("T13",78.5,41.5,78,41),("T14",79.5,41.5,80,42)]
# UG576. Both polarities of each never-used RX pair must actually reach L2.
for col,x in enumerate((66.5,67.5),1):
    for row,y in zip("FHKMP",(51.5,49.5,47.5,45.5,43.5)):
        returns.append((row+str(col),x,y,x+.5,y-.5))
    returns.append(("T"+str(col),x,41.5,x-.5,43))
for ball,x,y,vx,vy in returns:
    pin = "U6_"+ball
    probe, = [p for p in pins if p[1]==pin]
    assert probe[4]=="T" and math.dist((x,y),(probe[2]*.0254,probe[3]*.0254))<1e-5
    assert by_pin[pin]=="GND" and drill_centers.distance(sh.Point(vx,vy))<1e-5
    local = island(x,y,"GTL")
    assert local==island(vx,vy,"GTL") and groups[island(vx,vy,"G1")]==groups[local]
    path = [(x,y)]
    if ball in ("T1","T2"):
        radius = .18 / math.tan(math.pi/8)
        for i in range(17):
            a = i*math.pi/64
            path.append((x-radius+radius*math.cos(a),42.32+radius*math.sin(a)))
    path.append((vx,vy))
    assert pieces[local].covers(sh.LineString(path).buffer(.060)), ball
    print("U6 return",ball,"GND via mm",vx,vy)
