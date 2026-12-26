"""Chord-limited press-brake generation with normal-thickness end caps."""
import math
from inventcraft.core import kernel as k,surfaces,sheetmetal as sm
from .geometry import add,mul,sub,unit,cross,dot,length,plane,panel,validate


def arc(sk,z):
    rows=[(i,e) for i,e in sk.entities.items() if not e.construction]
    if len(rows)!=1 or rows[0][1].kind!='arc':
        return
    i,e=rows[0]
    c=sk.points[e.points[0]]
    a,b=sk.arc_angles(i)
    start=a if (b-a)*dot(z,sk.plane.normal)>0 else b
    o=sk.plane.to_3d(c.x,c.y)
    u=unit(sub(sk.plane.to_3d(c.x+math.cos(start),c.y+math.sin(start)),o))
    return o,u,e.radius,abs(b-a)


def aligned(s1,s2,offset=False):
    z=s1.plane.normal
    if dot(z,sub(s2.plane.origin,s1.plane.origin))<0:
        z=mul(z,-1)
    a,b=arc(s1,z),arc(s2,z)
    if not a or not b:
        return
    o,x,r,angle=a
    end,x2,r2,angle2=b
    if (abs(dot(z,s2.plane.normal))<1-1e-9 or (not offset and dot(z,unit(sub(end,o)))<1-1e-10)
            or dot(z,sub(end,o))<=1.e-6
            or dot(x,x2)<1-1e-10 or abs(angle-angle2)>1e-8):
        raise ValueError('Yayları paralel iki düzlemde aynı başlangıç doğrultusu ve açıyla çizin. Düzgün geçiş için merkezleri hizalayın.')
    return (o,end,z,x,r,r2),angle


def divisions(mode,size,r,sweep):
    if mode=='Sayı':
        requested=size('count')
        if requested!=int(requested):
            raise ValueError('Dilim sayısı tam sayı olmalı.')
        n=int(requested)
    else:
        limit=size('limit')
        if mode=='Kiriş uzunluğu':
            step=2*math.asin(min(1.,limit/(2*r)))
        elif mode=='Kiriş sapması':
            step=2*math.acos(max(0.,1-limit/r))
        else:
            step=2*math.radians(limit)
        if step<1e-7:
            raise ValueError('Tolerans çok küçük.')
        n=math.ceil(sweep/min(step,math.pi)-1.e-10)
    if not 1<=n<=128 or sweep/n>=math.pi-1.e-6:
        raise ValueError('Geçerli 1–128 dilim ve her dilim için 180° altında açı gerekli.')
    return n


def skin(walls,lo,hi,axes,radius,t,placement,exclude=()):
    # Round the reference skin first. Offset the quilt along its normals,
    # including the rounded patches. A planar end trim would change the blank.
    base=validate(surfaces.stitch(walls+[panel(lo[::-1]),panel(hi)],1.e-6))
    mids=[mul(add(a,b),.5) for a,b in axes]
    ridges=[e for e in k.edges(base) if any(math.dist(k.edge_middle(e),m)<1.e-5 for m in mids)]
    if len(ridges)!=len(mids):
        raise ValueError('Geçiş çizgileri eşleştirilemedi.')
    if ridges:
        base=k.fillet(base,ridges,radius+{'İç':0,'Orta':t/2,'Dış':t}[placement])
    def wall(f):
        if not plane(f):
            return True
        c,n=k.shape_centre(f),k.face_normal(f)
        for pts in (hi,lo,*exclude):
            if all(abs(dot(sub(p,c),n))<1.e-6 for p in pts):
                return False
        return True
    side=surfaces.stitch([f for f in k.faces(base) if wall(f)],1.e-6,False)
    return validate(surfaces.thicken(side,t,{'İç':'out','Orta':'both','Dış':'in'}[placement]))


def circular(params,sweep,t,p,size):
    o,end,z,x,r,r2=params
    y=cross(z,x)
    n=divisions(p['control'],size,max(r,r2),sweep)
    closed=abs(sweep-2*math.pi)<1.e-8
    def pts(c,a):
        return [add(c,mul(add(mul(x,math.cos(u)),mul(y,math.sin(u))),a))
                for u in (sweep*i/n for i in range(n if closed else n+1))]
    lo,hi=pts(o,r),pts(end,r2)
    if n==1:
        face=panel([lo[0],lo[1],hi[1],hi[0]])
        return validate(surfaces.thicken(face,t,{'İç':'out','Orta':'both','Dış':'in'}[p['side']]))
    if closed:
        axes=list(zip(lo,hi))
        exclude=[]
    else:
        axes=list(zip(lo[1:-1],hi[1:-1]))
        exclude=[[o,end,lo[i],hi[i]] for i in (0,-1)]
        lo.append(o)
        hi.append(end)
    walls=[panel([lo[i-1],lo[i],hi[i],hi[i-1]]) for i in range(len(lo))]
    return skin(walls,lo,hi,axes,size('radius'),t,p['side'],exclude)

def rectangle(sk,z):
    lines=[e for e in sk.entities.values() if not e.construction]
    if len(lines)!=4 or any(e.kind!='line' for e in lines):
        return
    def point(i):
        p=sk.points[i]
        return sk.plane.to_3d(p.x,p.y)
    ends=[tuple(map(point,e.points[:2])) for e in lines]
    points={pt for edge in ends for pt in edge}
    if len(points)!=4 or len({frozenset(edge) for edge in ends})!=4:
        return
    c=tuple(sum(pt[i] for pt in points)/4 for i in range(3))
    u=unit(sub(*ends[0]))
    v=unit(cross(z,u))
    a=max(dot(sub(pt,c),u) for pt in points)
    b=max(dot(sub(pt,c),v) for pt in points)
    if min(a,b)<1e-5 or any(abs(abs(dot(sub(pt,c),axis))-h)>1.e-6
          for pt in points for axis,h in ((u,a),(v,b))):
        return
    if any(min(abs(dot(sub(*edge),axis)) for axis in (u,v))>1.e-6 for edge in ends):
        return
    return c,u,v,a,b


def adapter(s1,s2,t,p,size,factor):
    """A rounded rectangle to a round outlet, or a rectangular reducer.
    Each pair of homologous chords is parallel, so all webs are planar.
    """
    from .rolled import circle
    z=s1.plane.normal
    if dot(sub(s2.plane.origin,s1.plane.origin),z)<0:
        z=mul(z,-1)
    if abs(dot(z,s2.plane.normal))<1-1.e-9:
        raise ValueError('Geçiş profilleri paralel düzlemlerde olmalı.')
    first,second=rectangle(s1,z),rectangle(s2,z)
    if not first and not second:
        raise ValueError('İki eş eksenli yay, iki dikdörtgen veya bir dikdörtgen ve bir daire seçin.')
    _,x,y,_,_=first or second
    box=first and second
    if box:
        if max(abs(dot(x,second[1])),abs(dot(y,second[1])))<1-1.e-9:
            raise ValueError('Dikdörtgenlerin kenarları paralel olmalı.')
        n=4
    else:
        outlet=circle(s2 if first else s1)
        if not outlet:
            raise ValueError('Dikdörtgenin karşısına tek bir daire veya dikdörtgen çizin.')
        n=divisions(p['control'],size,outlet[1],2*math.pi)
        n=max(8,4*math.ceil(n/4))
    da=math.tau/n
    def ring(rect):
        if rect:
            c,u,v,a,b=rect
            if abs(dot(u,x))<.5:
                a,b=b,a
            cr=0 if box else size('corner')
            if cr>=min(a,b):
                raise ValueError('Köşe geçişi profilin yarısından küçük olmalı.')
            r=cr/math.cos(da/2)
            a,b=a-cr,b-cr
        else:
            c,r=outlet
            a=b=0
        pts=[]
        for i in range(n):
            alpha=(i+.5)*da
            ca,sa=math.cos(alpha),math.sin(alpha)
            pts.append(add(c,add(mul(x,math.copysign(a,ca)+r*ca),mul(y,math.copysign(b,sa)+r*sa))))
        return c,pts
    o,lo=ring(first)
    end,hi=ring(second)
    dz=dot(sub(end,o),z)
    if dz<1.e-4:
        raise ValueError('İki ayrı kesit düzlemi gerekli.')
    walls=[panel([lo[i-1],lo[i],hi[i],hi[i-1]]) for i in range(n)]
    body=skin(walls,lo,hi,list(zip(lo,hi)),size('radius'),t,p['side'])
    gap=size('gap',True)
    if gap<0 or gap>=min(math.dist(ring[0],ring[-1]) for ring in (lo,hi)):
        raise ValueError('Yarık genişliği panel sınırları içinde olmalı.')
    if not gap:
        return body
    # Extend beyond the inclined end caps, parallel to the two profile centres.
    d=mul(sub(end,o),4*t/dz)
    a,b,h=sub(o,d),add(end,d),mul(y,gap/2)
    tool=k.extrude(panel([sub(a,h),add(a,h),add(b,h),sub(b,h)]),x,
                   3*max(length(sub(q,c)) for c,pts in ((o,lo),(end,hi)) for q in pts)+4*t)
    result=validate(k.boolean(body,tool,'cut'))
    flat=sm.unfold(result,factor,thickness=t)
    if flat.left_out or len(flat.bends)!=n:
        raise ValueError('Yarık bir büküme taşıyor veya geçiş açılamıyor.')
    return result



def displaced(s1,s2):
    from .rolled import circle
    first,second=circle(s1),circle(s2)
    if not first or not second:
        return
    o,r=first
    end,r2=second
    z=s1.plane.normal
    if dot(z,sub(end,o))<0:
        z=mul(z,-1)
    if abs(dot(z,s2.plane.normal))<1-1.e-9 or dot(z,sub(end,o))<1.e-6:
        raise ValueError('Abkant kesitleri iki ayrı paralel düzlemde olmalı.')
    return o,end,z,s1.plane.xdir,r,r2


def open_points(sk):
    from .contours import path
    rows=[e for e in sk.entities.values() if not e.construction]
    if not rows or any(e.kind!='line' for e in rows) or k.open_chain_wire(sk) is None:
        return
    lines=path(sk,False)
    return [lines[0][0]]+[b for a,b,_,_ in lines]


def ruled(s1,s2,t,p,size,factor):
    """Two open polylines, matching straight panels on parallel planes."""
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    lo,hi=open_points(s1),open_points(s2)
    if lo is None or hi is None:
        return
    z=s1.plane.normal
    if dot(z,sub(hi[0],lo[0]))<0:
        z=mul(z,-1)
    if abs(dot(z,s2.plane.normal))<1-1.e-9 or dot(z,sub(hi[0],lo[0]))<1.e-6:
        raise ValueError('İki ayrı paralel düzlemde açık kesit çizin.')
    if len(lo)!=len(hi):
        raise ValueError('İki açık profilde aynı sayıda doğru gerekli.')
    def directions(points):
        return [unit(sub(b,a)) for a,b in zip(points,points[1:])]
    def compatible(points):
        return all(dot(a,b)>1-1.e-10 for a,b in zip(directions(lo),directions(points)))
    if not compatible(hi):
        hi.reverse()
        if not compatible(hi):
            raise ValueError('Karşılıklı kenarlar paralel olmalı. Kesitlerin sırasını denetleyin.')
    def area2(pts):
        return sum(dot(cross(sub(a,pts[0]),sub(b,pts[0])),z) for a,b in zip(pts,pts[1:]))
    if area2(lo)<-1.e-7:
        lo.reverse()
        hi.reverse()
    walls=[panel([a,b,d,c]) for a,b,c,d in zip(lo,lo[1:],hi,hi[1:])]
    base=surfaces.stitch(walls,1.e-6,False)
    placement=p['side']
    if len(walls)>1:
        radius=size('radius')
        maker=BRepFilletAPI_MakeFillet(base)
        segments=directions(lo)
        for i,(a,b) in enumerate(zip(segments,segments[1:]),1):
            turn=dot(cross(a,b),z)
            if abs(turn)<1.e-7:
                raise ValueError('Aynı doğrultudaki kenarları tek çizgiye indirin.')
            mid=mul(add(lo[i],hi[i]),.5)
            matches=[e for e in k.edges(base) if math.dist(k.edge_middle(e),mid)<1.e-5]
            if len(matches)!=1:
                raise ValueError('Geçiş bükümü tek bir kenarla eşleştirilemedi.')
            extra={'İç':0.,'Orta':t/2,'Dış':t}[placement]
            maker.Add(radius+(extra if turn>0 else t-extra),matches[0])
        maker.Build()
        if not maker.IsDone() or not k.is_valid(maker.Shape()):
            raise ValueError('Büküm yarıçapı iki kesite sığmıyor.')
        base=maker.Shape()
    result=validate(surfaces.thicken(base,t,{'İç':'out','Orta':'both','Dış':'in'}[placement]))
    if len(walls)>1:
        flat=sm.unfold(result,factor,thickness=t)
        if flat.left_out or len(flat.bends)!=len(walls)-1:
            raise ValueError('Geçişte açılmayan bir panel var.')
    return result
