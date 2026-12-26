"""Separate manufacturing contours from non-cutting Inventor-style DXF marks."""
import math
from OCP.BRepTools import BRepTools
from OCP.TopoDS import TopoDS
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_WIRE
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from inventcraft.core import kernel as k,dxf
from .geometry import add,mul,sub,unit


def profiles(flat):
    for face in getattr(flat,'_cut_profile',flat.faces):
        outer=BRepTools.OuterWire_s(TopoDS.Face_s(face))
        if outer.IsNull():
            raise ValueError('Açınımın dış çevrimi bulunamadı.')
        wires=TopExp_Explorer(face,TopAbs_WIRE)
        while wires.More():
            wire=wires.Current()
            layer='IV_OUTER_PROFILE' if wire.IsSame(outer) else 'IV_INTERIOR_PROFILES'
            for edge in k.edges(wire):
                yield edge,layer
            wires.Next()


def point(sheet,p,layer):
    x,y=p
    sheet._touch(x,y)
    sheet.items.append(('point',layer,p))
    pair=dxf._pair
    sheet.entities.append(pair(0,'POINT')+pair(8,sheet._layer(layer))+pair(10,'%.6f'%x)
                          +pair(20,'%.6f'%y)+pair(30,'0.0'))


def clipped(a,b,outline):
    edge=BRepBuilderAPI_MakeEdge(k.pnt((*a,0)),k.pnt((*b,0))).Edge()
    overlap=BRepAlgoAPI_Common(edge,outline)
    if not overlap.IsDone():
        raise ValueError('Büküm çizgisi malzeme sınırlarına kırpılamadı.')
    for part in k.edges(overlap.Shape()):
        start,end=k.edge_ends(part)
        if math.dist(start,end)>1.e-6:
            yield start[:2],end[:2]


def bend_layers(sheet,flat,origin,tangents):
    if len(flat.bends)!=len(flat.bend_info):
        raise ValueError('Büküm yönü eksik. Export Flat DXF için standart katmanları seçin.')
    outline=flat.outline()
    for (a,b,_),info in zip(flat.bends,flat.bend_info):
        toward=info.get('toward')
        if toward not in ('front','back'):
            raise ValueError('Büküm yönü belirlenemedi.')
        layer='IV_BEND' if toward=='front' else 'IV_BEND_DOWN'
        for p,q in clipped(a,b,getattr(flat,'_centre_material',outline)):
            sheet.line(sub(p,origin),sub(q,origin),layer)
    if not tangents:
        return
    if hasattr(flat,'_fan_tangents'):
        for a,b in flat._fan_tangents:
            sheet.line(sub(a,origin),sub(b,origin),'IV_TANGENT')
        return
    # A hole through a bend can divide its centre line. Use the unsplit spans
    # on mitred corners and trim the two tangents independently.
    outline=getattr(flat,'_tangent_material',outline)
    spans=getattr(flat,'_guide_spans',None) or [
        (a,b,i['allowance']) for (a,b,_),i in zip(flat.bends,flat.bend_info)]
    for a,b,allowance in spans:
        u,v=unit(sub(b,a))
        for sign in (-.5,.5):
            offset=mul((-v,u),sign*allowance)
            for p,q in clipped(add(a,offset),add(b,offset),outline):
                sheet.line(sub(p,origin),sub(q,origin),'IV_TANGENT')


def pose(panels,frame,centre,xdir,n,t,cut):
    """Resolve the original punch coordinate system on the skin selected as A."""
    from .forming import transform
    from .geometry import dot
    marks={}
    inv=frame.Inverted()
    for side in (1,-1):
        p=centre if side==1 else add(centre,mul(n,-t))
        for face,tr in panels:
            if dot(k.face_normal(face),n)*side<.999999:
                continue
            off=k.distance_to_point(face,p)
            # A through cutter has removed the material at its own centre.
            if not cut and off>1.e-5:
                continue
            placement=inv.Multiplied(tr)
            x,y,z=transform(placement,p)
            if abs(z)>1.e-5:
                continue
            u,v,w=transform(placement,add(p,xdir))
            if abs(w)>1.e-5:
                continue
            angle=math.degrees(math.atan2(v-y,u-x))
            key=round(x,7),round(y,7),side,round(angle,7)
            marks[key]=min(marks.get(key,math.inf),off)
    if marks:
        best=min(marks.values())
        matches=[key for key,dist in marks.items() if dist<best+1.e-5]
        if len(matches)==1:
            return matches[0]
    raise ValueError('Zımba merkezinin yönü tek bir açınım paneline bağlanamadı.')


def measured(recipe,folder):
    if not recipe.get('join') or recipe.get('flat'):
        return recipe.get('flat',[])
    if folder:
        from .stamps import library
        for row in library(folder):
            if row.get('flat') and all(row.get(field)==recipe.get(field) for field in
                                      ('sha256','t','inputs','table_row','volume','join','cut')):
                return row['flat']
    raise ValueError(recipe['file']+' için doğrulanmış Inventor açınımı yok. Form konturunu denetleyin.')


def punch(sheet,ctr,side,angle,contours):
    point(sheet,ctr,'IV_TOOL_CENTER' if side>0 else 'IV_TOOL_CENTER_DOWN')
    radians=math.radians(angle)
    co,si=math.cos(radians),math.sin(radians)
    def at(xy):
        x,y=xy
        return add(ctr,(co*x-si*y*side,si*x+co*y*side))
    for kind,direction,p,*args in contours:
        layer={1:'IV_FEATURE_PROFILES',-1:'IV_FEATURE_PROFILES_DOWN',0:'IV_INTERIOR_PROFILES'}[side*direction]
        if kind=='line':
            sheet.line(at(p),at(args[0]),layer)
        elif kind=='circle':
            sheet.circle(at(p),args[0],layer)
        elif kind=='arc':
            r,a,b=args
            lo,hi=(a,b) if side>0 else (-b,-a)
            sheet.arc(at(p),r,angle+lo,angle+hi,layer)
        else:
            raise ValueError('Tanımsız zımba eğrisi.')



def profile_indices(outlines,recipe,x,y,side,angle):
    """Find the post-cut contour geometrically. No stock or DXF is modified."""
    from .stamps import decode
    tool=decode(recipe['cut'])
    edges=[e for e in k.edges(tool) if all(abs(p[2])<1.e-5 for p in k.edge_ends(e))]
    if not edges:
        return
    reference=k.compound(edges)
    co=math.cos(math.radians(angle))
    si=math.sin(math.radians(angle))
    def matches(pt):
        a,b=pt[0]-x,pt[1]-y
        local=(a*co+b*si,side*(b*co-a*si),0.)
        return k.distance_to_point(reference,local)<1.e-5
    for edge,indices in outlines:
        if all(matches(p) for p in (*k.edge_ends(edge),k.edge_middle(edge))):
            yield from indices
