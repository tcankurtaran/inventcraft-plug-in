"""Punch a developed profile by deforming its cutting volume around a local bend."""
import math
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Ax3,gp_Trsf
from inventcraft.core import kernel as k,warp
from .geometry import add,sub,mul,dot,plane,precise_volume,validate
from . import forming,stamps


def pose(shape,p,x,n,angle):
    tr=gp_Trsf()
    tr.SetTransformation(gp_Ax3(k.pnt(p),k.direction(n),k.direction(x)))
    s=BRepBuilderAPI_Transform(shape,tr.Inverted(),True).Shape()
    return k.rotate(s,p,n,angle) if angle else s


def cutter(row,t,extra):
    from .tools import prismatic
    if row.get('join') or not row.get('cut'):
        raise ValueError('Bükümü geçen işlem için düz kesici seçin.')
    if not math.isclose(row['t'],t,abs_tol=1.e-6):
        raise ValueError('Kesiciyi sac kalınlığına uyarlayın.')
    shape=stamps.decode(row['cut'])
    return k.translate(prismatic(shape,t,t+extra*2),(0,0,extra))


def crossed(ctx,item,row,t,points,x,n,angle,sketch):
    if len(ctx.live)!=1:
        raise ValueError('Büküm üzerinden zımbalamak için tek bir sac seçin.')
    source=ctx.require_shape(item.name)
    bases=[f for f in k.faces(source) if plane(f) and dot(k.face_normal(f),n)>.999999
           and abs(dot(sub(k.shape_centre(f),points[0]),n))<1.e-5]
    if not bases:
        raise ValueError('Merkez eskizini sabit sac yüzünde oluşturun. Normal yönünü kontrol edin.')
    base=min(bases,key=lambda f:sum(k.distance_to_point(f,p) for p in points))
    from . import pairing
    table=item.settings.get('table')
    pair=pairing.active(ctx.curves)
    if pair:
        opened,moves=pairing.develop(pair,source,[base],table)
    else:
        opened,moves=forming.develop(source,[base],t,ctx.k_factor,table)
    # Check that the exact tool, including its complete width, fits inside the blank.
    stamped=stamps.place(opened,row,points,x,n,angle,t)
    if row.get('join'):
        if len(moves)!=1 or pair or moves[0].get('reference'):
            raise ValueError('Form zımbası için tek bükümlü standart bir levha seçin.')
        from .die_warp import fold
        m=moves[0]
        for p in points:
            tool=pose(stamps.decode(row.get('cut') or row['join']),p,x,n,angle)
            lo,hi=bounds(tool,m['toward'],m['start'])
            if hi<1.e-6 or lo>m['info']['allowance']-1.e-6:
                raise ValueError('Form bükümü kesmiyor. Düz yüz için büküm seçeneğini kaldırın.')
        ctx.live[0].shape=fold(stamped,m)
        ctx.live[0].tags=None
        return
    tool=cutter(row,t,0.)
    output=source
    for p in points:
        exact=pose(tool,p,x,n,angle)
        axes=[]
        for m in moves:
            axis=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
            lo,hi=bounds(exact,m['toward'],m['start'])
            if hi<1.e-6:
                continue
            a,b=bounds(exact,m['along'],m['a'])
            width=dot(sub(m['b'],m['a']),m['along'])
            if a>max(width,0) or b<min(width,0):
                continue
            if lo>axis.length-1.e-6 or a<min(0,width)-1.e-5 or b>max(0,width)+1.e-5:
                raise ValueError('Zımba tek büküm bandının uzunluğu içinde kalmalı.')
            axes.append(axis)
        if len(axes)!=1:
            raise ValueError('Her zımba tek bir büküm bandını kesmeli.')
        axis=axes[0]
        expected=swept_volume(exact,axis,n,t)
        # The cutter must protrude on both sides. Coplanar swept caps can leave
        # spurious fragments on a curved wall, particularly on rotated slots.
        offset=min(.075*t,.1*min(m['info']['radius'] for m in moves))
        extended=pose(cutter(row,t,offset),p,x,n,angle)
        bent=warp.carry(extended,axis)[0]
        candidate=validate(k.boolean(output,bent,'cut'))
        loss=precise_volume(output)-precise_volume(candidate)
        if not math.isfinite(loss) or loss<=1.e-6 or abs(loss-expected)>max(.001,expected*1.e-5):
            raise ValueError('Bükümdeki kesim hacmi beklenen zımba ile uyuşmuyor.')
        output=candidate
    ctx.live[0].shape=output
    ctx.live[0].tags=None


def swept_volume(tool,axis,n,t):
    # For an extrusion the integral over thickness is exact at its mid-plane.
    # The length along the bend then scales by R_mid / R_neutral.
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from .geometry import panel
    length=axis.length
    along=tuple(axis.t)
    u=tuple(axis.u)
    up=tuple(axis.n)
    zero=tuple(axis.o)
    a,b=bounds(tool,along,zero)
    low,high=bounds(tool,up,zero)
    if abs(high-low-t)>1.e-5 or abs(dot(n,up))<.999999:
        raise ValueError('Zımba ekseni bükümün sabit yüzüne dik olmalı.')
    base=add(zero,mul(up,low-t))
    def at(x,y):
        return add(base,add(mul(along,x),mul(u,y)))
    area=panel([at(a-1,0),at(b+1,0),at(b+1,length),at(a-1,length)])
    overlap=BRepAlgoAPI_Common(tool,k.extrude(area,up,3*t))
    if not overlap.IsDone():
        raise ValueError('Zımbanın bükümde kalan alanı hesaplanamadı.')
    web=sum(precise_volume(s) for s in k.solids(overlap.Shape()))
    if web<1.e-6:
        raise ValueError('Zımba büküm bandını kesmiyor.')
    return precise_volume(tool)-web*(low+high)*.5/axis.r


def bounds(shape,direction,origin):
    from .pairing import local_box
    from .geometry import cross,unit
    z=(0,0,1) if abs(direction[2])<.9 else (1,0,0)
    n=unit(cross(direction,z))
    box=local_box(shape,origin,n,direction)
    return box[0],box[3]

def punch_blank(flat,row,x,y,side,angle):
    """Restore exact circles/arcs from the die instead of flattening fitted splines."""
    t=flat.thickness
    local=cutter(row,t,.075*t)
    z=0 if side>0 else -t
    tool=pose(local,(x,y,z),(1,0,0),(0,0,side),angle*side)
    before=flat.solid
    result=validate(k.boolean(before,tool,'cut'))
    amount=precise_volume(before)-precise_volume(result)
    if abs(amount-precise_volume(stamps.decode(row['cut'])))>.001:
        raise ValueError('Açınımda zımba kesimi sac sınırını aşıyor.')
    if not hasattr(flat,'_centre_material'):
        flat._centre_material=flat.outline()
    flat.solid=result
    flat.faces=[f for f in k.faces(result) if plane(f) and k.face_normal(f)[2]>.99999
                and abs(k.shape_centre(f)[2])<1.e-6]
    if not flat.faces or abs(sum(k.face_area(f) for f in flat.faces)*t-precise_volume(result))>.001:
        raise ValueError('Kesimden sonra tek kalınlıklı açınım elde edilemedi.')



def form_blank(flat,row,x,y,side,angle):
    z=0 if side>0 else -flat.thickness
    base=getattr(flat,'_formed_blank',flat.solid)
    shape=stamps.place(base,row,[(x,y,z)],(1,0,0),(0,0,side),angle*side,flat.thickness)
    flat._formed_blank=shape
    panels=[f for f in k.faces(shape) if plane(f) and k.face_normal(f)[2]>.999999 and
            abs(k.shape_centre(f)[2])<1.e-5]
    if not panels:
        raise ValueError('Form sonrası teğet sınırları doğrulanamadı.')
    flat._tangent_material=k.compound(panels)
