"""Optional sheet-resistance sensitivity test. Input is the current EDA Gerber ZIP.
The first import validates every probe and barrel using the same supplied artwork.
No package/return/thermal/contact impedance. Equal-current direct ADC balls only.
"""
import sys
import numpy as np
import shapely as sh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import laplacian, connected_components
from scipy.sparse.linalg import spsolve
from check_ifd_copper import groups, seen, pieces, pins, indexes, by_pin, layer, island

pads = {p:(x*.0254,y*.0254) for _,p,x,y,*_ in pins}
drills = [tuple(map(float,l[1:].split("Y"))) for l in layer("Drill_PTH_Through.DRL").splitlines()
          if l.startswith("X")]
stack = [.0994,.20,.21,.40,.21,.20,.0994]
rho = .01724  # ohm mm^2/m; sheet R is rho / thickness in um


def check(name, ref, step):
    group, = seen[name]
    via = [(x,y) for x,y in drills if groups[island(x,y,"GTL")] == group]
    targets = [pads[p] for p,n in by_pin.items() if n==name and p.startswith("U2_")]
    assert len(targets)>0 and via
    offset = 0
    src, dst, prev = [], [], []
    edges = []
    for i,(side,(start,tree)) in enumerate(indexes.items()):
        polys = [pieces[k] for k in range(start,start+len(tree)) if groups[k]==group]
        copper = sh.union_all(polys)
        sh.prepare(copper)
        x0,y0,x1,y1 = copper.bounds
        x = np.arange(x0-step,x1+step,step)
        y = np.arange(y0-step,y1+step,step)
        mask = sh.intersects_xy(copper, x[None,:], y[:,None])
        ids = np.full(mask.shape,-1,dtype=np.int32)
        ids[mask] = offset + np.arange(mask.sum())
        offset += int(mask.sum())
        conductance = (35 if i in (0,7) else 15.2)/rho
        for a,b in ((ids[:,1:],ids[:,:-1]),(ids[1:],ids[:-1])):
            ok = (a>=0) & (b>=0)
            edges.append((a[ok],b[ok],np.full(ok.sum(),conductance)))

        def node(p):
            k = ids[round((p[1]-y[0])/step),round((p[0]-x[0])/step)]
            assert k>=0,(name,p,side)
            return k

        if i==0:
            src = [node(pads[ref+"_"+n]) for n in ("13","14")]
            dst = [node(p) for p in targets]
        curr = np.array([node(p) for p in via])
        if i:
            # 0.16 mm finished cylinder, assumed 20 um plating.
            g = np.pi*.16*.02/(rho*.001*stack[i-1])
            edges.append((prev,curr,np.full(len(curr),g)))
        prev = curr
    a,b,g = (np.concatenate(v) for v in zip(*edges))
    matrix = coo_matrix((g,(a,b)),shape=(offset,offset)).tocsr()
    matrix = matrix + matrix.T
    _, labels = connected_components(matrix,directed=False)
    assert len(set(labels[src+dst]))==1,(name,step,"refine grid")
    free = labels==labels[src[0]]
    free[src]=False
    K = laplacian(matrix).tocsr()[free,:][:,free]
    current = np.zeros(offset)
    current[dst] = 1/len(dst)
    drops = np.zeros(offset)
    drops[free] = spsolve(K,current[free])
    assert np.max(np.abs(K@drops[free]-current[free]))<1e-7
    print("SIM",name,"step_mm",step,"nodes",int(free.sum()),"mOhm min/max",
          round(1000*min(drops[dst]),3),round(1000*max(drops[dst]),3),flush=True)
    return round(1000*max(drops[dst]),3)


forward_mohm = {}
for net,r in [("D0V975","U11"),("TX0V975","U12"),("A0V975","U10"),("A1V9","U13"),("A2V5","U14")]:
    for pitch in ([.060,.045] if len(sys.argv)==2 else [float(sys.argv[2])]):
        forward_mohm[net,pitch] = check(net,r,pitch)
