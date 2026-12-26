"""Revolved contours and two-profile transitions. Arc angles in degrees."""
import math
from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2, gp_Circ
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
from OCP.TopoDS import TopoDS
from inventcraft.core import sheetmetal as sm, kernel as k, surfaces, features as F
from .geometry import (add,sub,mul,dot,cross,length,unit,polygon,panel,plane,
                       validate,precise_volume,straight)


def radial(point,o,axis):
    return sub(sub(point,o),mul(axis,dot(sub(point,o),axis)))


def side_offset(placement,t):
    return {'İç':0.,'Orta':-.5*t,'Dış':-t}[placement]


def arc_face(lo,hi,angle):
    w=BRepBuilderAPI_MakeWire()
    def arc(r):
        return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(),gp_Dir(0,0,1)),r),0.,angle).Edge()
    def point(r,a):
        return gp_Pnt(r*math.cos(a),r*math.sin(a),0)
    w.Add(arc(hi))
    w.Add(BRepBuilderAPI_MakeEdge(point(hi,angle),point(lo,angle)).Edge())
    w.Add(TopoDS.Edge_s(arc(lo).Reversed()))
    w.Add(BRepBuilderAPI_MakeEdge(point(lo,0.),point(hi,0.)).Edge())
    return BRepBuilderAPI_MakeFace(w.Wire()).Face()


def sector(data,t):
    if data['closed']:
        raise ValueError('Kapalı gövdeye önce rulo yarığı açın.')
    r1,r2=data['radii']
    s=data['slant']
    angle=math.radians(data['angle'])
    slope=abs(r2-r1)/s
    if slope<1e-8:
        width=data['neutral']*angle
        face=panel([(0,0,0),(width,0,0),(width,s,0),(0,s,0)])
    else:
        if not 0<slope<1:
            raise ValueError('Geliştirilebilir bir koni gerekli.')
        lo,hi=sorted([r1/slope,r2/slope])
        face=arc_face(lo,hi,angle*slope)
    return validate(k.extrude(face,(0,0,-1),t))


def line_profile(o,axis,a,b,t,side,factor,angle):
    # Both ends of the wall are normal to the slanted generator.
    ur=unit(radial(a,o,axis))
    u=unit(sub(b,a))
    normal=unit(sub(ur,mul(u,dot(u,ur))))
    offset=side_offset(side,t)
    near=[add(p,mul(normal,offset)) for p in (a,b)]
    far=[add(p,mul(normal,t)) for p in near]
    if min(dot(radial(p,o,axis),ur) for p in near+far)<=1e-6:
        raise ValueError('Kontur veya kalınlık dönme eksenini kesiyor.')
    neutral=[add(p,mul(normal,t*factor)) for p in near]
    r=[length(radial(p,o,axis)) for p in neutral]
    profile=panel([near[0],near[1],far[1],far[0]])
    data=dict(kind='line',id=1,a=neutral[0],b=neutral[1],origin=o,axis=axis,radii=r,
              neutral=sum(r)/2,slant=length(sub(a,b)),angle=angle,closed=angle>=360-1e-7,
              thickness=t,outer=normal,factor=factor)
    return profile,data


def spin(profile,origin,axis,angle,way):
    start={'İleri':0.,'Geri':-angle,'Simetrik':-angle/2}[way]
    if start:
        profile=k.rotate(profile,origin,axis,start)
    return validate(k.revolve(profile,origin,axis,angle))


def section_info(sk,p,t,size,factor):
    axes=[e for e in sk.entities.values() if e.construction and e.kind=='line']
    if not 1<=len(axes)<=2:
        raise ValueError('Aynı eskizde bir yardımcı eksen, isteğe bağlı nötr çizgi ve bir açık profil bulunmalı.')
    if p.get('swap_axis'):
        if len(axes)!=2:
            raise ValueError('İkinci dönme ekseni bulunamadı.')
        axes.reverse()
    a,b=[sk.points[i] for i in axes[0].points[:2]]
    origin=sk.plane.to_3d(a.x,a.y)
    axis=unit(sub(sk.plane.to_3d(b.x,b.y),origin))
    angle=size('angle')
    if angle>360:
        raise ValueError('Rulo açısı en çok 360° olabilir.')
    wire=k.open_chain_wire(sk)
    if wire is None:
        raise ValueError('Açık profil gerekli.')
    chain=k.edges(wire)
    if len(chain)!=sum(not e.construction for e in sk.entities.values()):
        raise ValueError('Tek bir açık profil çizin.')
    if len(chain)==1 and straight(chain[0]):
        x,y=k.edge_ends(chain[0])
        profile,info=line_profile(origin,axis,x,y,t,p['side'],
                                   factor if p['method']=='K faktörü' else .5,angle)
    else:
        if angle>=360:
            raise ValueError('Kapalı rulo için yalnız tek doğru destekleniyor.')
        if all(map(straight,chain)) and (p['side']!='Orta' or p.get('middle_bends')):
            pts=F._path_points(sk)
            if p['side']=='Orta':
                # Half-thickness setbacks on both inside and outside turns.
                r=size('radius')
                start,first,n,normal,steps=sm.contour_steps(pts,0.,r+t/2)
                start=add(start,mul(n,t/2))
                steps=[(step[0],step[1],r) if step[0]=='bend' else step for step in steps]
            else:
                start,first,n,normal,steps=sm.contour_steps(pts,t,size('radius'),p['side']=='Dış')
            strip=k.fuse_all(sm._walk(start,add(start,normal),n,first,t,steps))
            cap=[f for f in k.faces(k.unify_h(strip)[0]) if plane(f) and
                 dot(k.face_normal(f),normal)<-.999999]
            if len(cap)!=1:
                raise ValueError('Kontur kesiti oluşturulamadı.')
            profile=cap[0]
        else:
            profile=k.thin_open(wire,t,{'İç':'one','Dış':'other','Orta':'middle'}[p['side']])
        if not k.sound(profile):
            raise ValueError('Geçersiz profil kalınlığı.')
        r=length(radial(k.shape_centre(profile),origin,axis))
        info=dict(kind='line',id=1,a=origin,b=add(origin,axis),origin=origin,axis=axis,
                  angle=angle,basis=unit(radial(k.shape_centre(profile),origin,axis)),neutral=r,section=True,closed=False,thickness=t)
    if p['method'] in ('Nötr yarıçap','Açılmış boy','Özel silindir'):
        if 'radii' in info and abs(info['radii'][0]-info['radii'][1])>1e-7:
            raise ValueError('Koni açınımı için merkez veya K faktörünü kullanın.')
        if p['method']=='Özel silindir':
            if len(axes)!=2:
                raise ValueError('Özel silindir için eksene paralel ikinci yardımcı doğru gerekli.')
            c,d=[sk.plane.to_3d(sk.points[i].x,sk.points[i].y) for i in axes[1].points[:2]]
            if length(cross(axis,unit(sub(d,c))))>1.e-7:
                raise ValueError('Nötr doğru ve dönme ekseni paralel olmalı.')
            radius=length(radial(c,origin,axis))
            if radius<=1.e-6:
                raise ValueError('Nötr doğru dönme ekseniyle çakışıyor.')
            info['neutral']=radius
        else:
            info['neutral']=size('custom')/(math.radians(angle) if p['method']=='Açılmış boy' else 1)
    info['developed']=math.radians(angle)*info['neutral']
    info['start_angle']={'İleri':0.,'Geri':-angle,'Simetrik':-angle/2}[p['way']]
    return profile,info


def roll(sk,p,t,size,factor):
    profile,info=section_info(sk,p,t,size,factor)
    return spin(profile,info['origin'],info['axis'],info['angle'],p['way']),info


def circle(sk):
    drawn=[e for e in sk.entities.values() if not e.construction]
    if len(drawn)!=1 or drawn[0].kind!='circle':
        return None
    c=drawn[0]
    pt=sk.points[c.points[0]]
    return sk.plane.to_3d(pt.x,pt.y),c.radius


def coaxial(s1,s2):
    a,b=circle(s1),circle(s2)
    if not a or not b:
        return None
    o,r=a
    end,r2=b
    z=unit(sub(end,o))
    if min(abs(dot(z,s.plane.normal)) for s in (s1,s2))<1-1e-8:
        return None
    x=s1.plane.xdir
    return o,end,z,x,r,r2


def faceted(params,t,size,placement):
    o,end,z,x,r,r2=params
    y=cross(z,x)
    count=size('count')
    n=int(count)
    if not 3<=n<=128 or n!=count:
        raise ValueError('Dilim sayısı 3 ile 128 arasında bir tam sayı olmalı.')
    # Circumradius of each virtual polygon. The gap is cut in a flat panel.
    da=2*math.pi/n
    extra=(side_offset(placement,t)+t)*math.hypot(1.,(r2-r)*math.cos(da/2)/length(sub(end,o)))
    def polygon_at(c,r):
        radius=r+extra/math.cos(da/2)
        return [add(c,mul(add(mul(x,math.cos(a)),mul(y,math.sin(a))),radius))
                for a in [(i-.5)*da for i in range(n)]]
    lower,upper=polygon_at(o,r),polygon_at(end,r2)
    panels=[panel([lower[i-1],lower[i],upper[i],upper[i-1]]) for i in range(n)]
    whole=validate(surfaces.stitch(panels+[panel(lower[::-1]),panel(upper)],1e-6))
    ridges=[e for e in k.edges(whole) if abs(dot(sub(*k.edge_ends(e)),z))>1e-5]
    if len(ridges)!=n:
        raise ValueError('Geçiş dilimleri eşleştirilemedi.')
    whole=k.fillet(whole,ridges,size('radius')+t)
    caps=[f for f in k.faces(whole) if plane(f) and abs(dot(z,k.face_normal(f)))>1-1e-8]
    if len(caps)!=2:
        raise ValueError('İki uç yüzü de gerekli.')
    tube=validate(k.shell(whole,caps,t))
    gap=size('gap',True)
    if gap<0:
        raise ValueError('Negatif yarık.')
    if gap>0:
        if gap>=2*min(r,r2)*math.sin(da/2)-2*math.tan(da/2)*(size('radius')+t):
            raise ValueError('Yarık düz panelden geniş.')
        a,b=sub(o,mul(z,2*t)),add(end,mul(z,2*t))
        h=mul(y,gap/2)
        cut=k.extrude(panel([sub(a,h),sub(b,h),add(b,h),add(a,h)]),x,max(r,r2)*2+4*t)
        tube=validate(k.boolean(tube,cut,'cut'))
    return tube


def loft(s1,s2,p,t,size,factor):
    from . import facets
    params=coaxial(s1,s2)
    sweep=None
    if not params:
        arcs=facets.aligned(s1,s2,p['output']=='Abkant')
        if arcs:
            params,sweep=arcs
    if p['output']=='Abkant':
        shifted=False
        if not params:
            params=facets.displaced(s1,s2)
            shifted=bool(params)
        if not params:
            duct=facets.ruled(s1,s2,t,p,size,factor)
            if duct is not None:
                return duct,None
            from .duct import hybrid
            mixed=hybrid(s1,s2,t,p,size,factor)
            if mixed is not None:
                return mixed,None
            return facets.adapter(s1,s2,t,p,size,factor),None
        if sweep:
            return facets.circular(params,sweep,t,p,size),None
        if shifted or p['control']!='Sayı':
            gap=size('gap',True)
            if gap<0 or gap>=2*min(params[-2:]):
                raise ValueError('Yarık ölçüsü geçersiz.')
            sweep=2*math.pi-2*math.asin(gap/(2*min(params[-2:])))
            return facets.circular(params,sweep,t,p,size),None
        return faceted(params,t,size,p['side']),None
    gap=size('gap',True)
    if gap<0:
        raise ValueError('Negatif yarık.')
    if params:
        origin,end,axis,x,r1,r2=params
        a,b=add(origin,mul(x,r1)),add(end,mul(x,r2))
        profile,info=line_profile(origin,axis,a,b,t,p['side'],factor,360)
        if sweep:
            info.update(angle=math.degrees(sweep),closed=False)
        elif gap>0:
            if gap>=2*min(info['radii']):
                raise ValueError('Yarık çok geniş.')
            info['angle']=360-math.degrees(2*math.asin(gap/(2*min(info['radii']))))
            info['closed']=False
        return spin(profile,origin,axis,info['angle'],'İleri'),info
    if gap:
        raise ValueError('Serbest geçişte aralığı sıfır yapın. Açık profillerde boşluğu eskizden belirleyin.')
    profiles=[]
    for sk in (s1,s2):
        wires=k.sketch_wires(sk)
        wire=wires[0] if len(wires)==1 else k.open_chain_wire(sk)
        if wire is None or len(k.edges(wire))!=sum(not e.construction for e in sk.entities.values()):
            raise ValueError('Her eskizde bir profil kullanın.')
        profiles.append(wire)
    shell=k.loft(profiles,solid=False,ruled=True)
    return validate(surfaces.thicken(shell,t,{'İç':'out','Orta':'both','Dış':'in'}[p['side']])),None


def unroll(ctx,item,t,size):
    entries=ctx.curves.get(item.sources[0])
    if not entries or len(ctx.live)!=1:
        raise ValueError('Tek bir rulo gövdesi gerekli. Abkant için standart Açınım komutunu kullanın.')
    m=dict(entries[0])
    if abs(precise_volume(ctx.shape)-m['volume'])>1e-4:
        raise ValueError('Rulo sonradan değişmiş. İşlem sırasını kontrol edin.')
    if item.kind=='roll_rip':
        if not m['closed']:
            raise ValueError('Rulo zaten açık.')
        gap=size('gap')
        r=min(m['radii'])
        if gap>=2*r:
            raise ValueError('Aralık küçük çaptan küçük olmalı.')
        deg=math.degrees(2*math.asin(gap/(2*r)))
        start=size('azimuth',True)
        n=unit(radial(m['a'],m['origin'],m['axis']))
        z=m['axis']
        reach=length(sub(*[k.bounding_box(ctx.shape)[i:i+3] for i in (0,3)]))*2
        o=mul(add(m['a'],m['b']),.5)
        o=sub(o,radial(o,m['origin'],z))
        x,y=add(o,mul(z,reach)),sub(o,mul(z,reach))
        tool=k.revolve(panel([x,y,add(y,mul(n,reach)),add(x,mul(n,reach))]),o,z,deg)
        result=validate(k.boolean(ctx.shape,k.rotate(tool,o,z,start-deg/2),'cut'))
        m.update(angle=360-deg,developed=math.radians(360-deg)*m['neutral'],closed=False,volume=precise_volume(result),start_angle=start+deg/2)
        ctx.curves[item.id]=[m]
    elif m.get('section'):
        # Extrude the actual start section over the neutral-cylinder development.
        origin=m['origin']
        axis=m['axis']
        planar=[f for f in k.faces(ctx.shape) if plane(f) and
                abs(dot(k.face_normal(f),axis))<1e-7 and
                abs(dot(sub(k.shape_centre(f),origin),k.face_normal(f)))<1e-6]
        if len(planar)!=2:
            raise ValueError('Rulo başlangıç kesiti ayırt edilemedi.')
        a=math.radians(m['start_angle'])
        ref=m['basis']
        direction=add(mul(ref,math.cos(a)),mul(cross(axis,ref),math.sin(a)))
        start=max(planar,key=lambda f:dot(direction,unit(radial(k.shape_centre(f),origin,axis))))
        m.update(radial=direction,tangent=k.face_normal(start),profile_open=True)
        result=validate(k.extrude(start,m['tangent'],math.radians(m['angle'])*m['neutral']))
        ctx.curves[item.id]=[m]
    else:
        result=sector(m,t)
        if abs(m['radii'][0]-m['radii'][1])<1e-6:
            m['cylinder']=True
        else:
            m['cone']=True
        ctx.curves[item.id]=[m]
    ctx.live[0].shape=result
    ctx.live[0].tags=None


def reprofile(shape,m):
    from inventcraft.core import warp
    from inventcraft.core.sketch import SketchPlane
    z,radial_axis,d=m['axis'],m['radial'],m['tangent']
    r=m['neutral']
    move=warp.Bend(add(m['origin'],mul(radial_axis,r)),z,d,mul(radial_axis,-1),
                   r,math.radians(m['angle']))
    result=warp.carry(shape,move)[0]
    result=k.mirror(result,SketchPlane(m['origin'],d,z))
    return validate(result if k.sound(result) else k.heal(result))


def reroll(shape,m):
    from inventcraft.core import warp
    from OCP.gp import gp_Ax3, gp_Trsf, gp_Ax1
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    z=m['axis']
    low=min((m['a'],m['b']),key=lambda pt:dot(pt,z))
    n=unit(radial(low,m['origin'],z))
    r=m['neutral']
    outer=m['radii'][0]+(1-m['factor'])*m['thickness']
    start=(0,0,r-outer)
    curved=warp.carry(shape,warp.Bend(start,(0,1,0),(1,0,0),(0,0,-1),r,math.radians(m['angle'])))[0]
    a=add(low,mul(n,outer-m['radii'][0]))
    tr=gp_Trsf()
    tr.SetTransformation(gp_Ax3(gp_Pnt(*a),gp_Dir(*n),gp_Dir(*cross(z,n))))
    part=BRepBuilderAPI_Transform(curved,tr.Inverted(),True).Shape()
    if m.get('start_angle'):
        part=k.rotate(part,m['origin'],z,m['start_angle'])
    return validate(part if k.sound(part) else k.heal(part))


def apply(ctx,item,t,size):
    if item.kind in ('roll_flat','roll_rip'):
        return unroll(ctx,item,t,size)
    p=item.settings
    if item.kind=='roll':
        body,info=roll(ctx.sketches[item.sources[0]],p,t,size,ctx.k_factor)
    else:
        s1,s2=[ctx.sketches[i] for i in item.sources]
        body,info=loft(s1,s2,p,t,size,ctx.k_factor)
    if ctx.shape is not None and not p['new_body']:
        raise ValueError('Mevcut malzeme var. Ayrı gövdeyi etkinleştirin.')
    ctx.apply(body,F.NEW_BODY,item.id)
    if info:
        info['volume']=precise_volume(body)
        ctx.curves[item.id]=[info]
