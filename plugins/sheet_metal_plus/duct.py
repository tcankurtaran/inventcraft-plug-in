"""Open rectangular inlet and arc outlet, with developable press-brake fans."""
import math
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.gp import gp_Pnt,gp_Dir,gp_Ax3,gp_Cylinder
from inventcraft.core import kernel as k,surfaces,sheetmetal as sm
from .geometry import add,mul,sub,unit,cross,dot,length,panel,validate
from .facets import open_points,arc,divisions


def profiles(s1,s2,p,size,radius):
    lo=open_points(s1)
    if lo is None:
        lo=open_points(s2)
        s1,s2=s2,s1
    if lo is None or len(lo)!=6:
        return
    z=s1.plane.normal
    if dot(z,sub(s2.plane.origin,s1.plane.origin))<0:
        z=mul(z,-1.)
    data=arc(s2,z)
    if not data:
        return
    center,start,R,sweep=data
    if abs(dot(z,s2.plane.normal))<1-1.e-10 or dot(z,sub(center,lo[0]))<1.e-5:
        raise ValueError('Açık dikdörtgen ve yay iki ayrı paralel düzlemde olmalı.')
    if dot(cross(sub(lo[1],lo[0]),sub(lo[2],lo[1])),z)<0:
        lo.reverse()
    y=unit(sub(lo[1],lo[0]))
    x=cross(y,z)
    for a,b,u in zip(lo,lo[1:],(y,mul(x,-1),mul(y,-1),x,y)):
        if dot(unit(sub(b,a)),u)<1-1.e-10:
            raise ValueError('Bir kenarı aralıklı dikdörtgen çizin.')
    if abs(dot(sub(lo[-1],lo[0]),x))>1.e-6 or dot(sub(lo[0],lo[-1]),y)<1.e-5:
        raise ValueError('Yarığı aynı kenarda açık bırakın.')
    a=math.atan2(dot(start,y),dot(start,x))
    b=a+sweep
    if a<0 or a>=math.pi/2-1.e-5 or b>math.tau or b<=1.5*math.pi+1.e-5:
        raise ValueError('Yayın aralığı dikdörtgenin açık kenarına bakmalı.')
    def point(u):
        return add(center,add(mul(x,R*math.cos(u)),mul(y,R*math.sin(u))))
    angles=[a,math.pi/2,math.pi,3*math.pi/2,b]
    mode=p['control']
    nodes=[(lo[0],point(a))]
    for i,(u,v) in enumerate(zip(angles,angles[1:]),1):
        n=divisions(mode,size,R,v-u)
        if mode=='Sayı':
            n=math.ceil(n/4)
        for j in range(n+1):
            nodes.append((lo[i],point(u+(v-u)*j/n)))
    nodes.append((lo[-1],point(b)))
    if len(nodes)>130:
        raise ValueError('Toleransı büyütün. Toplam en çok 128 büküm destekleniyor.')
    if not p.get('converge',True):
        for i,sign in ((1,1.),(-2,-1.)):
            nodes[i]=(nodes[i][0],add(nodes[i][1],mul(y,sign*radius)))
    return nodes,z


def tangents(nodes,z,r):
    normals=[]
    for (a,b),(c,d) in zip(nodes,nodes[1:]):
        normals.append(unit(cross(add(sub(c,a),sub(d,b)),sub(b,a))))
    left=[nodes[0]]
    right=[]
    axes=[]
    for (a,b),u,v in zip(nodes[1:-1],normals,normals[1:]):
        d=unit(sub(b,a))
        cosine=dot(u,v)
        if dot(cross(u,v),d)<1.e-6:
            raise ValueError('Geçiş köşesinin açısı uygun değil.')
        mid=mul(add(u,v),-r/(1+cosine))
        axes.append((add(a,mid),d,u,math.acos(cosine)))
        for n,side in ((u,right),(v,left)):
            offset=add(mid,mul(n,r))
            offset=sub(offset,mul(d,dot(offset,z)/dot(d,z)))
            side.append((add(a,offset),add(b,offset)))
    right.append(nodes[-1])
    return left,right,axes


def converge(nodes,z,r):
    left,right,axes=tangents(nodes,z,r)
    starts,ends={},{}
    for i,((a,b),(c,d)) in enumerate(zip(nodes,nodes[1:])):
        first,last=(sub(m,n) for m,n in zip(right[i],left[i]))
        delta=sub(first,last)
        w=dot(first,delta)/dot(delta,delta)
        if a==c:
            starts[a]=max(starts.get(a,0.),w)
        else:
            ends[b]=min(ends.get(b,1.),w)
    limits=[(starts[a],ends.get(b,1.)) for a,b in nodes[1:-1]]
    return left,right,axes,limits


def extend(nodes,z,r):
    """Folds running the full height. Trim each fan tip to zero width by
    moving just its support line at the narrow end. Widths depend only on
    adjacent panels, hence three perturbations suffice for a Newton step.
    """
    dirs=[]
    for (a,b),(c,d) in zip(nodes,nodes[1:]):
        dirs.append(unit(add(sub(c,a),sub(d,b))))
    normals=[cross(u,z) for u in dirs]
    rows=[0 if a==c else 1 for (a,b),(c,d) in zip(nodes,nodes[1:])]
    count=len(rows)-2
    def evaluate(s):
        widths=[]
        adjusted=[nodes[0]]
        for i,((a,b),v,w) in enumerate(zip(nodes[1:-1],dirs,dirs[1:])):
            den=dot(v,normals[i+1])
            if abs(den)<1.e-6:
                raise ValueError('Dilim açısı çok küçük.')
            def move(pt,j):
                m=s[i] if rows[i]==j else 0.
                n=s[i+1] if rows[i+1]==j else 0.
                return add(pt,mul(sub(mul(v,n),mul(w,m)),1/den))
            adjusted.append((move(a,0),move(b,1)))
        adjusted.append(nodes[-1])
        L,R,axes=tangents(adjusted,z,r)
        for i in range(1,count+1):
            j=rows[i]
            widths.append(dot(sub(R[i][j],L[i][j]),dirs[i]))
        return widths,(L,R,axes)
    offsets=[0.]*(count+2)
    # Fit the arc end with the rectangular corners still sharp. Freeze
    # those supports before moving the clustered legs at the other end.
    for end in (1,0):
        selected=[rows[i+1]==end for i in range(count)]
        for _ in range(12):
            gaps,model=evaluate(offsets)
            if max((abs(d) for d,keep in zip(gaps,selected) if keep),default=0.)<1.e-8:
                break
            eps=1.e-5
            diffs=[]
            for group in range(3):
                trial=offsets.copy()
                for i in range(group,count,3):
                    if selected[i]:
                        trial[i+1]+=eps
                diffs.append([(b-a)/eps for a,b in zip(gaps,evaluate(trial)[0])])
            diag=[diffs[i%3][i] if selected[i] else 1. for i in range(count)]
            above=[diffs[(i+1)%3][i] if selected[i] else 0. for i in range(count)]
            gaps=[d if keep else 0. for d,keep in zip(gaps,selected)]
            for i in range(1,count):
                if selected[i] and selected[i-1]:
                    m=diffs[(i-1)%3][i]/diag[i-1]
                    diag[i]-=m*above[i-1]
                    gaps[i]-=m*gaps[i-1]
            for i in reversed(range(count)):
                gaps[i]=(gaps[i]-(above[i]*gaps[i+1] if i<count-1 else 0.))/diag[i]
                offsets[i+1]-=gaps[i]
        else:
            raise ValueError('Köşedeki çizgiler kesişmedi. Dilim sayısını düşürün.')
    return model


def cylinder(axis,r,z,a,b):
    o,d,x,angle=axis
    frame=gp_Ax3(gp_Pnt(*o),gp_Dir(*d),gp_Dir(*x))
    h=dot(sub(b,a),z)
    pad=(h+3*r)/dot(z,d)
    face=BRepBuilderAPI_MakeFace(gp_Cylinder(frame,r),0.,angle,-pad,2*pad).Face()
    y=unit(cross(z,x))
    u=mul(cross(y,z),3*pad)
    v=mul(y,3*pad)
    slab=k.extrude(panel([add(a,p) for p in (add(u,v),sub(v,u),mul(add(u,v),-1.),sub(u,v))]),z,h)
    cut=BRepAlgoAPI_Common(face,slab)
    if not cut.IsDone() or len(k.faces(cut.Shape()))!=1:
        raise ValueError('Köşedeki büküm uçları kesilemedi.')
    return k.faces(cut.Shape())[0]


def at(pair,s):
    a,b=pair
    return add(a,mul(sub(b,a),s))


def skin(nodes,z,r,trim):
    if trim:
        left,right,axes,limits=converge(nodes,z,r)
    else:
        left,right,axes=extend(nodes,z,r)
        limits=[(0.,1.)]*len(axes)
    walls=[]
    for i,(axis,(s,e)) in enumerate(zip(axes,limits)):
        if e-s<1.e-6:
            raise ValueError('Yarıçap çok büyük veya dilimler çok küçük.')
        walls.append(cylinder(axis,r,z,at(right[i],s),at(right[i],e)))
    for i,((a,b),(c,d)) in enumerate(zip(nodes,nodes[1:])):
        u,v=left[i],right[i]
        l,h=limits[i-1] if i else (0.,1.)
        m,n=limits[i] if i<len(limits) else (0.,1.)
        if a==c:
            points=[at(u,l),at(v,m),at(v,n),v[1],u[1],at(u,h)]
        else:
            points=[u[0],v[0],at(v,m),at(v,n),at(u,h),at(u,l)]
            if not i:
                points[4]=at(u,n)
            if i==len(axes):
                points[3]=at(v,h)
        clean=[pt for j,pt in enumerate(points) if math.dist(pt,points[j-1])>1.e-6]
        walls.append(panel(clean))
    return surfaces.stitch(walls,1.e-6,False)


def hybrid(s1,s2,t,p,size,factor):
    r=size('radius')+{'İç':0.,'Orta':t/2,'Dış':t}[p['side']]
    data=profiles(s1,s2,p,size,r)
    if data is None:
        return
    nodes,z=data
    base=skin(nodes,z,r,p.get('converge',True))
    body=validate(surfaces.thicken(base,t,{'İç':'out','Orta':'both','Dış':'in'}[p['side']]))
    flat=sm.unfold(body,factor,thickness=t)
    if flat.left_out or len(flat.bends)!=len(nodes)-2:
        raise ValueError('Geçişin tüm panelleri açılamadı.')
    return body
