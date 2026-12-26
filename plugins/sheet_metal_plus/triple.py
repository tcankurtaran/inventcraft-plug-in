"""Two return flanges across an L bend. The 3-bend relief belongs to the blank."""
import math
from inventcraft.core import kernel as k,sheetmetal as sm,warp
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from .geometry import add,sub,mul,dot,unit,length,plane,panel,validate,precise_volume
from .forming import world_frame


def describe(shape,edges,t,flip,r,h,gap,factor):
    if len(edges)!=2:
        raise ValueError('Mevcut 90° bükümün aynı ucundaki iki düz kenarı seçin.')
    (a,b,n,out),(c,d,m,other)=[sm._sheet_edge(shape,e,t,flip) for e in edges]
    if dot(out,other)<.999999:
        raise ValueError('Seçilen kenarlar aynı kesit düzleminde olmalı.')
    a,b,c,d=min(((i,j,p,q) for i,j in [(a,b),(b,a)] for p,q in [(c,d),(d,c)]),
                key=lambda row:length(sub(row[0],row[2])))
    u,v=unit(sub(b,a)),unit(sub(d,c))
    inward=dot(n,v)>0
    sign=1 if inward else -1
    if abs(dot(u,v))>1.e-6 or dot(n,v)*sign<.999999 or dot(m,u)*sign<.999999:
        raise ValueError('İç veya dış iki kenarı birlikte seçin.')
    distance=r if inward else r+t
    if length(sub(sub(c,a),mul(sub(v,u),distance)))>.00001:
        raise ValueError('İlk büküm ve dönüşlerin iç yarıçapı eşit olmalı.')
    seat=next(face for face in k.faces_beside(shape,edges[0]) if plane(face) and abs(dot(n,k.face_normal(face)))>.999999)
    if flip:
        seat=next(face for face in k.faces(shape) if plane(face) and dot(k.face_normal(face),n)>.999999
                  and abs(dot(sub(a,k.shape_centre(face)),n))<.00001)
    flat=sm.unfold(shape,factor,base=seat,thickness=t)
    if len(flat.bends)!=1 or flat.left_out or abs(flat.bend_info[0]['radius']-r)>1e-5:
        raise ValueError('Tek bükümlü L levha ve aynı iç yarıçapı kullanın.')
    frame,_=world_frame(seat)
    opened=BRepBuilderAPI_Transform(flat.solid,frame,True).Shape()
    span1,span2=length(sub(b,a)),length(sub(d,c))
    back=t+r
    run=h-back
    sep=gap/math.sqrt(2) if inward else 0.
    if run<1.e-5 or (inward and run+sep>=min(span1,span2)-1.e-6):
        raise ValueError('Dönüş boyunu ve boşluğu kontrol edin.')
    ba=(r+factor*t)*math.pi/2
    x=sub(a,mul(out,back))
    y=sub(c,mul(out,back))
    return dict(arms=[(x,u,n,span1),(y,v,m,span2)],out=out,t=t,r=r,back=back,run=run,sep=sep,
                ba=ba,inward=inward,factor=factor),opened


def trimmed(shape,p,developed=False):
    (o,u,n,l),(_,_,_,h)=p['arms']
    parts=k.split_solid(shape,o,p['out'])
    ring=p['ba'] if developed else (p['r']+p['t']/2)*math.pi/2
    expected=(l+h+ring)*p['t']*p['back']
    if len(parts)!=2 or abs(precise_volume(parts[0])-expected)>.001:
        raise ValueError('Büküm şeridi boyunca boşluk veya ek malzeme var.')
    return parts[1]


def folded(shape,p):
    out=p['out']
    sep,t,ba,run=p['sep'],p['t'],p['ba'],p['run']
    pieces=[trimmed(shape,p)]
    for o,u,n,span in p['arms']:
        def at(x,y):
            return add(o,add(mul(u,x),mul(out,y)))
        if not p['inward']:
            pieces.extend(sm._walk(o,at(span,0),n,out,t,[('bend',90.,p['r']),('straight',run)]))
            continue
        border=panel([o,at(span,0),at(span,ba+run),at(sep+run,ba+run),at(sep,ba)])
        blank=k.extrude(border,mul(n,-1),t)
        bend=warp.Bend(sub(o,mul(n,p['factor']*t)),u,out,n,ba*2/math.pi,math.pi/2)
        pieces.append(validate(warp.carry(blank,bend)[0]))
    solid=validate(k.unify_h(k.fuse_all(pieces))[0])
    if abs(precise_volume(solid)-sum(precise_volume(piece) for piece in pieces))>.001:
        raise ValueError('Üç bükümlü köşede malzeme çakışıyor.')
    return solid


def notch(at,apex,radius,total,reach):
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeEdge
    d=radius/math.sqrt(2)
    p=at(-d,apex+d)
    q=at(d,apex+d)
    far=total+reach
    w=BRepBuilderAPI_MakeWire()
    if radius>1.e-6:
        center=at(0,apex+(math.sqrt(2)-1)*radius)
        arc=GC_MakeArcOfCircle(k.pnt(p),k.pnt(center),k.pnt(q)).Value()
        w.Add(BRepBuilderAPI_MakeEdge(arc).Edge())
    points=[q,at(far-apex,far),at(apex-far,far),p]
    for a,b in zip(points,points[1:]):
        w.Add(BRepBuilderAPI_MakeEdge(k.pnt(a),k.pnt(b)).Edge())
    return k.face_from_wire(w.Wire())


def blank(opened,p,mode,radius):
    (o,u,n,a),(_,_,_,b)=p['arms']
    t,ba,out,sep,run=p['t'],p['ba'],p['out'],p['sep'],p['run']
    half=ba/2
    total=ba+run
    def at(x,y):
        return add(o,add(mul(u,x-half),mul(out,y)))
    core=trimmed(opened,p,True)
    apex=half-sep
    if not p['inward'] or mode=='Olduğu gibi':
        pieces=[core]
        for sign,span in [(1,a),(-1,b)]:
            points=[at(sign*half,0),at(sign*(half+span),0),at(sign*(half+span),total)]
            if p['inward']:
                points.extend([at(sign*(half+sep+run),total),at(sign*(half+sep),ba)])
            else:
                points.append(at(sign*half,total))
            pieces.append(k.extrude(panel(points),mul(n,-1),t))
        flat=k.unify_h(k.fuse_all(pieces))[0]
    else:
        face=panel([at(x,y) for x,y in [(-b-half,0),(a+half,0),(a+half,total),(-b-half,total)]])
        extended=k.boolean(core,k.extrude(face,mul(n,-1),t),'join')
        limit=(half+sep)*math.sqrt(2)
        r={'Kesişim':0.,'Tam yuvarlak':limit,'Yarıçap':radius}[mode]
        if r>limit+1.e-6:
            raise ValueError(f'Yarıçap tam yuvarlak sınırını aşıyor ({limit:g} mm).')
        cut=k.extrude(notch(at,apex,r,total,1),mul(n,-1),t)
        flat=k.unify_h(k.boolean(extended,cut,'cut'))[0]
    info=dict(radius=p['r'],allowance=ba,angle=90.,toward='front')
    extent=length(sub(k.exact_bounding_box(flat)[3:],k.exact_bounding_box(flat)[:3]))
    lines=[dict(a=at(0,-extent),b=at(0,total),info=dict(info,toward='front' if p['inward'] else 'back')),
           dict(a=at(0,half),b=at(a+half,half),info=info),
           dict(a=at(0,half),b=at(-b-half,half),info=info)]
    # The intersection of the root bands is not a straight tangent.
    lines[0]['guide']=(lines[0]['a'],at(0,0))
    lines[1]['guide']=(at(half,half),lines[1]['b'])
    lines[2]['guide']=(at(-half,half),lines[2]['b'])
    return validate(flat),lines


def apply(ctx,item,t,edges,size):
    from .pairing import active,encode
    if len(ctx.live)!=1 or active(ctx.curves):
        raise ValueError('Tek bir L sacla çalışın.')
    body=ctx.require_shape(item.name)
    param=item.settings
    from .tables import corner_factor
    factor=corner_factor(param,t,size('radius'),ctx.k_factor)
    p,opened=describe(body,edges,t,param['flip'],size('radius'),size('height'),size('gap'),factor)
    result=folded(body,p)
    mode=param['mode']
    radius=size('round') if mode=='Yarıçap' else 0.
    developed,markers=blank(opened,p,mode,radius)
    working=blank(opened,p,'Olduğu gibi',0.)[0] if p['inward'] and mode!='Olduğu gibi' else developed
    initial=encode(working)
    o,u,n,_=p['arms'][0]
    ctx.curves[item.id]=[dict(kind='pair_record',key=item.id,folded=encode(result),opened=encode(developed),
                              geom=(o,u,p['out'],n),t=t,triple=p,markers=markers,table=param.get('table'),
                              working=initial,initial=initial,cores=[encode(trimmed(s,p,b)) for b,s in enumerate((body,opened))])]
    ctx.live[0].shape=result
    ctx.live[0].tags=None


def bends(record):
    p=record['triple']
    o,u,n,_=p['arms'][0]
    out,ba,t=p['out'],p['ba'],p['t']
    for idx,line in enumerate(record['markers']):
        first=idx==0
        front=not first or p['inward']
        depth=t*(p['factor'] if front else 1-p['factor'])
        yield dict(line,id=idx+1,kind='line',along=out if first else u,
                   toward=mul(u,-1) if first else out,up=n if front else mul(n,-1),radians=math.pi/2,
                   start=sub(o,mul(n,depth)),radius=ba*2/math.pi)



def wing(p,leg,opened):
    out,ba,sep,run,t=p['out'],p['ba'],p['sep'],p['run'],p['t']
    o,u,n,span=p['arms'][leg]
    def at(x,y):
        return add(o,add(mul(u,x),mul(out,y)))
    if not p['inward'] and not opened:
        return k.fuse_all(sm._walk(o,at(span,0),n,out,t,[('bend',90.,p['r']),('straight',run)]))
    points=[o,at(span,0),at(span,ba+run)]
    if p['inward']:
        points.extend([at(sep+run,ba+run),at(sep,ba)])
    else:
        points.append(at(0,ba+run))
    blank=k.extrude(panel(points),mul(n,-1),t)
    if opened:
        return blank
    bend=warp.Bend(sub(o,mul(n,p['factor']*t)),u,out,n,ba*2/math.pi,math.pi/2)
    return validate(warp.carry(blank,bend)[0])


def intermediate(record,ids):
    from . import pairing
    p=record['triple']
    o,u,n,span=p['arms'][0]
    opened=1 in ids
    core=pairing.decode(record['cores'][int(opened)])
    first=wing(p,0,2 in ids)
    second=wing(p,1,3 in ids)
    if opened:
        m=pairing.axes(record)[0]
        bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
        second=BRepBuilderAPI_Transform(second,bend.rigid(p['ba']).Inverted(),True).Shape()
    result=validate(k.unify_h(k.fuse_all([core,first,second]))[0])
    if record['working']!=record['initial']:
        raw,current=map(pairing.decode,(record['initial'],record['working']))
        for cut in pairing.minus(raw,current):
            result=pairing.cut_exact(result,project(cut,record,ids))
    lines=[m for m in bends(record) if m['id'] in ids]
    if not opened and 3 in ids:
        o,u,n,span=p['arms'][1]
        line=lines[-1]
        a=add(o,mul(p['out'],p['ba']/2))
        line.update(start=sub(o,mul(n,p['t']*p['factor'])),along=u,up=n,a=a,b=add(a,mul(u,span)))
    lines[0]['pair']=dict(record,partial=pairing.encode(result),use_work=True)
    return result,lines


def project(piece,record,ids):
    """Map one flat cut into a specified combination of bent return tabs."""
    from .pairing import local_box
    main,side,_=bends(record)
    lo,hi=local_box(piece,main['start'],main['toward'],main['along'])[2::3]
    height=local_box(piece,side['start'],side['toward'],side['along'])[5]
    if height>1.e-6 and hi>1.e-6 and lo<main['info']['allowance']-1.e-6:
        raise ValueError('Kesim üç bükümün ortak bölgesini kesiyor.')
    for m,level,index in [(side,height,3 if hi>1.e-6 else 2),(main,hi,1)]:
        if level>1.e-6 and index not in ids:
            bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
            piece=warp.carry(piece,bend)[0]
    return piece


def flatten(piece,record,ids):
    """Try each reachable panel, checking the placement in both directions."""
    from . import pairing
    main,side,_=bends(record)
    def inverse(part,m):
        bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
        return BRepBuilderAPI_Transform(part,bend.rigid(bend.length).Inverted(),True).Shape()
    base=pairing.decode(record['working'])
    o,u,n,_=record['triple']['arms'][0]
    for wall in ([False] if 1 in ids else [False,True]):
        a=inverse(piece,main) if wall else piece
        for tab in [False,True]:
            candidate=inverse(a,side) if tab else a
            lo,hi=pairing.local_box(candidate,o,n,u)[2::3]
            if lo<-record['t']-1.e-5 or hi>1.e-5 or pairing.minus(candidate,base):
                continue
            back=project(candidate,record,ids)
            if not pairing.minus(back,piece) and not pairing.minus(piece,back):
                return candidate
    raise ValueError('Kesimin geçtiği bükümü de açın.')
