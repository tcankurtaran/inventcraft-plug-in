"""Variable-size catalogue cutouts. Geometry in local millimetres."""
import math
from inventcraft.core import kernel as k
from .geometry import panel,unit,sub,straight,validate


NAMES={
    'angle':'Profile Angle (°)','inner_radius':'Inside Radius','outer_radius':'Outside Radius',
    'Hole_Diameter':'Head Diameter','Slot_Width':'Slot Width','Length':'Overall Length','Fillet':'Fillet Radius',
    'bottom_fillet':'Bottom Radius','top_fillet':'Top Radius','keyway_width':'Key Width',
    'diameter':'Shaft Diameter','keyway_depth':'Depth from Center','d2':'Tab Spacing',
    'connector_width':'Body Width','connector_height':'Body Height','fillet_radius':'Corner Radius',
    'hole_diameter':'Screw Diameter','hole_center_distance':'Center Distance',
    'small_hole_diameter':'Small Hole Diameter','small_hole_offset':'Small Hole Offset',
    'clearance_width':'Clearance Width','clearance_height':'Clearance Height',
    'clearance_fillet':'Clearance Radius','clearance_radius':'Clearance Radius',
}
FIELDS={
    'swc.ide':'d2',
    'curved slot.ide':'inner_radius outer_radius angle',
    'keyhole.ide':'Hole_Diameter Slot_Width Length Fillet',
    'keyway.ide':'diameter keyway_width keyway_depth top_fillet bottom_fillet',
}
for i in range(1,6):
    name='D-Sub connector'+(f' {i}' if i>1 else '')+'.ide'
    names='connector_width connector_height fillet_radius angle'
    if i!=5:
        names+=' hole_diameter hole_center_distance'
    if i in (2,4):
        names+=' small_hole_diameter small_hole_offset'
    if i in (3,4):
        names+=' clearance_width clearance_height '+('clearance_radius' if i==4 else 'clearance_fillet')
    FIELDS[name]=names
SCHEMA={file:tuple((NAMES[q],q) for q in keys.split()) for file,keys in FIELDS.items()}


def fillet(tool,r,pick=lambda x,y:True):
    selected=[]
    for edge in k.edges(tool):
        if not straight(edge):
            continue
        a,b=k.edge_ends(edge)
        if abs(unit(sub(a,b))[2])>.999999 and pick(*a[:2]):
            selected.append(edge)
    if len(selected)<2:
        raise ValueError('Geçiş için yeterli köşe yok.')
    return validate(k.fillet(tool,selected,r))


def make(name,values,t):
    def circle(r,x=0.,y=0.):
        return k.cylinder(r,t,(x,y,-t))
    def box(w,h,y=0.):
        return k.box(w,h,t,(-w/2,y-h/2,-t))
    def merge(*solids):
        return validate(k.unify_h(k.fuse_all(list(solids)))[0])
    if name=='curved slot.ide':
        inner,outer,angle=values
        if outer-inner<.0001 or angle>=360.:
            raise ValueError('Dış yarıçap içten büyük, açı 360° altında olmalı.')
        profile=panel([(inner,0,0),(inner,0,-t),(outer,0,-t),(outer,0,0)])
        tool=k.revolve(profile,(0,0,0),(0,0,1),angle)
        return k.rotate(tool,(0,0,0),(0,0,1),90-angle)
    if name=='keyhole.ide':
        head,width,total,r=values
        if width>=head or total<=head+width/2:
            raise ValueError('Baş çapı kanal eninden büyük olmalı. Toplam boyu kontrol edin.')
        y=total/2-head/2
        low=-total/2+width/2
        solid=merge(circle(head/2,0,y),circle(width/2,0,low),box(width,y-low,(y+low)/2))
        return fillet(solid,r,lambda x,z:low+1.e-6<z<y-1.e-6)
    if name=='keyway.ide':
        d,w,h,upper,lower=values
        if d/2<=math.hypot(h,w/2) or w<=2*lower:
            raise ValueError('Kama kanalını çap ve köşe yarıçaplarına göre küçültün.')
        raw=k.boolean(circle(d/2),box(w,d,h+d/2),'cut')
        bottom=fillet(raw,lower,lambda x,y:abs(y-h)<1.e-5)
        return fillet(bottom,upper,lambda x,y:y>h+lower+1.e-5)
    if name=='swc.ide':
        return switch(values[0],t)
    p=dict(zip(FIELDS[name].split(),values))
    w,h,r=p['connector_width'],p['connector_height'],p['fillet_radius']
    angle=math.radians(p['angle'])
    if angle>=math.pi/2 or h<=2*r or w/2-r<=(h-2*r)*math.tan(angle):
        raise ValueError('D-Sub eğimi veya köşe çapı gövdeye sığmıyor.')
    y=h/2+r*math.sin(angle)
    a=w/2-r+r*math.tan(math.pi/4+angle/2)
    b=a-h*math.tan(angle)
    profile=panel([(a,y,0),(-a,y,0),(-b,y-h,0),(b,y-h,0)])
    core=fillet(k.extrude(profile,(0,0,-1),t),r)
    if 'clearance_width' in p:
        span=p['clearance_width']
        height=p['clearance_height']
        radius=p.get('clearance_fillet',p.get('clearance_radius'))
        if min(span,height)<=2*radius or height<=h:
            raise ValueError('D-Sub açıklığının boyunu ve köşe yarıçapını kontrol edin.')
        core=merge(core,fillet(box(span,height),radius))
    if 'hole_diameter' not in p:
        return core
    solids=[core]
    for sign in (1,-1):
        x=sign*p['hole_center_distance']/2
        solids.append(circle(p['hole_diameter']/2,x))
        if 'small_hole_offset' in p:
            solids.append(circle(p['small_hole_diameter']/2,x+sign*p['small_hole_offset']))
    if any(k.distance_between(s,b)<1.e-5 for i,s in enumerate(solids) for b in solids[:i]):
        raise ValueError('D-Sub deliklerinden biri başka bir kesime taşıyor.')
    return k.compound(solids)


def switch(width,t):
    """The IDE's d2 drives the left lug. The 20.2 mm circle stays fixed."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
    from OCP.GC import GC_MakeArcOfCircle
    r=10.1
    a=math.sqrt(r*r-9.5**2)
    b=math.sqrt(r*r-2.5**2)
    x=r-width
    u=x+.6
    if not -r<u<-2.5:
        raise ValueError('SWC tırnak açıklığı takım sınırında değil.')
    y=math.sqrt(r*r-u*u)
    z=y-2*a
    if z>=0 or z<=-b or x>=-math.sqrt(r*r-z*z):
        raise ValueError('Sol tırnak geçerli bir kontur oluşturmuyor.')
    pts=[(2.5,-11.),(-2.5,-11.),(-2.5,-b),(-math.sqrt(r*r-z*z),z),
         (-math.sqrt(r*r-z*z),z+a-2.5),(x,z+a-2.5),(x,y-a+2.5),(u,y-a+2.5),
         (u,y),(9.5,a),(9.5,2.5),(r,2.5),(r,-2.5),(9.5,-2.5),(9.5,-a),(2.5,-b)]
    wire=BRepBuilderAPI_MakeWire()
    for i,(p,q) in enumerate(zip(pts,pts[1:]+pts[:1])):
        start,end=k.pnt((*p,0)),k.pnt((*q,0))
        if i in (2,8,14):
            scale=r/math.hypot(p[0]+q[0],p[1]+q[1])
            mid=k.pnt(((p[0]+q[0])*scale,(p[1]+q[1])*scale,0))
            wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(start,mid,end).Value()).Edge())
        else:
            wire.Add(BRepBuilderAPI_MakeEdge(start,end).Edge())
    return k.extrude(BRepBuilderAPI_MakeFace(wire.Wire(),True).Face(),(0,0,-1),t)
