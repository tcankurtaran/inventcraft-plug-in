"""Small geometry primitives used by the InventCraft feature adapter. Lengths are mm."""
from math import sqrt, isfinite
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
from OCP.gp import gp_Pnt
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.TopoDS import TopoDS
from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Plane
from inventcraft.core import kernel as k


def add(a, b):
    return tuple(x+y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def mul(a, factor):
    return tuple(x*factor for x in a)


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def length(v):
    return sqrt(dot(v,v))


def unit(v):
    d = length(v)
    if not isfinite(d) or d < 1e-7:
        raise ValueError('Yön için iki farklı nokta gerekir.')
    return mul(v,1/d)


def cross(a,b):
    x,y,z = a
    u,v,w = b
    return y*w-z*v, z*u-x*w, x*v-y*u


def plane(face):
    return BRepAdaptor_Surface(TopoDS.Face_s(face)).GetType() == GeomAbs_Plane


def straight(edge):
    return BRepAdaptor_Curve(TopoDS.Edge_s(edge)).GetType() == GeomAbs_Line


def polygon(points):
    poly = BRepBuilderAPI_MakePolygon()
    for p in points:
        poly.Add(gp_Pnt(*p))
    poly.Close()
    if not poly.IsDone():
        raise ValueError('Kapalı profil oluşturulamadı.')
    return poly.Wire()


def panel(points):
    face = BRepBuilderAPI_MakeFace(polygon(points), True)
    if not face.IsDone():
        raise ValueError('Profil tek düzlemde olmalı.')
    return face.Face()


def validate(shape, count=1):
    if shape is None or not k.is_valid(shape):
        raise ValueError('Geçersiz gövde.')
    # On large imported sheets the parallel, grouped-wire test in 0.6.7 may
    # give different answers on repeated calls. Check the complete, ungrouped
    # BRep with geometry controls and one thread before rejecting the solid.
    from OCP.BRepCheck import BRepCheck_Analyzer
    if not k.sound(shape) and not BRepCheck_Analyzer(shape,True,False).IsValid():
        raise ValueError('Geçersiz katı. Boyutları ve kesişimleri kontrol edin.')
    if count is not None and len(k.solids(shape)) != count:
        raise ValueError('Beklenmeyen gövde sayısı. Kesim sacı ayırıyor veya birleşme eksik.')
    if not isfinite(k.volume(shape)) or k.volume(shape) < 1e-7:
        raise ValueError('Boş katı.')
    return shape


def corner(shape, edges, t):
    if not edges:
        raise ValueError('Sac kalınlığı yönünde kenar seçin.')
    for edge in edges:
        a,b = k.edge_ends(edge)
        if not straight(edge) or abs(length(sub(a,b))-t)>max(1e-5,1e-5*t):
            raise ValueError('Yalnız kalınlık kadar uzun düz köşe kenarları seçilebilir.')
        side = k.faces_beside(shape,edge)
        if len(side)!=2 or not all(map(plane,side)):
            raise ValueError('İki düz yüzün birleştiği bir köşe seçin.')
        if abs(dot(k.face_normal(side[0]),k.face_normal(side[1])))>0.999999:
            raise ValueError('Paralel yüzler köşe oluşturmaz.')


def rip_tool(shape, sketch, gap, t, side, extent):
    if sum(not entity.construction for entity in sketch.entities.values()) != 1:
        raise ValueError('Yalnız bir yarık çizgisi kullanın.')
    edges = k.edges(k.sketch_path_wire(sketch))
    if len(edges)!=1 or not straight(edges[0]):
        raise ValueError('Yarık eskizinde tek bir düz çizgi olmalı.')
    a,b = k.edge_ends(edges[0])
    n = unit(sketch.plane.normal)
    along = unit(sub(b,a))
    across = unit(cross(n,along))
    if extent == 'Yüz boyunca':
        lo = k.bounding_box(shape)
        reach = length(sub(lo[3:],lo[:3])) + 1
        a,b = sub(a,mul(along,reach)), add(b,mul(along,reach))
    shift = {'Orta':-0.5,'Sol':0.,'Sağ':-1.}[side] * gap
    pos = lambda p,x:add(add(p,mul(across,x)),mul(n,-t-1e-5))
    return k.extrude(panel([pos(a,shift),pos(b,shift),pos(b,shift+gap),pos(a,shift+gap)]),
                     n,2*t+2e-5)


def precise_volume(shape):
    # Adaptive quadrature avoids spurious volume drift at spline-bounded openings.
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape,props,1e-9)
    return props.Mass()
