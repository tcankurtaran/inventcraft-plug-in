"""A 90° flange pair with separate folded and developed corner representations."""
import math
from inventcraft.core import kernel as k,sheetmetal as sm
from .geometry import add,sub,mul,dot,length,panel,validate,straight,precise_volume


def pair(shape,edges,t,r,h,gap,flip,factor):
    if len(edges)!=2 or not all(map(straight,edges)):
        raise ValueError('Komşu iki düz kenar seçin.')
    meeting=sm._shared_corners(edges)
    if len(meeting)!=1:
        raise ValueError('Kenarlar bir uçta birleşmeli.')
    _,_,o,u,v=meeting[0]
    if abs(dot(u,v))>1e-7:
        raise ValueError('Bu işlemin iki kenarı dik olmalı.')
    _,_,n,out=sm._sheet_edge(shape,edges[0],t,False)
    _,_,n2,out2=sm._sheet_edge(shape,edges[1],t,False)
    if dot(n,n2)<.999999 or dot(v,out)>-.999999 or dot(u,out2)>-.999999:
        raise ValueError('Aynı sac yüzünün iki dış kenarını seçin.')
    if flip:
        o,n=sub(o,mul(n,t)),mul(n,-1)
    a,b=[length(sub(*k.edge_ends(e))) for e in edges]
    back=t+r
    wall=t+gap/math.sqrt(2)
    ba=(r+factor*t)*math.pi/2
    if min(a,b,h)<=back or wall>back+1e-6:
        raise ValueError('Köşe için yetersiz kenar boyu veya çok büyük aralık.')
    return o,u,v,n,a,b,back,wall,ba


def block(o,u,v,n,x,y,w,d,t):
    start=add(o,add(mul(u,x),mul(v,y)))
    end=add(start,mul(u,w))
    return k.extrude(panel([start,end,add(end,mul(v,d)),add(start,mul(v,d))]),mul(n,-1),t)


def tapered_blade(frame,wall,theta,dist):
    """End of an angular sector. The edge follows the inner radius at constant gap."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from .geometry import polygon
    maker=BRepOffsetAPI_ThruSections(True,False,1e-8)
    r,t=frame['r'],frame['t']
    for i in range(25):
        alpha=theta+(math.pi/2-theta)*i/24
        edge=dist+r*(1-math.sin(alpha))
        maker.AddWire(polygon([sm._bend_point(frame,x,alpha,rho)
                        for rho,x in [(r/2,wall-1),(r+t+1,wall-1),(r+t+1,edge),(r/2,edge)]]))
    maker.CheckCompatibility(False)
    maker.Build()
    if not maker.IsDone():
        raise ValueError('Köşe bitişi üretilemedi.')
    blade=maker.Shape()
    return blade.Reversed() if precise_volume(blade)<0 else blade


def edge_strip(points,arc):
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.TColgp import TColgp_HArray1OfPnt
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire
    wire=BRepBuilderAPI_MakeWire()
    for a,b in zip(points,points[1:]):
        wire.Add(BRepBuilderAPI_MakeEdge(k.pnt(a),k.pnt(b)).Edge())
    pts=TColgp_HArray1OfPnt(1,len(arc))
    for i,p in enumerate(arc,1):
        pts.SetValue(i,k.pnt(p))
    spline=GeomAPI_Interpolate(pts,False,1e-8)
    spline.Perform()
    if not spline.IsDone():
        raise ValueError('Köşe çizgisi oluşturulamadı.')
    wire.Add(BRepBuilderAPI_MakeEdge(spline.Curve()).Edge())
    return k.face_from_wire(wire.Wire())


def weld_trim(body,o,u,v,n,t,back,wall):
    tip=add(o,mul(add(u,v),back))
    step=wall-t
    notch=panel([tip,add(tip,mul(u,step)),add(tip,mul(v,step))])
    return k.boolean(body,k.extrude(notch,mul(n,-1),t),'cut')


def flat_blank(shape,geom,t,h,kind,diameter,centre):
    o,u,v,n,a,b,back,wall,ba=geom
    # Trim only the selected strips. Other geometry on the blank remains intact.
    def pos(x,y):
        return add(o,add(mul(u,x),mul(v,y)))
    height=ba+h-back
    tip=back-height
    x0=back-ba
    outlines=[]
    bends=[]
    for i,(along,toward,span) in enumerate(((u,v,a),(v,u,b))):
        trim=block(o,along,toward,n,0,0,span,back,t)
        shape=k.boolean(shape,trim,'cut')
        if kind in ('Yay kaynağı','Kesişim ucu'):
            def at(x,y):
                return add(o,add(mul(along,x),mul(toward,y)))
            r=back-t
            straight=[at(wall,x0),at(wall,tip),at(span,tip),at(span,back),at(wall+r,back)]
            rounding=[at(wall+r*(1-math.sin(math.pi*i/128)),back-ba*i/64) for i in range(65)]
            outlines.append(k.extrude(edge_strip(straight,rounding),mul(n,-1),t))
            axis=add(o,mul(toward,back-ba/2))
            bends.append((axis,add(axis,mul(along,span))))
            continue
        if kind=='Büküme kadar':
            points=[(wall,tip),(span,tip),(span,back),(back,back),(back,x0),(wall,x0)]
        elif kind=='Doğrusal kaynak':
            points=[(wall,tip),(span,tip),(span,back),(back,back),(wall,x0)]
        else:
            points=[(wall,tip),(span,tip),(span,back),(wall,back)]
        face=panel([add(o,add(mul(along,x),mul(toward,y))) for x,y in points])
        outlines.append(k.extrude(face,mul(n,-1),t))
        axis=add(o,mul(toward,back-ba/2))
        bends.append((axis,add(axis,mul(along,span))))
    if kind=='Yay kaynağı':
        shape=weld_trim(shape,o,u,v,n,t,back,wall)
    blank=k.fuse_all([shape]+outlines)
    if kind in ('Kare','Yuvarlak','Teğet yuvarlak'):
        radius=diameter/2
        if kind=='Teğet yuvarlak':
            if centre<=tip:
                raise ValueError('Teğet yuvarlağın çapı çok büyük.')
            blank=k.boolean(blank,block(o,u,v,n,centre,centre,radius,radius,t),'join')
        if kind=='Kare':
            end=centre-radius
            if centre+radius>back and end>x0 and radius>=pivot_distance(ba,back-wall):
                # A short curved section remains in the bend. Keep the full
                # transition in the flat. At this scale 48 chords suffice.
                rn=ba*2/math.pi
                r=back-t
                for p,q in ((u,v),(v,u)):
                    pts=[(wall-1,x0),(wall,x0)]
                    for j in range(1,49):
                        y=x0+(end-x0)*j/48
                        pts.append((wall+r*(1-math.cos((y-x0)/rn)),y))
                    pts.append((wall-1,end))
                    contour=panel([add(o,add(mul(p,x),mul(q,y))) for x,y in pts])
                    blank=k.boolean(blank,k.extrude(contour,mul(n,-1),t),'cut')
            hole=block(o,u,v,n,centre-radius,centre-radius,diameter,diameter,t)
        else:
            hole=k.cylinder(radius,t,pos(centre,centre),mul(n,-1))
        blank=k.boolean(blank,hole,'cut')
    return validate(k.unify_h(blank)[0]),bends


def folded(shape,edges,geom,t,r,h,gap,flip,factor,kind,size,c):
    o,u,v,n,a,b,back,wall,ba=geom
    base=sm.flanges(shape,edges,t,r,90,h,flip,sm.INSIDE,gap,'meet','trim',size,factor)
    if kind=='Büküme kadar':
        return validate(base)
    if kind=='Kare':
        reach=c+size/2
        rise=back+size/2+(back-c)-ba
        if reach>=min(a,b) or rise>=h:
            raise ValueError('Kare kesit duvar sınırını aşıyor.')
        if reach<back-1e-6 or size<(ba**2+(back-wall)**2)/(ba+back-wall):
            return validate(base)
        tool=block(add(o,mul(n,max(rise,back)-t)),u,v,n,-1,-1,reach+1,reach+1,max(rise,back))
        body=k.boolean(base,tool,'cut')
        if rise<back-1e-6:
            frames=sm._corner_frames(shape,edges,t,r,90,flip,sm.INSIDE,factor)
            for f in frames:
                band=sm._bend_piece(f,wall,reach)
                upto=(back-c+size/2)/f['rn']
                slab=sm._loft(f,[wall-1,reach+1],lambda x:upto)
                band=k.boolean(band,slab,'cut')
                clip=tapered_blade(f,wall,upto,wall)
                band=k.boolean(band,clip,'cut')
                body=k.boolean(body,band,'join')
        return validate(k.unify_h(body)[0])
    frames=sm._corner_frames(shape,edges,t,r,90,flip,sm.INSIDE,factor)
    if kind in ('Yay kaynağı','Kesişim ucu'):
        for along,toward,span in ((u,v,a),(v,u,b)):
            shape=k.boolean(shape,block(o,along,toward,n,0,0,span,back,t),'cut')
        if kind=='Yay kaynağı':
            shape=weld_trim(shape,o,u,v,n,t,back,wall)
        parts=[shape]
        for frame,span in zip(frames,(a,b)):
            wedge=sm._bend_piece(frame,wall,span)
            parts.append(k.boolean(wedge,tapered_blade(frame,wall,0,wall),'cut'))
            foot=add(frame['c'],mul(frame['s'],r))
            parts.append(block(foot,frame['dd'],n,mul(frame['s'],-1),wall,0,span-wall,h-back,t))
        return validate(k.unify_h(k.fuse_all(parts))[0])
    if kind=='Yuvarlak':
        # Below the minimum diameter Inventor leaves the folded bend trimmed.
        if size/2<math.sqrt(2)*(back-c)-1e-6:
            return validate(base)
        return rounded(shape,frames,geom,h,size,c,t)
    # The same linearly closing folded seam has several distinct flat treatments.
    for f in frames:
        if back-wall<=1e-6:
            continue
        extra=sm._bend_piece(f,wall,back)
        xs=[wall+(back-wall)*i/20 for i in range(21)]
        tool=sm._loft(f,xs,lambda x:math.pi/2*(back-x)/(back-wall))
        if tool is None:
            raise ValueError('Köşe eğrisi kurulamadı.')
        extra=k.boolean(extra,tool,'cut')
        base=k.boolean(base,extra,'join')
    return validate(k.unify_h(base)[0])


def rounded(shape,frames,geom,h,size,c,t):
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from .geometry import polygon
    o,u,v,n,a,b,back,wall,ba=geom
    radius=size/2
    off=back-c
    if min(a,b)<=c+radius or off<=0 or off>=ba or min(radius-off,radius+off-ba)<1e-6:
        raise ValueError('Daire tüm büküm aralığına ulaşmalı.')
    for along,toward,span in ((u,v,a),(v,u,b)):
        shape=k.boolean(shape,block(o,along,toward,n,0,0,span,back,t),'cut')
    centre=add(o,mul(add(u,v),c))
    base=k.boolean(shape,k.cylinder(radius,t,centre,mul(n,-1)),'cut')
    parts=[base]
    for f,span in zip(frames,(a,b)):
        rn=f['rn']
        # Sweep a cutting face on radial sections at constant neutral arc length.
        # Treat the two straight panels independently to keep their walls cylindrical.
        def at(s,rho,x):
            return sm._bend_point(f,x,s/rn,rho)
        maker=BRepOffsetAPI_ThruSections(True,False,1e-8)
        for i in range(41):
            s=.5*ba*(1-math.cos(math.pi*i/40))
            x=c+math.sqrt(max(0,radius**2-(s-off)**2))
            if x<wall-1e-5:
                raise ValueError('Daire duvar kenarına ulaşmıyor.')
            maker.AddWire(polygon([at(s,rho,p) for rho,p in
                            [(f['r']/2,-1),(back+1,-1),(back+1,x),(f['r']/2,x)]]))
        maker.CheckCompatibility(False)
        maker.Build()
        if not maker.IsDone():
            raise ValueError('Kesitler birleştirilemedi.')
        wedge=sm._bend_piece(f,wall,span)
        blade=maker.Shape()
        if precise_volume(blade)<0:
            blade=blade.Reversed()
        parts.append(validate(k.boolean(wedge,blade,'cut')))
        foot=add(f['c'],mul(f['s'],f['r']))
        side=block(foot,f['dd'],n,mul(f['s'],-1),wall,0,span-wall,h-back,t)
        start=add(add(foot,mul(f['dd'],c)),mul(n,off-ba))
        parts.append(validate(k.boolean(side,k.cylinder(radius,t,start,f['s']),'cut')))
    return validate(k.unify_h(k.fuse_all(parts))[0])


def pivot_distance(allowance,clearance):
    return (allowance**2+clearance**2)/(2*(allowance+clearance))


def vertex_offset(allowance,clearance,diameter):
    # Three regimes measured in 2017. At the intermediate position the
    # distances to (0,0) and (allowance,clearance) are equal on the bisector.
    pivot=pivot_distance(allowance,clearance)
    if diameter>=allowance*math.sqrt(2):
        return allowance/2
    if diameter>=2*pivot:
        return pivot
    return diameter/(2*math.sqrt(2))


def apply(ctx,item,t,edges,size):
    shape=ctx.require_shape(item.name)
    if len(ctx.live)!=1:
        raise ValueError('Tek sac gövde seçin.')
    p=item.settings
    r,h,gap,diameter=size('radius'),size('height'),size('gap'),size('size')
    kind,flip=p['style'],p['flip']
    from .tables import corner_factor
    factor=corner_factor(p,t,r,ctx.k_factor)
    geom=pair(shape,edges,t,r,h,gap,flip,factor)
    back,wall,ba=geom[-3:]
    c=back-ba/2
    if kind=='Teğet yuvarlak':
        c=wall-diameter/2
    elif p['location']=='Köşe noktası' and kind in ('Kare','Yuvarlak'):
        c=back-vertex_offset(ba,back-wall,diameter)
    elif p['location']=='Özel' and kind in ('Kare','Yuvarlak'):
        c=size('offset',True)
    if p.get('_flat'):
        result,bends=flat_blank(shape,geom,t,h,kind,diameter,c)
        ctx.curves[item.id]=[dict(kind='bend_mark',start=a,end=b) for a,b in bends]
    else:
        result=folded(shape,edges,geom,t,r,h,gap,flip,factor,kind,diameter,c)
        from .pairing import record
        record(ctx,item.id,shape,result,geom,t,h,kind,diameter,c)
        ctx.curves[item.id][0]['table']=p.get('table')
    ctx.live[0].shape=result
    ctx.live[0].tags=None
