"""Split a measured multi-edge bend at each tangent, including inclined walls."""
import math
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Plane
from inventcraft.core import kernel
from inventcraft.core.sketch import Sketch,SketchPlane
from inventcraft.core.features import SketchFeature, ExtrudeFeature
from editable import drive


def arms(joined,thickness,height,key,label):
    # The two parallel faces of a straight wall have identical quadrilateral
    # outlines. The shorter parallel edge is at the tip of a mitered pair.
    roots=[]
    profiles=[]
    for n,solid in enumerate(kernel.solids(joined),1):
        walls=[]
        for face in kernel.faces(solid):
            s=BRepAdaptor_Surface(face)
            if s.GetType()!=GeomAbs_Plane:continue
            normal=np.array(s.Plane().Axis().Direction().Coord())
            if abs(normal[2])<.7 or len(kernel.vertices(face))!=4:continue
            if normal[2]<0:normal=-normal
            verts=np.array([kernel.vertex_point(v) for v in kernel.vertices(face)])
            walls.append((float(verts[0]@normal),verts,normal,face))
        if len(walls)!=2:raise ValueError('Düz flanş yüzleri bulunamadı')
        low,high=sorted(walls,key=lambda x:x[0])
        _,v,z,f=high
        if abs(high[0]-low[0]-thickness)>1e-5:raise ValueError('Kol kalınlığı')
        # Bend axes lie in XY. The tangent end has a cylindrical neighbour.
        ordered=sorted(((math.dist(a,b),a,b) for i,a in enumerate(v) for b in v[:i]
                        if abs(a[2]-b[2])<1e-5),key=lambda p:p[0],reverse=True)
        if len(ordered)!=2:raise ValueError('Eğimli kol ekseni')
        _,a,b=ordered[0]
        x=(b-a)/np.linalg.norm(b-a)
        y=np.cross(z,x)
        if (v.mean(axis=0)-a)@y<0:x=-x
        origin=tuple(float(c) for c in a)
        plane=SketchPlane(origin,tuple(map(float,z)),tuple(map(float,x)),label)
        sk=Sketch(plane,f'{label} kol {n}')
        pts=sorted((plane.to_2d(p) for p in v),key=lambda q:q[1])
        base,tip=sorted(pts[:2]),sorted(pts[2:])
        ids=[]
        for u,w in base:
            if abs(w)>1e-5:raise ValueError('Teğet kenar bozuk')
            ids.append(sk.add_point(u,0,fixed=True))
        for (x0,_),(u,w) in zip(base,tip):
            if w<1e-5:raise ValueError('Düz kol boyu')
            k=sk.add_point(u,w)
            drive(sk,k,[f'{u:.14g} + ({(u-x0)/w:.14g})*({key}-{height})',f'{w:.14g} + ({key}-{height})'])
            ids.append(k)
        for i,j in ((0,1),(1,3),(3,2),(2,0)):sk.add_line_ids(ids[i],ids[j])
        prism=kernel.extrude(f,tuple(map(float,-z)),thickness)
        roots.extend(kernel.solids(kernel.boolean(solid,prism,'cut')))
        profiles.append(sk)
    return kernel.compound(roots),profiles


def resize_flat(stock,truth,angle,radius,delta,t):
    """Extend/trim only terminal edges of the matching developed arms."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pnt
    from inventcraft_plugin_ipt_bridge.ipt_history import box
    if abs(delta)<1e-7:return stock
    b=box(stock)
    mid=(b[0]+b[3])/2
    segments=[]
    for e in kernel.edges(stock):
        pts=[kernel.vertex_point(v) for v in kernel.vertices(e)]
        if len(pts)!=2 or max(abs(p[2]-b[5]) for p in pts)>1e-6:continue
        if abs(math.dist(*pts)-kernel.edge_length(e))<1e-6:segments.append(pts)
    body=stock
    count=0
    for row in truth['bends']:
        p,q=row['line']
        if abs(row['angle']-angle)+abs(row['radius']-radius)>1e-5 or abs(p[0]-q[0])>1e-5:continue
        if abs(p[0]-mid)<(b[3]-b[0])*.4:continue
        side=1 if p[0]>mid else -1
        lo,hi=sorted((p[1],q[1]))
        ends=[sorted(pair,key=lambda k:k[1]) for pair in segments
              if abs(pair[0][0]-pair[1][0])<1e-6 and side*(pair[0][0]-p[0])>1e-5
              and lo-1e-5<=pair[0][1]<=hi+1e-5 and lo-1e-5<=pair[1][1]<=hi+1e-5]
        a,c=max(ends,key=lambda pair:side*pair[0][0])
        def shifted(u):
            v,=[v for pair in segments for w,v in (pair,pair[::-1])
                 if math.dist(w,u)<1e-5 and side*(u[0]-v[0])>1e-5]
            if side*(u[0]-v[0])+delta<1e-5:raise ValueError('Flanş teğet sınırı')
            return (u[0]+side*delta,u[1]+side*delta*(u[1]-v[1])/(u[0]-v[0]),u[2])
        aa,cc=shifted(a),shifted(c)
        if aa[1]>=cc[1]:raise ValueError('Kesişen flanş kolları')
        poly=BRepBuilderAPI_MakePolygon()
        for v in (a,c,cc,aa):poly.Add(gp_Pnt(*v))
        poly.Close()
        tool=kernel.extrude(BRepBuilderAPI_MakeFace(poly.Wire(),True).Face(),(0,0,-1),t)
        body=kernel.boolean(body,tool,'join' if delta>0 else 'cut')
        count+=1
    if not count:raise ValueError('Açınım uçları eşleşmedi')
    return kernel.unify(body)
