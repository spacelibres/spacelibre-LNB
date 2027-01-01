"""Independent regression on the expanded GTP/GBP geometry, in board coordinates.
Called by check_ifd_copper. One aperture may serve part of one exposed pad.
No pick-and-place approval, stencil fabrication tolerance, SPI or reflow model.
"""
import csv
import math
import re
from collections import Counter

import shapely as sh


def metrics(obj, polygon):
    """Return exact nominal primitive dimensions, with conservative integer rounding."""
    a = getattr(obj, "aperture", None)
    kind = type(a).__name__
    if kind == "CircleAperture":
        width = a.diameter
        area, length = math.pi*width**2/4, math.pi*width
    elif kind == "ObroundAperture":
        width = min(a.w,a.h)
        straight = abs(a.w-a.h)
        area, length = math.pi*width**2/4+width*straight, math.pi*width+2*straight
    else:
        if kind != "RectangleAperture":
            assert type(obj).__name__=="Region" and not any(obj.arc_centers)
        area, length = polygon.area, polygon.length
        # Do not substitute a bounding box width for an irregular opening.
        x0,y0,x1,y1 = polygon.bounds
        width = min(x1-x0,y1-y0) if polygon.equals(polygon.envelope) else None
    return (math.floor(area*1e6),math.ceil(length*1000),
            math.floor(width*1000) if width else None)


def check_neck(opening, foil):
    # One micrometre per wall beyond the aspect threshold. Require both
    # connectivity of the inset and recovery of every branch. Mitre joins
    # may extend beyond chamfers, so this is not a minimum-width proof.
    radius = (.75*foil + 1)*.001
    inside = opening.buffer(-radius,join_style="mitre")
    assert not inside.is_empty and inside.geom_type=="Polygon" and not inside.interiors
    assert opening.difference(inside.buffer(radius,join_style="mitre")).area < 1e-10


def inspect(root, pins, objects, geometry, layer):
    with (root/"review/bom.csv").open(encoding="utf8") as f:
        murata = {r["ref"] for r in csv.DictReader(f)
                  if r["mpn"] in {"GRM21BR60J226ME39L","GRM21BR71E475KA73L","GCM21B5C2A393GE02L"}}
    assert len(murata)==42 and {"C219","C220"} <= murata
    with (root/"stencil.csv").open(encoding="utf8") as f:
        zones = list(csv.DictReader(f))
    assert [(r["side"],r["zone"],int(r["foil_um"])) for r in zones] == [
        ("T","base",120),("T","J1",80),("T","J4",80),("B","base",100)]
    assert all(r["status"]=="review" for r in zones)
    steps = {r["zone"]:sh.box(*(float(r[k+"_mm"]) for k in ("x_min","y_min","x_max","y_max")))
             for r in zones if r["zone"]!="base"}
    assert steps["J1"].disjoint(steps["J4"])
    drills = []
    for suffix in ("Through","Top_to_Inner1"):
        data = layer("Drill_PTH_"+suffix+".DRL")
        sizes = dict(re.findall(r"(T\d+)C([0-9.]+)",data))
        radius = None
        for line in data.splitlines():
            if line in sizes:
                radius = float(sizes[line])/2
            if line.startswith("X"):
                assert radius and re.fullmatch(r"X[0-9.]+Y[0-9.]+",line),line
                drills.append((sh.Point(*map(float,line[1:].split("Y"))),radius,suffix))
    assert len(drills)==1306
    for side,tag in (("T","GT"),("B","GB")):
        assigned = [r for r in zones if r["side"]==side]
        apertures = objects(tag+"P")
        paste = [geometry(o) for o in apertures]
        assert len(paste)==(2070 if side=="T" else 15)
        tree = sh.STRtree(paste)
        exposed = sh.union_all([geometry(o) for o in objects(tag+"S")])
        sh.prepare(exposed)
        assert all(p.is_valid and p.area>0 and exposed.covers(p) for p in paste)
        # A grossly overlapping or redundant flash must not disappear in a union.
        gap = min(p.distance(paste[j]) for i,p in enumerate(paste)
                  for j in tree.query(p.buffer(.5)) if i<j)
        assert gap>=.15-1e-6
        exceptions = []
        for pt,rad,span in drills:
            if side=="B" and span!="Through":
                continue
            for i in tree.query(pt.buffer(rad)):
                if pt.distance(paste[i])<=rad:
                    assert span=="Top_to_Inner1" and abs(rad-.05)<1e-6
                    exceptions.append((round(pt.x,5),round(pt.y,5)))
        assert sorted(exceptions)==([(8.81,79.4),(20.35,86.09)] if side=="T" else [])

        # Match every ordinary component land to one and only one independent
        # aperture. Gold fingers and test contacts receive no paste. T1 has six
        # physical ground lands with the same logical pad number.
        owners = {}
        ep = Counter()
        for _,pin,x,y,face,kind,net,*_ in pins:
            if face!=side:
                continue
            assert kind=="SMD"
            pt = sh.Point(x*.0254,y*.0254)
            ref = pin.split("_")[0]
            hits = tree.query(pt,predicate="intersects")
            if ref in ("J3","TP1"):
                assert len(hits)==0
                continue
            if pin in ("U5_EP","U25_21","T1_G"):
                ep[pin]+=1
                continue
            assert len(hits)==1,(pin,len(hits))
            i, = hits
            assert i not in owners,(pin,owners.get(i))
            owners[i] = pin
            if ref in murata or ref=="C218":
                assert side=="T"
                p = paste[i]
                assert pt.distance(p.centroid)<.0001,pin
                dims = sorted((p.bounds[2]-p.bounds[0],p.bounds[3]-p.bounds[1]))
                expected = (1.02,1.42) if ref=="C218" else (.76,1.30)
                assert math.dist(dims,expected)<.0001 and p.equals(p.envelope),pin
            if ref in ("U2","U6","U5","T1"):
                p = paste[i]
                assert pt.distance(p.centroid)<.0001,pin
                dims = sorted((p.bounds[2]-p.bounds[0],p.bounds[3]-p.bounds[1]))
                expected = {"U6":(.5,.5),"U2":(.45,.45),"U5":(.25,.85),"T1":(1.0668,1.0668)}[ref]
                assert math.dist(dims,expected)<.0001,(pin,dims)
                shape = "ObroundAperture" if ref=="U5" else "CircleAperture"
                assert type(apertures[i].aperture).__name__==shape
        assert len(owners)==(1999 if side=="T" else 15)
        if side=="T":
            mlcc = {v:paste[i] for i,v in owners.items() if v.split("_")[0] in murata}
            assert len(mlcc)==84
            for ref in murata:
                assert abs(mlcc[ref+"_1"].distance(mlcc[ref+"_2"])-1.2)<.0001,ref
            print("Murata 0805 paste",len(mlcc),"gap mm",1.2)
            assert ep=={"U5_EP":1,"U25_21":1,"T1_G":6}
            rectangles = {"U5_EP":[(50.25,46,6.3,6.3)],"U25_21":[(112,22,2.85,2.85)],
                          "T1_G":[(32.65,65.4,6,8.128),(29.118,62.838,1.064,3.004),
                                  (29.118,67.962,1.064,3.004),(36.182,62.076,1.064,1.48),
                                  (36.182,68.724,1.064,1.48),(36.182,65.4,1.064,.928)]}
            margin = exposed.buffer(.0001)
            for pin,rects in rectangles.items():
                copper = total = 0
                counts = []
                for x,y,w,h in rects:
                    area = sh.box(x-w/2,y-h/2,x+w/2,y+h/2)
                    assert margin.covers(area)
                    hits = tree.query(area,predicate="intersects")
                    counts.append(len(hits))
                    copper += area.area
                    for i in hits:
                        assert i not in owners and area.covers(paste[i]),(pin,i)
                        owners[i] = pin
                        total += paste[i].area
                assert counts=={"U5_EP":[25],"U25_21":[4],"T1_G":[35,2,2,1,1,1]}[pin]
                assert .50 <= total/copper <= .70
                print("stencil",pin,"windows",sum(counts),"nominal_area_pct",round(100*total/copper,3))
        assert set(owners)==set(range(len(paste)))
        groups = Counter()
        area_ratios, aspect_ratios, near = [], [], []
        for i,opening in enumerate(paste):
            zone = "base"
            if side=="T":
                for name,region in steps.items():
                    near.append(opening.distance(region.boundary))
                    if region.intersects(opening):
                        assert region.covers(opening) and owners[i].split("_")[0]==name
                        zone = name
            if owners[i].split("_")[0] in steps:
                assert zone==owners[i].split("_")[0]
            groups[zone]+=1
            foil, = [int(r["foil_um"]) for r in assigned if r["zone"]==zone]
            area,perimeter,width = metrics(apertures[i],opening)
            area_ratios.append(area/(perimeter*foil))
            if width is not None:
                aspect_ratios.append(width/foil)
            else:
                check_neck(opening, foil)
        assert groups=={r["zone"]:int(r["apertures"]) for r in assigned}
        assert len(owners)-len(aspect_ratios)==(84 if side=="T" else 0)
        assert min(area_ratios)>.66 and min(aspect_ratios)>1.5
        if near:
            assert min(near)>=1.5
            print("step clearance mm",round(min(near),4))
        print("stencil",side,len(owners),"web_mm",round(gap,5),
              "min_area_ratio",round(min(area_ratios),5),"min_simple_aspect",round(min(aspect_ratios),5),
              "polygon_neck_checks",len(owners)-len(aspect_ratios))
