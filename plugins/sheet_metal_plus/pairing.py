"""Keep the measured corner boundary while moving later cuts between its two legs."""
import math
from base64 import b64decode
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from inventcraft.core import features as F, kernel as k, sheetmetal as sm, warp
from .geometry import add,sub,mul,dot,plane,validate,precise_volume
from .transfer import encode,minus
from OCP.gp import gp_Ax3,gp_Dir,gp_Pnt,gp_Trsf


def decode(data):
    return validate(F.read_brep_bytes(b64decode(data,validate=True)))


def record(ctx,key,original,folded,geom,t,h,style,diameter,centre):
    old=active(ctx.curves)
    ctx.curves[key]=[dict(kind='pair_record',key=key,original=encode(original),folded=encode(folded),
                          geom=geom,t=t,height=h,style=style,size=diameter,centre=centre,multiple=bool(old))]


def active(curves):
    return next((v[0] for v in reversed(list((curves or {}).values()))
                 if isinstance(v,(tuple,list)) and v and isinstance(v[0],dict) and v[0].get('kind')=='pair_record'),None)


def seat(shape,record,side=1):
    o,u,v,n=record['geom'][:4]
    level=0 if side>0 else -record['t']
    choices=[face for face in k.faces(shape) if plane(face) and dot(k.face_normal(face),n)*side>.999999
             and abs(dot(sub(k.shape_centre(face),o),n)-level)<1.e-5]
    if not choices:
        raise ValueError('Köşenin ana düzlemi bulunamadı.')
    return max(choices,key=k.face_area)


def side_for(record,picks):
    if not picks:
        return 1
    if len(picks)!=1 or not plane(picks[0]):
        raise ValueError('Özel köşenin iki bükümünü birlikte açın. Ana levhayı sabit tutun.')
    face=picks[0]
    o,u,v,n=record['geom'][:4]
    side=1 if dot(n,k.face_normal(face))>0 else -1
    level=0 if side>0 else -record['t']
    if abs(dot(sub(k.shape_centre(face),o),n)-level)>1.e-5 or dot(n,k.face_normal(face))*side<.999999:
        raise ValueError('A yüzü olarak köşenin ana levhasının ön veya arka yüzünü seçin.')
    return side


def axes(record):
    if 'taper' in record:
        return [dict(record['taper'])]
    if 'triple' in record:
        from .triple import bends
        return list(bends(record))
    o,u,v,n,a,b,back,wall,ba=record['geom']
    t=record['t']
    radius=ba*2/math.pi
    depth=radius-(back-t)
    lines=[]
    for i,(along,axis,span) in enumerate(((u,v,a),(v,u,b)),1):
        center=add(o,mul(axis,back-ba/2))
        info=dict(radius=back-t,angle=90.,allowance=ba,toward='front')
        lines.append(dict(id=i,kind='line',a=center,b=add(center,mul(along,span)),along=along,
                          start=sub(add(o,mul(axis,back)),mul(n,depth)),toward=mul(axis,-1),up=n,
                          radius=radius,radians=math.pi/2,info=info))
    return lines


def local_box(shape,o,n,along):
    tr=gp_Trsf()
    tr.SetTransformation(gp_Ax3(gp_Pnt(*o),gp_Dir(*n),gp_Dir(*along)))
    return k.exact_bounding_box(BRepBuilderAPI_Transform(shape,tr,True).Shape())


def planar_delta(record,piece):
    """Inverse rigid placement of a hole wholly inside one planar region."""
    o,u,v,n=record['geom'][:4]
    ba=record['triple']['ba'] if 'triple' in record else record['geom'][-1]
    def inside(part):
        box=local_box(part,o,n,u)
        return box[2]>=-record['t']-1.e-6 and box[5]<1.e-6
    if 'triple' in record:
        main,side,_=axes(record)
        def unturn(s,m):
            bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
            return BRepBuilderAPI_Transform(s,bend.rigid(ba).Inverted(),True).Shape()
        def valid(s,m,is_bent):
            lo,hi=local_box(s,m['start'],m['toward'],m['along'])[2::3]
            return lo>=ba-1.e-5 if is_bent else hi<1.e-5
        choices=[]
        for on_wall in [False,True]:
            first=unturn(piece,main) if on_wall else piece
            for on_tab in [False,True]:
                final=unturn(first,side) if on_tab else first
                if inside(final) and valid(final,main,on_wall) and valid(final,side,on_tab):
                    choices.append(final)
        if len(choices)!=1:
            # Two mitred tabs lie in the same plane. Only one can own this hole.
            base=decode(record['opened'])
            choices=[candidate for candidate in choices if not minus(candidate,base)]
        if len(choices)!=1:
            raise ValueError('Kesim tek düz kola ait değil. Açınımda kesin.')
        return choices[0]
    if inside(piece):
        return piece
    for m in axes(record):
        bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
        moved=BRepBuilderAPI_Transform(piece,bend.rigid(ba).Inverted(),True).Shape()
        if inside(moved) and local_box(moved,m['start'],m['toward'],m['along'])[2]>=ba-1.e-5:
            return moved
    raise ValueError('Büküm üzerindeki kesimi Bükümden kes ile yapın.')


def cut_exact(shape,tool):
    change=validate(k.boolean(shape,tool,'cut'))
    if abs(precise_volume(shape)-precise_volume(change)-precise_volume(tool))>.001:
        raise ValueError('Kesim özel köşe sınırına taşıyor.')
    return change


def selected(record,picks):
    from .forming import axis,same_axis,GeomAbs_Cylinder
    from OCP.gp import gp_Ax1
    side_for(record,[face for face in picks if plane(face)])
    cylinders=[face for face in picks if not plane(face)]
    if not cylinders:
        return
    if 'taper' in record:
        raise ValueError('Bu köşede yalnız ana yüzü seçin.')
    chosen=set()
    for face in cylinders:
        if sm._kind(face)!=GeomAbs_Cylinder:
            raise ValueError('Ana levha ile birlikte yalnız silindirik bükümleri seçin.')
        def matches(m):
            center=add(m['start'],mul(m['up'],m['radius']))
            along=m['along']
            if 'triple' in record and m['id']==3:
                p=record['triple']
                o,along,n,_=p['arms'][1]
                center=add(o,mul(n,p['r']))
            return same_axis(axis(face),gp_Ax1(k.pnt(center),k.direction(along)))
        found=[m['id'] for m in axes(record) if matches(m)]
        if len(found)!=1:
            raise ValueError('Seçilen yüz bu köşenin bükümü değil.')
        chosen.add(found[0])
    if 'triple' in record:
        return chosen if len(chosen)<3 else None
    if len(chosen)==1:
        return chosen.pop()


def partial(record,idx):
    """Split both exact solids at the tangent and bisector, then swap just one wing."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from .geometry import panel
    if idx not in (1,2) or 'triple' in record or 'taper' in record:
        raise ValueError('Tek kanat açmak için çift bükümlü köşe seçin.')
    o,u,v,n,a,b,back,wall,ba=record['geom']
    if idx==2:
        u,v=v,u
    span=2*max(a,b,record['height'])+ba
    q=sub(o,mul(n,span))
    points=[add(q,add(mul(u,x),mul(v,y))) for x,y in
            [(back,back),(-span,-span),(span,-span),(span,back)]]
    clip=k.extrude(panel(points),n,2*span)
    opened=decode(record['working'] if record.get('use_work') and record.get('working') else record['opened'])
    folded=decode(record['folded'])
    fixed=minus(folded,clip)
    common=BRepAlgoAPI_Common(opened,clip)
    if not common.IsDone():
        raise ValueError('Köşenin açılacak kanadı ayrıştırılamadı.')
    moving=k.solids(common.Shape())
    if len(fixed)!=1 or len(moving)!=1:
        raise ValueError('Köşede ayrık bölgeler var. İki kanadı birlikte açın.')
    result=validate(k.unify_h(k.boolean(fixed[0],moving[0],'join'))[0])
    if abs(precise_volume(result)-precise_volume(fixed[0])-precise_volume(moving[0]))>.001:
        raise ValueError('Açılan kanat komşu duvara çarpıyor.')
    line=axes(record)[idx-1]
    line['pair']=dict(record,partial=encode(result))
    return result,[line]


def develop(record,body,picks=(),table=None,working=False):
    from .corners import flat_blank
    if record.get('multiple'):
        raise ValueError('Tek özel köşe seçin.')
    if table and table!=record.get('table'):
        raise ValueError('Tabloyu değiştirmek için önce köşe unsurunu düzenleyin.')
    choice=selected(record,picks)
    other=decode(record['working']) if record.get('working') else None
    if record.get('opened'):
        opened=decode(record['opened'])
    else:
        original=decode(record['original'])
        opened,_=flat_blank(original,record['geom'],record['t'],record['height'],
                            record['style'],record['size'],record['centre'])
        if record['style']=='Yırtma':
            other=flat_blank(original,record['geom'],record['t'],record['height'],
                             'Doğrusal kaynak',record['size'],record['centre'])[0]
        o,u,v,normal=record['geom'][:4]
        limits=local_box(original,o,normal,u)
        if limits[2]<-record['t']-1.e-5 or limits[5]>1.e-5:
            raise ValueError('Özel köşe açınımı için başlangıç levhası düz olmalı.')
    before=decode(record['folded'])
    if abs(precise_volume(before)-precise_volume(body))>1.e-6 or encode(body)!=record['folded']:
        if minus(body,before):
            raise ValueError('Köşeye yeni malzeme eklenmiş. Formlu zımbalar için Export Flat DXF kullanın.')
        for piece in minus(before,body):
            delta=planar_delta(record,piece)
            opened=cut_exact(opened,delta)
            if other is not None:
                other=cut_exact(other,delta)
    lines=axes(record)
    snapshot=dict(record,folded=encode(body),opened=encode(opened),original=None)
    if other is not None:
        snapshot.update(working=encode(other),use_work=working)
        if working:
            opened=other
    if choice:
        if 'triple' in record:
            from .triple import intermediate
            return intermediate(snapshot,choice)
        return partial(snapshot,choice)
    lines[0]['pair']=snapshot
    return opened,lines


def carry_change(piece,lines):
    active=[]
    if len(lines)==3:
        first,primary,secondary=lines
        limits=local_box(piece,first['start'],first['toward'],first['along'])
        across=local_box(piece,primary['start'],primary['toward'],primary['along'])
        if across[5]>1.e-6 and limits[5]>1.e-6 and limits[2]<first['info']['allowance']-1.e-6:
            raise ValueError('Kesim üç bükümün ortak bölgesini kesiyor.')
        for m in (primary,first):
            if local_box(piece,m['start'],m['toward'],m['along'])[5]>1.e-7:
                bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
                piece=warp.carry(piece,bend)[0]
        return piece
    for m in lines:
        bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
        # Include circumferential extrema, even when the cut has only one seam vertex.
        box=local_box(piece,m['start'],m['toward'],m['along'])
        if box[5]>1.e-7:
            active.append(bend)
    if len(active)>1:
        raise ValueError('Kesim iki bükümün ortak rahatlatmasını kesiyor. Konturu ayırın.')
    return warp.carry(piece,active[0])[0] if active else piece


def refold(ctx,body,lines):
    record=dict(lines[0]['pair'])
    formed=decode(record['folded'])
    field='working' if record.get('working') and record.get('use_work') else 'opened'
    alt='opened' if field=='working' else 'working'
    opened=decode(record[field])
    other=decode(record[alt]) if record.get(alt) else None
    half=record.pop('partial',None)
    source=decode(half) if half else opened
    if minus(body,source):
        raise ValueError('Köşe açınımında yalnız malzeme kaldırılabilir.')
    for piece in minus(source,body):
        flat_piece=piece
        if half and 'triple' in record:
            from .triple import flatten,project
            flat_piece=flatten(piece,record,{m['id'] for m in lines})
            opened=cut_exact(opened,flat_piece)
            curved=project(flat_piece,record,set())
        elif half:
            # A cut on the still upright wall stays put in the folded model.
            # Its separate planar copy is required for the manufacturing blank.
            o,u,_,n=record['geom'][:4]
            z0,z1=local_box(piece,o,n,u)[2::3]
            if z0 < -record['t']-1.e-6 or z1>1.e-6:
                flat_piece=planar_delta(record,piece)
                curved=piece
            else:
                curved=carry_change(piece,lines)
            opened=cut_exact(opened,flat_piece)
        else:
            curved=carry_change(piece,lines)
        formed=cut_exact(formed,curved)
        if other is not None:
            other=cut_exact(other,flat_piece)
    if other is not None:
        record[alt]=encode(other)
    record[field]=encode(opened if half else body)
    ctx.curves[record['key']]=[dict(record,folded=encode(formed))]
    return formed
