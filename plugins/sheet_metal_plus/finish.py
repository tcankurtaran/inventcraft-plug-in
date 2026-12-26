"""Explicit manufacturing-side and round mitre options for the finished DXF."""
import math
from inventcraft.core import dxf
from .geometry import add,sub,mul,dot,unit
from . import layers

OUT='IV_OUTER_PROFILE'
EPS=1.e-5


def corner(items,radius,flat):
    # Imported three-bend mitres can end with two runs of projected splines
    # terminating at a straight bend band. The folded solid alone does not
    # specify the relief style. Only round it at an explicit user radius.
    segments={}
    for i,it in enumerate(items):
        if it[1]!=OUT:
            continue
        if it[0]=='line':
            segments[i]=it[2:4]
        elif it[0]=='lwpolyline' and not it[3] and len(it[2])==2:
            segments[i]=it[2]
    def arm(i,pt):
        used=[i]
        for step in range(6):
            links=[(j,v) for j,ends in segments.items() if j not in used
                   for u,v in (ends,ends[::-1]) if math.dist(pt,u)<EPS]
            if len(links)!=1:
                return
            j,v=links[0]
            used.append(j)
            if items[j][0]=='line':
                return (used[1:],pt,v) if step else None
            pt=v
    guides=[]
    replaced={}
    for i,(a,b) in segments.items():
        if items[i][0]!='line':
            continue
        w=math.dist(a,b)
        if w<EPS or not any(abs(m['allowance']-w)<EPS and abs(m['angle']-90)<EPS
                            for m in flat.bend_info if 'allowance' in m and 'angle' in m):
            continue
        left,right=arm(i,a),arm(i,b)
        if not left or not right:
            continue
        ls,p,pl=left
        rs,q,qr=right
        if len(set(ls+rs))!=len(ls+rs):
            continue
        # Local frame from the central bridge towards the opening.
        axis=unit(sub(b,a))
        mid=mul(add(a,b),.5)
        foot=mul(add(p,q),.5)
        if math.dist(foot,mid)<EPS:
            continue
        n=unit(sub(foot,mid))
        half=math.dist(p,q)/2
        if (abs(dot(axis,n))>EPS or dot(unit(sub(q,p)),axis)<1-EPS or
                abs(math.dist(foot,mid)-w)>EPS or half<=w/2 or half>w*2):
            continue
        if math.dist(unit(sub(pl,p)),unit(sub(n,axis)))>EPS or math.dist(unit(sub(qr,q)),unit(add(n,axis)))>EPS:
            continue
        if radius/math.sqrt(2)>=half-EPS:
            raise ValueError('Gönye yarıçapı kesim aralığını aşıyor.')
        centre=add(foot,mul(n,radius*math.sqrt(2)-half))
        c=add(centre,mul(unit(sub(mul(n,-1),axis)),radius))
        e=add(centre,mul(unit(sub(axis,n)),radius))
        def angle(pt):
            return math.degrees(math.atan2(pt[1]-centre[1],pt[0]-centre[0]))
        start,end=angle(c),angle(e)
        if (end-start)%360>180:
            start,end=end,start
        if any(k in replaced for k in [i]+ls+rs):
            raise ValueError('Gönye geçişleri aynı kenarı kullanıyor.')
        replaced.update({k:None for k in ls+rs})
        replaced[ls[-1]]=('line',OUT,pl,c)
        replaced[rs[-1]]=('line',OUT,e,qr)
        guides.append((mid,axis,n,centre,w,half,radius))
        replaced[i]=('arc',OUT,centre,radius,start,end)
    if not replaced:
        raise ValueError('Dik ve simetrik bir gönye geçişi bulunamadı. Gönye R alanını sıfırlayın.')
    return replaced,guides


def ends(sheet,guides):
    """Finish centre lines on the new contour, tangents on adjacent bands."""
    def extend(pt,other,layer):
        for mid,u,n,centre,w,half,r in guides:
            rel=sub(pt,mid)
            x,y=dot(rel,u),dot(rel,n)
            if abs(x)>half+EPS or abs(y)>w+EPS:
                continue
            direction=unit(sub(other,pt))
            if layer=='IV_TANGENT':
                if abs(y)<EPS and abs(dot(direction,u))>1-EPS and abs(x)>w/2:
                    return add(mid,mul(u,math.copysign(w/2,x)))
            elif math.dist(pt,mid)<EPS and dot(direction,n)<-1+EPS:
                return sub(centre,mul(n,r))
            elif abs(y-w/2)<EPS and abs(dot(direction,u))>1-EPS and abs(x)>w/2:
                # At the bend centre, intersect the 45 degree flank or
                # the tangent arc, depending on the selected radius.
                depth=dot(sub(centre,mid),n)-y
                if depth>r+EPS:
                    raise ValueError('Gönye yayı büküm eksenini kesmiyor. Daha küçük R seçin.')
                offset=math.sqrt(max(0,r*r-depth*depth)) if depth>=r/math.sqrt(2) else half-w/2
                return add(add(mid,mul(n,y)),mul(u,math.copysign(offset,x)))
        return pt
    changes={}
    for i,(kind,name,*values) in enumerate(sheet.items):
        if kind=='line' and name in ('IV_TANGENT','IV_BEND','IV_BEND_DOWN'):
            a,b=values
            changes[i]=(kind,name,extend(a,b,name),extend(b,a,name))
    return redraw(sheet,changes)


def redraw(sheet,replace=None,reverse=False):
    result=dxf.DxfDocument('mm')
    result.stock=sheet.stock
    sides={}
    for name in ('IV_BEND','IV_FEATURE_PROFILES','IV_TOOL_CENTER'):
        sides[name]=name+'_DOWN'
        sides[name+'_DOWN']=name
    def at(p):
        return (sheet.stock[0]-p[0],p[1]) if reverse else p
    for i,original in enumerate(sheet.items):
        item=replace.get(i,original) if replace else original
        if not item:
            continue
        typ,layer,p,*args=item
        if reverse:
            layer=sides.get(layer,layer)
        if typ=='line':
            result.line(at(p),at(args[0]),layer)
        elif typ=='circle':
            result.circle(at(p),args[0],layer)
        elif typ=='arc':
            radius,a,b=args
            if reverse:
                a,b=180-b,180-a
            result.arc(at(p),radius,a,b,layer)
        elif typ=='point':
            layers.point(result,at(p),layer)
        elif typ=='lwpolyline':
            result.polyline([at(v) for v in p],closed=args[0],layer=layer)
        else:
            raise ValueError('DXF eğri türü bu işlem için uygun değil.')
    if hasattr(sheet,'punch_display'):
        result.punch_display=sheet.punch_display
    return result
