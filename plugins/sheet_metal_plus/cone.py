"""Carry through contours from the neutral annulus back to a conical shell."""
import math
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeEdge
from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepTools import BRepTools,BRepTools_WireExplorer
from OCP.TopAbs import TopAbs_REVERSED,TopAbs_WIRE
from OCP.TColgp import TColgp_HArray1OfPnt
from OCP.TColStd import TColStd_HArray1OfReal
from OCP.GeomAPI import GeomAPI_Interpolate
from OCP.gp import gp_Pnt
from inventcraft.core import kernel as k
from .geometry import add,sub,mul,dot,cross,unit,plane,panel,precise_volume,validate


def original(m):
    start,end,normal=m['a'],m['b'],m['outer']
    lo=-m['factor']*m['thickness']
    hi=lo+m['thickness']
    profile=panel([add(pt,mul(normal,w)) for pt,w in ((start,lo),(end,lo),(end,hi),(start,hi))])
    return k.revolve(profile,m['origin'],m['axis'],m['angle'])


def mapping(m):
    from .rolled import radial
    r1,r2=m['radii']
    low,high=(m['a'],m['b']) if r1<r2 else (m['b'],m['a'])
    scale=abs(r1-r2)/m['slant']
    rho=min(r1,r2)/scale
    direction=unit(sub(high,low))
    axis=m['axis']
    u=unit(radial(low,m['origin'],axis))
    v=cross(axis,u)
    def convert(p,w):
        x,y=p.X(),p.Y()
        phi=math.atan2(y,x)
        if phi< -1.e-8:
            phi+=math.tau
        move=add(add(low,mul(direction,math.hypot(x,y)-rho)),mul(m['outer'],w))
        r=dot(sub(move,m['origin']),u)
        return gp_Pnt(*add(move,add(mul(u,r*(math.cos(phi/scale)-1)),mul(v,r*math.sin(phi/scale)))))
    return convert


def segment(c,a,b,conv,w):
    for n in (8,16,32,64,128,256):
        points=TColgp_HArray1OfPnt(1,n+1)
        knots=TColStd_HArray1OfReal(1,n+1)
        def at(x):
            return conv(c.Value(a+(b-a)*x),w)
        for j in range(n+1):
            points.SetValue(j+1,at(j/n))
            knots.SetValue(j+1,j/n)
        fit=GeomAPI_Interpolate(points,knots,False,1.e-9)
        fit.Perform()
        if not fit.IsDone():
            continue
        curve=fit.Curve()
        if all(curve.Value((j+.5)/n).Distance(at((j+.5)/n))<1.e-5 for j in range(n)):
            return BRepBuilderAPI_MakeEdge(curve).Edge()
    raise ValueError('Koni üzerindeki kontur 0,00001 mm örnekleme toleransını aştı.')


def cutter(face,conv,t):
    if len(k.explore(face,TopAbs_WIRE))!=1:
        raise ValueError('Koni kesiminde iç içe profil kullanmayın.')
    rim=BRepTools.OuterWire_s(face)
    from inventcraft.core import surfaces
    caps=[]
    loft=BRepOffsetAPI_ThruSections(False,True,1.e-6)
    loft.CheckCompatibility(False)
    for w in (-1.1*t,1.1*t):
        wire=BRepBuilderAPI_MakeWire()
        walk=BRepTools_WireExplorer(rim)
        while walk.More():
            edge=walk.Current()
            c=BRepAdaptor_Curve(edge)
            a,b=c.FirstParameter(),c.LastParameter()
            if edge.Orientation()==TopAbs_REVERSED:
                a,b=b,a
            m=(a+b)/2
            for lo,hi in ((a,m),(m,b)):
                wire.Add(segment(c,lo,hi,conv,w))
            walk.Next()
        loft.AddWire(wire.Wire())
        caps.append(surfaces.patch(k.edges(wire.Wire())))
    loft.Build()
    if not loft.IsDone():
        raise ValueError('Koni kesim aracı üretilemedi.')
    return validate(surfaces.stitch([loft.Shape()]+caps,.0001))


def restore(shape,m):
    from .rolled import sector
    t=m['thickness']
    flat=sector(m,t)
    folded=original(m)
    cuts=BRepAlgoAPI_Cut(flat,shape)
    if not cuts.IsDone():
        raise ValueError('Açılan koniyle fark alınamadı.')
    missing=k.solids(cuts.Shape())
    if abs(precise_volume(flat)-precise_volume(shape)-sum(precise_volume(s) for s in missing))>1.e-4:
        raise ValueError('Açınıma yeni malzeme eklenemez.')
    conv=mapping(m)
    for solid in missing:
        top=[f for f in k.faces(solid) if plane(f) and k.face_normal(f)[2]>.99999999
             and abs(k.shape_centre(f)[2])<1.e-6]
        if len(top)!=1 or abs(k.face_area(top[0])*t-precise_volume(solid))>1.e-4:
            raise ValueError('Koniye yalnız dik ve tam derinlikte kontur kesimi uygulayın.')
        v=precise_volume(folded)
        folded=validate(k.boolean(folded,cutter(top[0],conv,t),'cut'))
        if precise_volume(folded)>=v-1e-6:
            raise ValueError('Kesim koniye aktarılamadı.')
    if m.get('start_angle'):
        folded=k.rotate(folded,m['origin'],m['axis'],m['start_angle'])
    return validate(folded)
