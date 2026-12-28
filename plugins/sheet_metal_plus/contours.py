"""Develop an open section into analytic straight and cylindrical pieces."""
import math
from inventcraft.core import kernel as k
from .geometry import add, sub, mul, unit, dot, length, cross


def path(sketch,reverse):
    loops,chains=k._chains(sketch)
    if loops or len(chains)!=1 or len(chains[0])!=sum(not e.construction for e in sketch.entities.values()):
        raise ValueError('Tek bir açık çizgi ve teğet yay zinciri gerekli.')
    def point(i):
        p=sketch.points[i]
        return sketch.plane.to_3d(p.x,p.y)
    def near(a,b):
        return length(sub(a,b))<1.e-5
    records=[]
    for i in chains[0]:
        ent=sketch.entities[i]
        if ent.kind not in ('line','arc'):
            raise ValueError('Yalnız doğru ve çember yayları kullanılabilir.')
        a,b=map(point,ent.points[-2:])
        if near(a,b):
            raise ValueError('Sıfır boylu parça veya kapalı yay var.')
        center=point(ent.points[0]) if ent.kind=='arc' else None
        records.append((a,b,center,1))
    def backwards(record):
        a,b,c,s=record
        return b,a,c,-s
    if len(records)>1 and any(near(records[0][0],x) for x in records[1][:2]):
        records[0]=backwards(records[0])
    for i in range(1,len(records)):
        if near(records[i-1][1],records[i][1]):
            records[i]=backwards(records[i])
        if not near(records[i-1][1],records[i][0]):
            raise ValueError('Kesit zincirinde boşluk var.')
    if reverse:
        records=[backwards(row) for row in reversed(records)]
    return records


def section(sketch,n,out,t,r,settings,*,free=False):
    """s is the distance of the drawing from the starting sheet's upper skin.

    Intersect the first sketch line with the parallel plane at depth s. The
    intercept extends that line by s/sin(angle). Each convex/concave corner
    then consumes its own tangent distance along the drawing. The physical
    bend always starts on the actual upper skin, not on the drawing.
    """
    s={'İç':0.,'Orta':t/2,'Dış':t}[settings['skin']]
    prev=out
    # Flip reflects the completed section about the sheet mid-plane.
    normal=cross(out,mul(n,-1) if settings.get('flip') else n)
    records=path(sketch,settings['reverse'])
    steps=[]
    back=0.
    def turn(a,b):
        return math.atan2(dot(cross(a,b),normal),dot(a,b))
    def offset(angle):
        return s if angle>0 else t-s
    for idx,(a,b,center,sign) in enumerate(records):
        if center is not None:
            u,v=sub(a,center),sub(b,center)
            if abs(length(u)-length(v))>1.e-5:
                raise ValueError('Yayın uç yarıçapları eşleşmiyor.')
            axis=mul(sketch.plane.normal,sign)
            tangent=unit(cross(axis,u))
            if dot(prev,tangent)<1-1.e-10:
                raise ValueError('Yayı kendisinden önceki doğrultuya teğet çizin.')
            sweep=math.atan2(dot(cross(u,v),axis),dot(u,v))%math.tau
            if dot(axis,normal)<0:
                sweep=-sweep
            radius=length(u)-offset(sweep)
            if radius<1.e-5:
                raise ValueError('Yay yarıçapı bu kalınlık ve profil yönü için yetersiz.')
            steps.append(('bend',math.degrees(sweep),radius))
            prev=unit(cross(axis,v))
            continue
        direction=unit(sub(b,a))
        angle=turn(prev,direction)
        run=length(sub(b,a))
        if abs(angle)>1.e-6:
            if abs(angle)>=math.pi-1.e-6:
                raise ValueError('Katlanan çizgiler üst üste geliyor.')
            dist=offset(angle)
            tangent=(r+dist)*math.tan(abs(angle)/2)
            if not idx:
                back=tangent+dist/math.tan(abs(angle))
                run+=dist/math.sin(abs(angle))
            else:
                if steps[-1][0]!='straight':
                    raise ValueError('Yayın devamındaki çizgi teğet olmalı.')
                steps[-1]=('straight',steps[-1][1]-tangent)
            run-=tangent
            steps.append(('bend',math.degrees(angle),r))
        steps.append(('straight',run))
        prev=direction
    if not free and not any(row[0]=='bend' for row in steps):
        raise ValueError('Kesitte bir büküm veya teğet yay gerekli.')
    if any(row[0]=='straight' and row[1]<-1.e-6 for row in steps):
        raise ValueError('Kesitin iki bükümü arasındaki boy yetersiz.')
    return back,steps


def multiple(shape,edges,ctx,item,t,size,limits):
    from inventcraft.core import sheetmetal as sm
    from .edges import edge_feature,trim_blank,attach
    p=item.settings
    if p['skin']=='Önceki sürüm' or limits or p['span'] in ('Yüzler arasında','Yüzden genişlik'):
        raise ValueError('Çoklu kenarda kesit yüzünü ve sayısal genişliği seçin.')
    sketch=ctx.sketches[item.sources[0]]
    # Selection sets may be enumerated in topological order. Use the
    # perpendicular edge nearest the start of the drawing for orientation.
    frames=[sm._sheet_edge(shape,e,t,p['flip']) for e in edges]
    start=path(sketch,p['reverse'])[0][0]
    def distance(frame):
        a,b,n,out=frame
        d=unit(sub(b,a))
        if abs(dot(d,sketch.plane.normal))<.999999:
            return math.inf
        return abs(dot(sub(start,a),out))
    primary=min(frames,key=distance)
    if not math.isfinite(distance(primary)):
        raise ValueError('Kesit düzlemi seçilen kenarlardan birine dik olmalı.')
    a,b,n,out=primary
    if any(dot(n,m)<.999999 or abs(dot(sub(c,a),n))>1.e-5 for c,_,m,_ in frames):
        raise ValueError('Kenarlıklar aynı düzlemde ve aynı sac tarafında olmalı.')
    back,steps=section(sketch,n,out,t,size('radius'),p)
    infos=[edge_feature(shape,e,ctx,item,t,size,(),(back,steps)) for e in edges]
    tools=[]
    mitres=[[] for _ in edges]
    if p['span']=='Tam kenar' and p['mitre']:
        mitres=sm.corner_mitres(edges,size('seam'))
    for info,planes in zip(infos,mitres):
        shape,a,b=trim_blank(shape,t,info)
        n,out,d=info[2],info[3],info[6]
        if not planes:
            tools.append(k.fuse_all(sm._walk(a,b,n,out,t,steps)))
            continue
        if steps[0][0]!='bend' or len(steps)<2:
            raise ValueError('Bitişik tam kenarlarda profil doğrudan bir bükümle başlamalı.')
        shared={i for i,_,_ in planes}
        if any(abs(abs(dot(d,away))-math.sqrt(.5))>1.e-5 for _,_,away in planes):
            raise ValueError('Gönye için dik kesişen levha kenarları seçin.')
        tools.append(mitred(a,b,n,out,t,back,steps,shared,size('seam')))
    for tool in tools:
        shape=attach(shape,tool)
    return shape


def mitred(a,b,n,out,t,back,steps,shared,gap):
    """A square end through the thickness, even on an oblique wall.

    x is distance outward from the edge in the section. The two reflected
    pieces require x + distance_from_end >= gap / sqrt(2). Trim to the
    innermost skin of each straight and take a constant trim on cylinders,
    which preserves a straight edge in the blank.
    """
    from inventcraft.core import sheetmetal as sm
    d=unit(sub(b,a))
    width=length(sub(b,a))
    space=gap/math.sqrt(2)
    pieces=[]
    angle=0.
    x=-back
    z=0.
    for idx,row in enumerate(steps):
        co,si=math.cos(angle),math.sin(angle)
        heading=add(mul(out,co),mul(n,si))
        up=sub(mul(n,co),mul(out,si))
        start=add(mul(out,x+back),mul(n,z))
        cut=False
        if row[0]=='bend':
            sweep=math.radians(row[1])
            distance=row[2] if sweep>0 else -row[2]-t
            cx=x-distance*si
            cz=z+distance*co
            last=angle+sweep
            low,high=sorted([angle,last])
            angles=[angle,last]+[math.pi/2+i*math.pi for i in range(
                math.ceil((low-math.pi/2)/math.pi),math.floor((high-math.pi/2)/math.pi)+1)]
            least=min(cx+rad*math.sin(j) for j in angles for rad in (distance,distance+t))
            trim=space-least if idx else max(back,-least)
            angle=last
            x=cx+distance*math.sin(angle)
            z=cz-distance*math.cos(angle)
        else:
            run=row[1]
            if run<1.e-7:
                continue
            near=space-x-min(0.,si*t)
            x+=co*run
            z+=si*run
            far=near-co*run
            cut=abs(near-far)>1.e-6
            trim=min(near,far)-1. if cut else near
            if max(near,far)*len(shared)>width-1.e-5:
                raise ValueError('Komşu profiller bu kenarı kapatıyor.')
        offsets=[trim if i in shared else 0. for i in range(2)]
        if sum(offsets)>width-1.e-5:
            raise ValueError('Kenar, komşu bükümlerin payı için kısa.')
        p=add(a,start)
        q=add(b,start)
        l,r=add(p,mul(d,offsets[0])),sub(q,mul(d,offsets[1]))
        strip=sm._walk(l,r,up,heading,t,[row])[0]
        if cut:
            for i in shared:
                inward=mul(d,-1 if i else 1)
                pt=add(q if i else p,mul(inward,near))
                away=unit(add(inward,mul(heading,co)))
                strip=k.boolean(strip,sm._mitre_block(pt,away),'cut')
        pieces.append(strip)
    return k.fuse_all(pieces)
