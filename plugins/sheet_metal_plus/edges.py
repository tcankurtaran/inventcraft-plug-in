"""Folded edge operations in the local frame of a user-picked sheet edge."""
import math
from inventcraft.core import sheetmetal as sm, features as F, kernel as k, warp
from .geometry import add, sub, mul, unit, dot, length, cross, validate, precise_volume


def offsets(total,p,size):
    if p['span']=='Tam kenar':
        return (0.,0.)
    if p['span']=='İki uçtan':
        left,right=size('first', True),size('last',True)
    elif p['span']=='Ortala':
        left=right=(total-size('width'))/2
    else:
        left=size('first',True)
        right=total-left-size('width')
    if min(left,right)<-1e-6 or total-left-right<=1e-5:
        raise ValueError('Seçilen aralık kenarın dışına çıkıyor.')
    offsets=(max(0,left),max(0,right))
    return offsets[::-1] if p['swap'] else offsets


def strip(shape,edge,t,p,size):
    a,b,n,out=sm._sheet_edge(shape,edge,t,p['flip'])
    d=unit(sub(b,a))
    left,right=offsets(length(sub(b,a)),p,size)
    gap=size('relief',True) if p['span']!='Tam kenar' else 0.
    minimum=size('remnant',True) if 'remnant' in p and p['span']!='Tam kenar' else 0.
    if minimum<0:
        raise ValueError('En küçük artık negatif olamaz.')
    if gap<0 or (not minimum and any(0<length_<gap-1e-6 for length_ in (left,right))):
        raise ValueError('Rahatlatma boşluğu uç payından büyük olamaz.')
    trim=(left,right)
    def slot(margin):
        # A vanishing sliver becomes an open-ended slot. The half-round
        # still starts at the nominal radius even if the sheet ends sooner.
        if margin<1.e-7 or gap<1.e-7:
            return 0.,False,gap
        full=minimum>0 and margin-gap<=minimum+1.e-6
        width=margin if full else (0. if p.get('_blank_tear') else gap)
        return width,full,gap
    relief=(slot(left),slot(right))
    return (add(a,mul(d,left)),sub(b,mul(d,right)),n,out,trim,relief,d)


def attached(points,n,out,t,r):
    # The sketch is translated to the chosen edge, leaving segment lengths
    # and directions unchanged. The first corner is the attachment bend.
    first=unit(sub(points[1],points[0]))
    if abs(dot(first,out))>1-1e-7:
        if dot(first,out)<0 or len(points)<3:
            raise ValueError('Profil kenardan dışarı doğru başlamalı ve bir dönüş içermeli.')
        back=0.
        after=unit(sub(points[2],points[1]))
        flip=dot(after,n)<0
        steps=sm.contour_steps(points,t,r,flip)[-1]
    else:
        extension=max(1.,r+t)*10000
        path=[sub(points[0],mul(out,extension))]+points
        steps=sm.contour_steps(path,t,r,dot(first,n)<0)[-1]
        back=extension-steps[0][1]
        steps=steps[1:]
    return back,steps


def flange_steps(p,t,size):
    h,r,angle=size('height'),size('radius'),size('angle')
    if angle>=180:
        raise ValueError('Flanş açısı 180° altında olmalı.')
    rad=math.radians(angle)
    turn=math.tan(rad/2)
    s,c=math.sin(rad),math.cos(rad)
    outer=(r+t)*turn
    inner=r*turn
    place=p['place']
    datum=p.get('datum','Dış')
    if angle<90 and (place=='Teğet' or datum=='Teğet'):
        raise ValueError('Inventor 2017 teğet ölçüsü en az 90° gerektiriyor.')
    back={'İçeride':outer,'Bitişik':0.,'İç yüze göre':inner,'Teğet':r+t,
          'İç kenar':inner,'Dış kenar':inner+t/s}[place]
    straight={'Dış':h-outer,'İç':h-inner,'Teğet':h-(r+t),
              'Dış dik':h/s-outer,'İç dik':h/s-inner}[datum]
    if place=='Dış kenar':
        straight-=t*c/s
    if straight<=1e-5:
        raise ValueError('Düz duvar için yeterli yükseklik kalmalı.')
    return back,[('bend',angle,r),('straight',straight)]


def boundaries(shape,edge,t,p,size,limits):
    """Face normals distinguish width references from a tip plane, irrespective of click order."""
    count={'Yüzler arasında':2,'Yüzden genişlik':1}.get(p['span'],0)
    to=p.get('datum')=='Yüze kadar'
    if len(limits)!=count+int(to):
        raise ValueError(f'Kenarla birlikte {count} genişlik, {int(to)} yükseklik yüzü seçin.')
    if not limits:
        return p,size
    from .geometry import plane
    a,b,n,out=sm._sheet_edge(shape,edge,t,p['flip'])
    d=unit(sub(b,a))
    total=length(sub(b,a))
    width=[]
    tip=None
    for face in limits:
        if not plane(face):
            raise ValueError('Yalnız düz sınır yüzleri kullanılabilir.')
        if abs(dot(k.face_normal(face),d))>0.9999999:
            width.append(dot(sub(k.shape_centre(face),a),d))
        elif tip is None:
            tip=face
        else:
            raise ValueError('Tek yükseklik sınırı seçin.')
    if len(width)!=count:
        raise ValueError('Genişlik yüzleri kenara dik olmalı.')
    p=dict(p)
    vals={}
    if width:
        left,right=sorted(width)[0],max(width)
        if count==1:
            if p['swap']:
                left=right-size('first',True)-size('width')
            else:
                left+=size('first',True)
            right=left+size('width')
        else:
            left+=size('first',True)
            right-=size('last',True)
        p.update(span='İki uçtan',swap=False)
        vals.update(first=left,last=total-right)
    if to:
        rad=math.radians(size('angle'))
        axis=add(mul(out,math.cos(rad)),mul(n,math.sin(rad)))
        if abs(dot(k.face_normal(tip),axis))<0.9999999:
            raise ValueError('Yükseklik yüzü flanş bitişine paralel olmalı.')
        p.update(datum='Dış')
        # Evaluate the offset of the inner tangency point relative to the free edge.
        sample=lambda name,signed=False: 1.e7 if name=='height' else size(name,signed)
        back,steps=flange_steps(p,t,sample)
        r=size('radius')
        tangent=add(mul(n,r*(1-math.cos(rad))),mul(out,r*math.sin(rad)-back))
        reach=dot(sub(sub(k.shape_centre(tip),a),tangent),axis)-size('clearance',True)
        vals['height']=reach+(1.e7-steps[1][1])
    return p,lambda name,signed=False: vals[name] if name in vals else size(name,signed)


def edge_feature(shape,edge,ctx,item,t,size,limits,profile=None):
    p,size=boundaries(shape,edge,t,item.settings,size,limits)
    style=p.get('end_style','Düz')
    if style=='Yırtma':
        get=size
        size=lambda name,signed=False: .01 if name in ('relief','relief_depth') else get(name,signed)
    a,b,n,out,trim,relief,d=strip(shape,edge,t,p,size)
    if profile is not None:
        back,steps=profile
    elif item.kind=='flange_span':
        back,steps=flange_steps(p,t,size)
    else:
        if item.kind=='hem_span':
            kind={'Tek':'single','Çift':'double','Damla':'teardrop','Rulo':'rolled'}[p['style']]
            first,second=size('value1'),size('value2')
            if kind in ('rolled','teardrop') and (second>sm.hem_turn(kind,t,first,second)+1e-6 or
                                                  (kind=='teardrop' and second<=180)):
                raise ValueError('Bu açı kıvırma için geçersiz veya sacla çakışıyor.')
            back,steps=sm.hem_steps(kind,t,first,second)
            if any(s[0]=='straight' and s[1]<0 for s in steps):
                raise ValueError('Düz dönüş boyu yetersiz.')
        else:
            sketch=ctx.sketches[item.sources[0]]
            if abs(dot(sketch.plane.normal,d))<0.999999:
                raise ValueError('Kesit eskizi seçilen kenara dik bir düzlemde olmalı.')
            if p.get('skin','Önceki sürüm')=='Önceki sürüm':
                points=F._path_points(sketch)
                if p['reverse']:
                    points.reverse()
                if len(points)-1!=sum(not ent.construction for ent in sketch.entities.values()):
                    raise ValueError('Yalnızca bir açık kırık çizgi zinciri seçin.')
                back,steps=attached(points,n,out,t,size('radius'))
            else:
                from .contours import section
                back,steps=section(sketch,n,out,t,size('radius'),p)
    depth=size('relief_depth',True) if 'relief_depth' in p and p['span']!='Tam kenar' else 0.
    if depth<0:
        raise ValueError('Rahatlatma derinliği negatif olamaz.')
    return a,b,n,out,trim,relief,d,style,back,steps,depth


def trim_blank(shape,t,info):
    a,b,n,out,trim,relief,d,style,back,steps,depth=info
    if back>1e-7:
        cut,a1,b1=sm._trim_back(a,b,n,out,t,back)
        shape=k.boolean(shape,cut,'cut')
    else:
        a1,b1=a,b
    if back+depth>1e-7:
        for point,sign,(width,full,gap) in ((a,-1,relief[0]),(b,1,relief[1])):
            if width>1e-7:
                end=add(point,mul(d,sign*width))
                radius=gap/2 if style=='Yuvarlak' else 0.
                if depth<radius-1.e-7:
                    raise ValueError('Yuvarlak rahatlatma derinliği genişliğin en az yarısı olmalı.')
                straight=back+depth-radius
                if straight>1e-7:
                    cut=sm._trim_back(point,end,n,out,t,straight)[0]
                    shape=k.boolean(shape,cut,'cut')
                if radius:
                    half=add(point,mul(d,sign*radius))
                    if full and width>radius+1.e-7:
                        shape=k.boolean(shape,sm._trim_back(half,end,n,out,t,straight+radius)[0],'cut')
                    center=sub(half,mul(out,straight))
                    cyl=k.cylinder(radius,t+2.e-4,add(center,mul(n,1.e-4)),mul(n,-1))
                    shape=k.boolean(shape,cyl,'cut')
    return shape,a1,b1


def attach(shape,tool):
    base=precise_volume(shape)
    addition=precise_volume(tool)
    result=validate(k.boolean(shape,tool,'join'))
    if abs(precise_volume(result)-base-addition)>max(1e-5,addition*1e-7):
        raise ValueError('Büküm mevcut malzemeyle çakışıyor.')
    return result


def located_fold(body,sketch,p,t,factor,size):
    points=F._path_points(sketch)
    if len(points)!=2 or sum(not e.construction for e in sketch.entities.values())!=1:
        raise ValueError('Tek bir açık büküm çizgisi çizin.')
    a,b=points
    n=sketch.plane.normal
    along=unit(sub(b,a))
    mid=mul(add(a,b),.5)
    if not k.point_inside(body,sub(mid,mul(n,t/2))):
        n=mul(n,-1)
    if not k.point_inside(body,sub(mid,mul(n,t/2))):
        raise ValueError('Büküm çizgisinin ortası sac yüzünde olmalı.')
    u=unit(cross(n,along))
    if p['fixed']:
        u=mul(u,-1)
    r=size('radius')
    angle=size('angle')
    if angle>180:
        raise ValueError('Büküm açısı en fazla 180° olabilir.')
    neutral=r+t*factor
    allowance=math.radians(angle)*neutral
    offset={'Başlangıç':0., 'Orta':allowance/2, 'Bitiş':allowance,
            'Dış kesişim':sm.setback(t,r,angle), 'İç kesişim':sm.setback(0,r,angle)}[p['location']]
    up=mul(n,-1) if p['flip'] else n
    start=sub(sub(a,mul(u,offset)),mul(n,t*(1-factor if p['flip'] else factor)))
    move=warp.Bend(start,along,u,up,neutral,math.radians(angle))
    gaps=[float(move.level(k.vertex_point(v))) for v in k.vertices(body)]
    if min(gaps)>=-1e-5 or max(gaps)<=allowance+1e-5:
        raise ValueError('Büküm bandının iki tarafında da düz malzeme kalmalı.')
    return validate(warp.carry(body,move)[0])


def apply(ctx,item,t,edges,size,limits=()):
    before=ctx.require_shape(item.name)
    if item.kind=='located_fold':
        if len(ctx.live)!=1:
            raise ValueError('Tek sac gövde ile çalışın.')
        owner=ctx.live[0]
        result=located_fold(before,ctx.sketches[item.sources[0]],item.settings,t,ctx.k_factor,size)
    elif item.kind=='contour_edge' and len(edges)>1:
        from .contours import multiple
        owner=ctx.owner_of(edges[0])
        if owner is None or any(ctx.owner_of(edge) is not owner for edge in edges):
            raise ValueError('Profil kenarlarını tek bir gövdeden seçin.')
        result=multiple(owner.shape,edges,ctx,item,t,size,limits)
    else:
        if len(edges)!=1:
            raise ValueError('Tek bir düz sac kenarı seçin.')
        owner=ctx.owner_of(edges[0])
        if owner is None:
            raise ValueError('Seçilen kenarın gövdesi bulunamadı.')
        info=edge_feature(owner.shape,edges[0],ctx,item,t,size,limits)
        if item.kind=='contour_edge' and item.settings.get('extension')=='aligned':
            from .contour_shape import aligned
            result=aligned(owner.shape,edges[0],info,t)
        else:
            trimmed,a,b=trim_blank(owner.shape,t,info)
            result=attach(trimmed,k.fuse_all(sm._walk(a,b,info[2],info[3],t,info[9])))
    owner.shape=result
    owner.tags=None
