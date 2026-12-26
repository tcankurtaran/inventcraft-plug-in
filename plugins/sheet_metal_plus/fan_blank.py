"""Manufacturing outline for converging press-brake bends."""
import math
from inventcraft.core import kernel as k,sheetmetal as sm
from inventcraft.core.params import evaluate
from inventcraft.core.naming import RefSet
from .forming import bend_graph,world_frame,transform
from .geometry import add,sub,mul,dot,unit,cross
from .engine import resolve
from . import duct


def coordinates(doc,feature,flat,table=None):
    t=flat.thickness
    p=feature.settings
    scope=doc.parameter_scope()
    def size(name):
        return evaluate(p[name],scope)
    r=size('radius')+{'İç':0.,'Orta':t/2,'Dış':t}[p['side']]
    data=duct.profiles(*(doc.sketch(i) for i in feature.sources),p,size,r)
    if data is None:
        return
    nodes,z=data
    if p.get('converge',True):
        left,right,_=duct.tangents(nodes,z,r)
    else:
        left,right,_=duct.extend(nodes,z,r)
    body=k.solids(doc.shape)[0]
    custom=doc.sheet_metal.base
    base=resolve(RefSet.from_list(custom),body)[0] if custom else sm.base_face(body)
    frame,n=world_frame(base)
    panels=[]
    bend_graph(body,base,n,t,evaluate(doc.sheet_metal.k_factor,scope),[],panels,table)
    ends=[[],[],[],[]]
    for i,(L,R) in enumerate(zip(left,right)):
        u=unit(cross(add(sub(R[0],L[0]),sub(R[1],L[1])),sub(L[1],L[0])))
        mid=mul(add(add(*L),add(*R)),.25)
        planes=[(k.distance_to_point(f,mid),tr) for f,tr in panels if abs(dot(k.face_normal(f),u))>1-1.e-9]
        if not planes:
            raise ValueError('Geçiş paneli açık yüzeyde bulunamadı.')
        place=frame.Inverted().Multiplied(min(planes,key=lambda x:x[0])[1])
        if i in (0,len(left)-1):
            x,y,_=transform(place,(L if i==0 else R)[1])
            ends[2].append((x,y,0.))
        s,e=0.,1.
        if p.get('converge',True):
            first,last=(sub(b,a) for a,b in zip(L,R))
            delta=sub(first,last)
            w=dot(first,delta)/dot(delta,delta)
            if nodes[i][0]==nodes[i+1][0]:
                s=w
            else:
                e=w
        for row,q in ((i-1,L),(i,R)):
            if 0<=row<len(left)-1:
                def xy(w):
                    return transform(place,duct.at(q,w))[:2]
                ends[3].append((xy(s),xy(e),xy(0.),xy(1.),row))
        for j in (0,1):
            a,b=nodes[i][j],nodes[i+1][j]
            if a!=b or not p.get('converge',True):
                pts=[transform(place,q) for q in (L[j],R[j])]
                ends[j].append((i,*[(x,y,0.) for x,y,_ in pts]))
    return ends


def meet(a,b,c,d):
    u=unit(sub(b,a))
    v=unit(sub(d,c))
    den=cross(u,v)[2]
    if abs(den)<1.e-10:
        return
    gap=sub(c,b)
    l=cross(gap,v)[2]/den
    m=cross(u,gap)[2]/den
    r=min(l,m)/math.tan(math.acos(max(-1.,min(1.,dot(u,v))))/2)
    return l,m,r


def outline(ends,trim=True,raw=None):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Vec
    low,high,seam=ends[:3]
    seq=low+[(-1,low[-1][2],seam[1])]+[(i,b,a) for i,a,b in reversed(high)]+[(-1,seam[0],low[0][1])]
    lines=[[a,b] for i,a,b in seq]
    arcs={}
    if raw is not None:
        # On a single isolated hinge, the developed end follows the
        # projection of a skew cylinder section. In DXF its chord is used.
        lookup={}
        def key(a,b):
            return frozenset(tuple(round(x,5) for x in p) for p in (a,b))
        for edge in k.edges(raw):
            lookup[key(*k.edge_ends(edge))]=edge
        for j,(i,a,b) in enumerate(seq):
            h,c,d=seq[j-1]
            if not trim or (min(h,i)>=0 and abs(i-h)==1):
                edge=lookup.get(key(d,a))
                if edge is not None:
                    arcs[j]=edge
    if trim:
        for j,(i,c,d) in enumerate(seq):
            h,a,b=seq[j-1]
            if min(i,h)==-1:
                if j in (0,len(low)):
                    continue
                hit=meet(a,b,c,d)
                if not hit:
                    raise ValueError('Geçiş dikişi oluşturulamadı.')
                corner=add(b,mul(unit(sub(b,a)),hit[0]))
                lines[j-1][1]=lines[j][0]=corner
            elif abs(i-h)>1:
                hit=meet(a,b,c,d)
                if hit and hit[2]>1.e-6:
                    l,m,r=hit
                    u=unit(sub(b,a))
                    start=add(b,mul(u,max(l-m,0.)))
                    end=sub(c,mul(unit(sub(d,c)),max(m-l,0.)))
                    if math.dist(start,end)<1.e-6:
                        continue
                    arc=GC_MakeArcOfCircle(k.pnt(start),gp_Vec(*u),k.pnt(end))
                    arcs[j]=BRepBuilderAPI_MakeEdge(arc.Value()).Edge()
                    lines[j-1][1]=start
                    lines[j][0]=end
    wire=BRepBuilderAPI_MakeWire()
    def join(a,b):
        if math.dist(a,b)>1.e-7:
            wire.Add(BRepBuilderAPI_MakeEdge(k.pnt(a),k.pnt(b)).Edge())
    for j,(a,b) in enumerate(lines):
        if j in arcs:
            wire.Add(arcs[j])
        else:
            join(lines[j-1][1],a)
        join(a,b)
    return BRepBuilderAPI_MakeFace(wire.Wire(),True).Face()

def select(doc):
    """Choose the exterior for a new flat when the user hasn't picked A."""
    for i,item in enumerate(doc.features):
        if (item.type_name!='sheet_metal_plus.v1' or item.kind!='transition' or
                item.settings['output']!='Abkant' or item.suppressed):
            continue
        s1,s2=(doc.sketch(j) for j in item.sources)
        lo=duct.open_points(s1)
        if not lo:
            lo=duct.open_points(s2)
            s1,s2=s2,s1
        if not lo or len(lo)!=6 or not duct.arc(s2,s1.plane.normal):
            continue
        if not doc.sheet_metal.base:
            from .engine import refs
            from .geometry import plane
            c=mul(add(lo[1],lo[3]),.5)
            faces=[f for f in k.faces(doc.shape) if plane(f) and
                   dot(k.face_normal(f),sub(k.shape_centre(f),c))>1.e-6]
            if faces:
                doc.sheet_metal.base=refs(doc.shape,'face',[max(faces,key=k.face_area)]).to_list()
        return item


def finish(doc,item,flat,table):
    from .geometry import validate
    from .layers import clipped
    if any(not f.suppressed for f in doc.sheet_metal.flat_features):
        raise ValueError('Karma geçişte açınım kesimlerini katlı parçaya taşıyın.')
    ends=coordinates(doc,item,flat,table)
    if not ends or len(ends[3])!=2*len(flat.bends):
        raise ValueError('Geçişte büküm sayısı değişti. Kesimleri bükümlerden uzaklaştırın.')
    trim=item.settings.get('converge',True)
    raw=flat.outline()
    face=outline(ends,trim,raw)
    chord=outline(ends,trim)
    if not k.is_valid(face) or not k.is_valid(chord):
        raise ValueError('Geçişin kesim hattı kendi üzerine geliyor.')
    later=[f for f in doc.features[doc.features.index(item)+1:] if not f.suppressed and f.type_name!='sketch']
    if later:
        face,chord=transfer_cuts(doc,item,flat,face,chord,table)
    flat.faces=[face]
    flat._cut_profile=[chord]
    flat.solid=validate(k.extrude(face,(0,0,-1),flat.thickness))
    flat._fan_tangents=[(a,b) for a,b,_,_,_ in ends[3]]
    # A bend centre is carried right out to the contour, including the
    # stock spanning a trimmed fan. Tangents stop at each web's own apex.
    lines=[]
    for a,b,angle in flat.bends:
        pad=mul(sub(b,a),.5)
        mid=mul(add(a,b),.5)
        spans=list(clipped(sub(a,pad),add(b,pad),face))
        if not spans:
            raise ValueError('Geçiş büküm çizgisi eksik.')
        p,q=min(spans,key=lambda pair:sum(math.dist(mid,u) for u in pair))
        if math.dist(p,q)<.8*math.dist(a,b):
            raise ValueError('Kesim büküm hattını ayırdı.')
        lines.append((p,q,angle))
    flat.bends=lines

def transfer_cuts(doc,item,flat,face,chord,table):
    """Compare the pristine and machined openings in a common A-face frame.
    Only remove material where the two developments agree about the stock.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from .geometry import plane,precise_volume
    t=flat.thickness
    p=item.settings
    scope=doc.parameter_scope()
    factor=evaluate(doc.sheet_metal.k_factor,scope)
    def size(name):
        return evaluate(p[name],scope)
    ref=duct.hybrid(*(doc.sketch(i) for i in item.sources),t,p,size,factor)
    body=k.solids(doc.shape)[0]
    base=resolve(RefSet.from_list(doc.sheet_metal.base),body)[0]
    frame,n=world_frame(base)
    c=k.shape_centre(base)
    matches=[f for f in k.faces(ref) if plane(f) and dot(k.face_normal(f),n)>1.-1.e-10 and
             abs(dot(sub(k.shape_centre(f),c),n))<1.e-6]
    if not matches:
        raise ValueError('Geçişten sonra sabit panel eşleştirilemedi.')
    anchor=min(matches,key=lambda f:k.distance_to_point(f,c))
    origin=transform(frame.Inverted(),transform(world_frame(anchor)[0],(0,0,0)))
    if table:
        from .tables import blank
        original=blank(ref,anchor,t,factor,[],table)[0]
    else:
        original=sm.unfold(ref,factor,base=anchor,thickness=t)
    initial=k.translate(original.outline(),(origin[0],origin[1],0.))
    def minus(a,b):
        diff=BRepAlgoAPI_Cut(a,b)
        if not diff.IsDone() or not k.is_valid(diff.Shape()):
            raise ValueError('Kesim alanları karşılaştırılamadı.')
        return k.faces(diff.Shape())
    if minus(flat.outline(),initial):
        raise ValueError('Geçişten sonra eklenen malzeme veya kaymış büküm var.')
    cuts=minus(initial,flat.outline())
    if not cuts:
        return face,chord
    delta=k.compound(cuts)
    def area(profile):
        return precise_volume(k.extrude(profile,(0,0,-1),1.))
    expected=sum(area(patch) for patch in cuts)
    def machine(shape):
        result=minus(shape,delta)
        if len(result)!=1 or abs(area(shape)-area(result[0])-expected)>.0001:
            raise ValueError('Kesim köşe geçişine taşıyor veya sacı ayırıyor.')
        return result[0]
    return machine(face),machine(chord)
