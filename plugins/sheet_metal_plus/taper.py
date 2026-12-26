"""Sheet-face transitions with different widths at the two bend tangencies."""
import math
from inventcraft.core import kernel as k,warp
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakeEdge
from OCP.Geom import Geom_BezierCurve
from OCP.TColgp import TColgp_Array1OfPnt
from .geometry import add,sub,mul,dot,unit,length,straight,validate
from . import pairing,bridge
from .transfer import encode


def factors(back,ba,slope):
    """Normalized cubic for a straight parent side and a taper.

    Inventor 2017's outgoing tangent aims at the point ten millimetres
    along the continuing edge, as measured on both skins. Each handle
    length is half the chord minus a sixth of its tangent projection.
    """
    travel=10./math.hypot(1.,slope)
    first=back*slope/ba
    last=(back+travel)*slope/(ba+travel)
    length=math.hypot(1.,first)
    norm=math.hypot(1.,last)
    a=length/2-1/6
    b=(length/2-(1+first*last)/(6*norm))/norm
    return a,b,b*last/first


def section(origin,d,out,n,t,lines):
    def pt(x,y):
        return k.pnt(add(origin,add(mul(d,x),mul(out,y))))
    wire=BRepBuilderAPI_MakeWire()
    for seg in lines:
        points=[pt(*v) for v in seg]
        if len(points)==2:
            if points[0].Distance(points[1])<1.e-7:
                continue
            edge=BRepBuilderAPI_MakeEdge(*points)
        else:
            poles=TColgp_Array1OfPnt(1,len(points))
            for i,v in enumerate(points,1):
                poles.SetValue(i,v)
            edge=BRepBuilderAPI_MakeEdge(Geom_BezierCurve(poles))
        wire.Add(edge.Edge())
    return validate(k.extrude(BRepBuilderAPI_MakeFace(wire.Wire(),True).Face(),mul(n,-1),t))


def join(ctx,item,shape,solid,first,second,full,t,p,size):
    a,b,_,out=first
    c,e,_,w=second
    d=unit(sub(b,a))
    n=mul(w,-1)
    radius=size('radius')
    if abs(dot(n,out))>1.e-7 or not p['trim']:
        raise ValueError('Büküm geçişi için kırpmayı açın ve dik yüz kullanın.')
    if abs(length(sub(*full[1][:2]))-length(sub(b,a)))>1.e-6:
        raise ValueError('Profilin bağlantı kenarı mevcut kenar içinde kalmalı.')
    left,right,_=bridge.between(first,second,t,radius,p,size)
    if right>=-1.e-6 or left>=-1.e-6:
        raise ValueError('Geçiş için iki yüze de ulaşan bir büküm gerekli.')
    width=length(sub(b,a))
    vertices=[k.vertex_point(v) for v in k.vertices(solid)]
    end=[(dot(sub(v,c),d),dot(sub(v,c),n)) for v in vertices if dot(sub(v,c),n)>1.e-6]
    if (len(vertices)!=8 or len(end)!=4 or max(j for _,j in end)-min(j for _,j in end)>1.e-5
            or not all(straight(edge) for edge in k.edges(solid))):
        raise ValueError('Geçiş için üst kenarı tabana paralel dört çizgili bir profil çizin.')
    height=end[0][1]
    if height+right<1.e-5:
        raise ValueError('Büküm için profil yüksekliği yetersiz.')
    o=add(add(a,mul(n,t/2)),mul(out,left))
    box=pairing.local_box(shape,o,n,d)
    if box[2]<-t-1.e-5 or box[5]>1.e-5:
        raise ValueError('Geçiş ana levhası düz olmalı.')
    start=bridge.resize(shape,first,left,t)
    start=bridge.end_relief(start,full[0],first,left,t,p,size)
    r=radius+ctx.k_factor*t
    ba=math.pi*r/2
    tip=ba+height+right
    points=[(0.,min(x for x,_ in end)),(width,max(x for x,_ in end))]
    mode=p['transition']
    def blank(rule):
        chains=[]
        fillets=[]
        for x,stop in points:
            delta=stop-x
            offset=delta*(-right)/height
            y=ba+right
            wall=x+offset
            if abs(offset)<1.e-7:
                segments=[[(x,0.),(stop,tip)]]
            elif rule=='Yok (eğri)':
                j,h,g=factors(-right,ba,abs(delta)/height)
                segments=[[(x,0.),(x,ba*j),(wall-g*offset,ba*(1-h)),(wall,ba)],
                          [(wall,ba),(stop,tip)]]
            elif rule=='Düz çizgi':
                segments=[[(x,0.),(wall,ba)],[(wall,ba),(stop,tip)]]
            elif rule=='Büküme kadar':
                inner=max(x,wall) if x==0. else min(x,wall)
                segments=[[(inner,0.),(inner,ba)],[(inner,ba),(wall,ba)],[(wall,ba),(stop,tip)]]
            else:
                if y<0.:
                    raise ValueError('Kesişim ana sacın içinde kalıyor. Geçiş için düz çizgi seçin.')
                segments=[[(x,0.),(x,y)],[(x,y),(stop,tip)]]
                fillets.append(add(o,add(mul(d,x),mul(out,y))))
            chains.append(segments)
        west,east=chains
        loop=west+[[west[-1][-1],east[-1][-1]]]+[s[::-1] for s in east[::-1]]+[[east[0][0],west[0][0]]]
        extension=section(o,d,out,n,t,loop)
        panel=validate(k.unify_h(k.boolean(start,extension,'join'))[0])
        if rule=='Yay' and fillets:
            axis=[e for e in k.edges(panel) if any(
                  length(sub(k.edge_middle(e),sub(pt,mul(n,t/2))))<1.e-5 for pt in fillets)]
            if len(axis)!=len(fillets):
                raise ValueError('Geçiş yayı için teğet kenar bulunamadı.')
            panel=validate(k.fillet(panel,axis,size('arc_radius')))
        return panel,extension
    opened,extension=blank(mode)
    if mode not in ('Büküme kadar','Yok (eğri)'):
        _,extension=blank('Yok (eğri)')
    hinge=sub(o,mul(n,r-radius))
    bend=warp.Bend(hinge,d,out,n,r,math.pi/2)
    formed=validate(warp.carry(extension,bend)[0])
    folded=validate(k.unify_h(k.boolean(start,formed,'join'))[0])
    pad=max(abs(x-y) for x,y in points)+t
    # A partial-width wall must not cast bend marks onto the two
    # unbent remnants beyond the end reliefs.
    lo,hi=sorted(dot(sub(pt,a),d) for pt in full[0][:2])
    relief=t if p.get('relief_rule')=='Sac kalınlığı' else size('relief')
    before=pad if lo>=-1.e-6 else relief-1.e-5
    after=pad if hi<=width+1.e-6 else relief-1.e-5
    if mode=='Büküme kadar':
        before=-max(0.,points[0][1]*(-right)/height)
        after=min(0.,(points[1][1]-width)*(-right)/height)
    mid=add(o,mul(out,ba/2))
    line=dict(id=1,kind='line',a=sub(mid,mul(d,before)),b=add(mid,mul(d,width+after)),along=d,
              start=hinge,toward=out,up=n,radius=r,radians=math.pi/2,
              info=dict(radius=radius,angle=90.,allowance=ba,toward='front'))
    record=dict(kind='pair_record',key=item.id,opened=encode(opened),folded=encode(folded),
                geom=[o,d,out,n,ba],t=t,taper=line,multiple=bool(pairing.active(ctx.curves)))
    ctx.curves[item.id]=[record]
    return folded
