"""Tangential joining bends and overlap seams between two free sheet edges."""
import math
from inventcraft.core import sheetmetal as sm, kernel as k
from .geometry import add,sub,mul,dot,unit,length,validate,precise_volume


def frame(shape,e,t):
    a,b,n,u=sm._sheet_edge(shape,e,t,False)
    q=mul(n,t/2)
    # The middle of the thickness makes the top and bottom clicks equivalent.
    return sub(a,q),sub(b,q),n,u


def endpoints(a,b,d,start,end):
    span=dot(sub(b,a),d)
    if span<0:
        a,b=b,a
    return add(a,mul(d,start-dot(a,d))),add(a,mul(d,end-dot(a,d)))


def common(left,right):
    a,b,n,u=left
    c,e,m,w=right
    d=unit(sub(b,a))
    if abs(dot(d,unit(sub(e,c))))<1-1e-8:
        raise ValueError('İki serbest kenar paralel olmalı.')
    lo=max(min(dot(a,d),dot(b,d)),min(dot(c,d),dot(e,d)))
    hi=min(max(dot(a,d),dot(b,d)),max(dot(c,d),dot(e,d)))
    if hi-lo<1e-5:
        raise ValueError('Kenarların genişlikleri kesişmiyor.')
    return (*endpoints(a,b,d,lo,hi),n,u),(*endpoints(c,e,d,lo,hi),m,w)


def between(left,right,t,r,p,size):
    a,b,n,u=left
    c,e,m,w=right
    v=mul(w,-1)
    delta=sub(c,a)
    x,y=dot(delta,u),dot(delta,n)
    cos=max(-1.,min(1.,dot(u,v)))
    q=r+t/2
    choice=p['choice']
    if choice=='Tam yarıçap' and cos>-1+1e-8:
        raise ValueError('Tam yarıçap için aynı yöne uzanan iki paralel sac ağzı seçin.')
    if choice in ('İki kenar sabit','45°') and cos<1-1e-8:
        raise ValueError('Kademe için karşılıklı iki paralel sac ağzı seçin.')
    if abs(cos)<1-1e-8:
        radians=math.acos(cos)
        sign=1 if dot(n,v)>0 else -1
        angle=sign*math.degrees(radians)
        # Tangent points measured from the virtual intersection of the
        # two center planes on each leg, independent of which side was picked.
        b_len=y/dot(n,v)
        a_len=x-b_len*cos
        delta=q*math.tan(radians/2)
        return a_len-delta,b_len-delta,[('bend',angle,r)]
    if abs(y)<1e-6:
        if choice not in ('Otomatik','Açı'):
            raise ValueError('Çift büküm için yüzler farklı düzlemlerde olmalı.')
        if cos<0 or x<1e-6:
            raise ValueError('Aynı düzlemdeki ağızlar birbirine bakmalı.')
        return 0.,0.,[('straight',x)]
    sign=1 if y>0 else -1
    if choice=='Tam yarıçap':
        radius=(abs(y)-t)/2
        if radius<1e-5:
            raise ValueError('Tam yarıçap için yüzlerin orta düzlemleri arası açıklık kalınlıktan fazla olmalı.')
        left={'Birinci':0.,'İkinci':x,'Orta':x/2}[p['anchor']]
        return left,left-x,[('bend',sign*180,radius)]
    if choice=='İki kenar sabit':
        # (x, |y|-2q) = Rot(alpha) * (web, -2q) between the two arc centres.
        web2=x*x+abs(y)*(abs(y)-4*q)
        if web2<=1e-10:
            raise ValueError('Sabit kenarlar arasında düz köprü kalmıyor. Yarıçapı azaltın.')
        web=math.sqrt(web2)
        angle=math.degrees(math.atan2(abs(y)-2*q,x)+math.atan2(2*q,web))
        if not 1e-5<angle<179.99999:
            raise ValueError('İki kenara da teğet bir kademe oluşturulamadı.')
        return 0.,0.,[('bend',sign*angle,r),('straight',web),('bend',-sign*angle,r)]
    if cos<0:
        if abs(y)<2*q-1e-6:
            raise ValueError('Dönüş için yüzler arası uzaklık yetersiz.')
        left=max(x,0) if choice!='90°' else {'Birinci':0.,'İkinci':x,'Orta':x/2}[p['anchor']]
        return left,left-x,[('bend',sign*90,r),('straight',abs(y)-2*q),('bend',sign*90,r)]
    angle=size('angle') if choice=='Açı' else (45. if choice=='45°' else 90.)
    if p['choice']=='Otomatik' and abs(y)<2*q+t:
        # Reserve a straight web of one thickness. The stock flat pattern
        # cannot track two cylinders that share a tangent with no planar web.
        angle=math.degrees(math.acos((2*q-abs(y))/math.hypot(2*q,t))-math.atan2(t,2*q))
    if not 0<angle<=90:
        raise ValueError('Kademe açısı 0 ile 90 derece arasında olmalı.')
    alpha=math.radians(angle)
    middle=(abs(y)-2*q*(1-math.cos(alpha)))/math.sin(alpha)
    if middle< -1e-6:
        raise ValueError('Bu çift büküm için yarıçapı veya açıyı azaltın.')
    extra=x-2*q*math.sin(alpha)-middle*math.cos(alpha)
    fraction={'Birinci':0.,'İkinci':1.,'Orta':.5}[p['anchor']]
    return extra*fraction,extra*(1-fraction),[('bend',sign*angle,r),
                                             ('straight',max(middle,0)),('bend',-sign*angle,r)]


def resize(shape,frame,dist,t):
    if abs(dist)<1e-7:
        return shape
    a,b,n,u=frame
    top=mul(n,t/2)
    a,b=add(a,top),add(b,top)
    if dist<0:
        tool=sm._trim_back(a,b,n,u,t,-dist)[0]
        op='cut'
    else:
        tool=sm._walk(a,b,n,u,t,[('straight',dist)])[0]
        op='join'
    result=k.boolean(shape,tool,op)
    expected=precise_volume(shape)+length(sub(b,a))*dist*t
    if abs(precise_volume(result)-expected)>max(1e-4,abs(dist)*1e-6):
        raise ValueError('Kenar uzatması veya kısaltması başka bir unsura çarpıyor.')
    return result


def rip_corner(shape,edge,t,mode,gap):
    from .geometry import plane,panel,straight
    sides=k.faces_beside(shape,edge)
    if not straight(edge) or len(sides)!=2 or not all(map(plane,sides)):
        raise ValueError('Birleşik iki düz duvarın dış dik köşesini seçin.')
    u,w=sorted([mul(k.face_normal(f),-1) for f in sides],key=lambda d:tuple(round(abs(c),6) for c in d),reverse=True)
    if abs(dot(u,w))>1e-6:
        raise ValueError('Duvarlar birbirine dik olmalı.')
    a,b=k.edge_ends(edge)
    axis=unit(sub(b,a))
    def at(x,y):
        return add(a,add(mul(u,x),mul(w,y)))
    def inside(x,y):
        return k.point_inside(shape,add(at(x,y),mul(sub(b,a),.5)))
    if not (inside(t/2,t/2) and inside(t/2,t*1.01) and inside(t*1.01,t/2)) or inside(t*1.01,t*1.01):
        raise ValueError('Kenar, seçilen kalınlıkta kapalı bir dış sac köşesi değil.')
    if mode=='İki taraf':
        path=[(0,0),(t+gap,0),(t+gap,t),(t,t),(t,t+gap),(0,t+gap)]
    elif mode=='Birinci':
        path=[(t,0),(t+gap,0),(t+gap,t),(t,t)]
    else:
        path=[(0,t),(t,t),(t,t+gap),(0,t+gap)]
    tool=k.extrude(panel([at(x,y) for x,y in path]),axis,length(sub(b,a)))
    result=validate(k.boolean(shape,tool,'cut'),None)
    if abs(precise_volume(shape)-precise_volume(tool)-precise_volume(result))>.0001:
        raise ValueError('Köşe kesimi duvar sınırını aşıyor.')
    return result


def apply(ctx,item,t,picked,size):
    if item.kind=='rip_corner':
        if len(picked)!=1:
            raise ValueError('Tek bir keskin dış köşe seçin.')
        body=ctx.require_body(item.name,picked[0])
        body.shape=rip_corner(body.shape,picked[0],t,item.settings['mode'],size('gap'))
        body.tags=None
        return
    if len(picked)!=2:
        raise ValueError('İki ayrı düz serbest kenar seçin.')
    b1,b2=(ctx.owner_of(e) for e in picked)
    if b1 is None or b2 is None:
        raise ValueError('Kenarların gövdeleri bulunamadı.')
    first,second=common(frame(b1.shape,picked[0],t),frame(b2.shape,picked[1],t))
    a,b,n,u=first
    c,e,m,w=second
    p=item.settings
    same=b1 is b2
    if item.kind=='overlap':
        if not same or abs(dot(u,w))>1e-6:
            raise ValueError('Aynı gövdenin dik köşesindeki iki duvarı seçin.')
        fraction=size('percent',True)/100
        if not 0<=fraction<=1:
            raise ValueError('Bindirme yüzdesi 0 ile 100 arasında olmalı.')
        gap=size('gap')
        x,y=dot(sub(c,a),u),dot(sub(a,c),w)
        if p.get('mode')=='Açık':
            delta=gap/math.sqrt(2) if p.get('basis')=='Mastar' else gap
            x,y=x-t/2-delta,y-t/2-delta
        elif p['flip']:
            x,y=x-t/2-gap,y+t*(fraction-.5)
        else:
            x,y=x+t*(fraction-.5),y-t/2-gap
        edits=sorted(((x,first),(y,second)),key=lambda pair:pair[0])
        shape=b1.shape
        for dist,side in edits:
            shape=resize(shape,side,dist,t)
        result=validate(k.unify_h(shape)[0])
    else:
        result=connect(b1.shape,b2.shape,first,second,t,p,size,same)
    b1.shape,b1.tags=result,None
    if not same:
        ctx.bodies.remove(b2)


def connect(shape1,shape2,first,second,t,p,size,same=False,full=None):
    a,b,n,u=first
    left,right,steps=between(first,second,t,0. if p['choice']=='Tam yarıçap' else size('radius'),p,size)
    if not p['trim'] and min(left,right)<-1e-6:
        raise ValueError('Kenarları kısaltmak gerekli. Kırpmayı açın veya yarıçapı azaltın.')
    sa=resize(shape1,first,min(left,0),t)
    sb=resize(sa if same else shape2,second,min(right,0),t)
    if full:
        sa=end_relief(sa,full[0],first,left,t,p,size)
        sb=end_relief(sb,full[1],second,right,t,p,size)
    base=[sb] if same else [sa,sb]
    start=add(mul(n,t/2),mul(u,min(left,0)))
    walk=[('straight',max(left,0))]+steps+[('straight',max(right,0))]
    strip=sm._walk(add(a,start),add(b,start),n,u,t,walk)
    parts=base+strip
    result=validate(k.unify_h(k.fuse_all(parts))[0])
    if abs(precise_volume(result)-sum(map(precise_volume,parts)))>1e-4:
        raise ValueError('Birleşme sırasında malzeme üst üste bindi.')
    return result


def end_relief(shape,whole,part,extension,t,p,size):
    if extension>1.e-6 or p['choice']=='Tam yarıçap':
        return shape
    a,b,n,out=part
    axis=unit(sub(b,a))
    lo,hi=sorted(dot(sub(x,a),axis) for x in whole[:2])
    for point,margin,direction in [(a,-lo,-1),(b,hi-length(sub(b,a)),1)]:
        if margin<=1.e-6:
            continue
        width=t if p.get('relief_rule','Sac kalınlığı')=='Sac kalınlığı' else size('relief')
        depth=t/2 if p.get('relief_rule','Sac kalınlığı')=='Sac kalınlığı' else size('relief_depth')
        if margin<width-1.e-6:
            raise ValueError('Yüzün uç payı rahatlatma genişliğinden küçük.')
        start=add(point,mul(n,t/2))
        end=add(start,mul(axis,direction*width))
        cutter=sm._trim_back(start,end,n,out,t,depth-extension)[0]
        shape=k.boolean(shape,cutter,'cut')
    return shape
