"""Recover cut edges from axially symmetric drawn holes on imported blanks.

A circular opening in the base skin can be a shoulder. Only a complete
annular chain joining both skins through a cylindrical neck is accepted.
"""
import math
from collections import defaultdict
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder
from inventcraft.core import dxf,kernel as k

EPS=1.e-5


def ring(edge):
    c=dxf.BRepAdaptor_Curve(edge)
    if c.GetType()!=dxf.GeomAbs_CurveType.GeomAbs_Circle:
        return
    circle=c.Circle()
    if abs(circle.Axis().Direction().Z())<.99999999:
        return
    x,y,z=circle.Location().Coord()
    return (x,y),circle.Radius(),z,c.LastParameter()-c.FirstParameter()


def require(ok):
    if not ok:
        raise ValueError('Formlu sacda kesim çapı tek anlamlı değil. Kabartma sınırı delik olarak yazılamaz.')


def trace(shape,centre,t,geometry):
    nodes=[]
    adj=defaultdict(list)
    through=[]
    def index(r,z):
        for i,(radius,level,_) in enumerate(nodes):
            if abs(radius-r)<EPS and abs(level-z)<EPS:
                return i
        nodes.append((r,z,False))
        return len(nodes)-1
    for face,edges in geometry:
        turns=defaultdict(float)
        full=set()
        for xy,r,z,angle in edges:
            if math.dist(xy,centre)<EPS:
                i=index(r,z)
                turns[i]+=angle
                if abs(angle-math.tau)<EPS:
                    full.add(i)
        if not turns:
            continue
        require(all(abs(angle-math.tau)<EPS for angle in turns.values()))
        for i in full:
            nodes[i]=(*nodes[i][:2],True)
        if len(turns)==1:  # base surface
            continue
        require(len(turns)==2)
        a,b=turns
        adj[a].append(b)
        adj[b].append(a)
        ra,za,_=nodes[a]
        rb,zb,_=nodes[b]
        if abs(ra-rb)<EPS and abs(abs(za-zb)-t)<EPS and BRepAdaptor_Surface(face).GetType()==GeomAbs_Cylinder:
            through.append((a,b))
    ends=[i for i in adj if len(adj[i])==1]
    require(len(ends)==2 and len(through)==1 and all(len(v)<=2 for v in adj.values()))
    start,finish=sorted(ends,key=lambda i:-nodes[i][1])
    require(abs(nodes[start][1])<EPS and abs(nodes[finish][1]+t)<EPS)
    order=[start]
    while order[-1]!=finish:
        nxt=[i for i in adj[order[-1]] if i not in order]
        require(len(nxt)==1)
        order.append(nxt[0])
    require(len(order)==len(nodes))
    a,b=sorted(order.index(i) for i in through[0])
    require(b==a+1 and a>0 and b<len(order)-1)
    radius=nodes[order[a]][0]
    require(all(nodes[i][0]>radius+EPS for i in order[:a]+order[b+1:]))
    require(not k.point_inside(shape,(*centre,-t/2)))
    def radii(path):
        # Unfold can split a conical wall at the stock plane. Ignore only
        # those split arcs. The actual die edges are unbroken rings.
        return [nodes[i][0] for i in path if nodes[i][2]]
    require(nodes[start][2] and nodes[finish][2])
    return dict(centre=centre,up=nodes[order[a]][1]>nodes[order[b]][1],outer=nodes[start][0],cut=radius,
                front=radii(order[:a]),back=radii(order[b+1:]))


def recover(flat):
    shape=flat.solid
    t=flat.thickness
    box=k.exact_bounding_box(shape)
    if box[5]-box[2]<=t+EPS:
        return []
    geometry=[]
    centres=[]
    for face in k.faces(shape):
        edges=[v for e in k.edges(face) if (v:=ring(e)) is not None]
        geometry.append((face,edges))
        for xy,r,z,angle in edges:
            if (z>EPS or z<-t-EPS) and not any(math.dist(xy,p)<EPS for p in centres):
                centres.append(xy)
    require(centres)
    return [trace(shape,p,t,geometry) for p in centres]


def write(sheet,edge,layer,pending,origin,iv):
    if not pending or layer!='IV_INTERIOR_PROFILES':
        return False
    info=ring(edge)
    if not info:
        return False
    xy,r,_,angle=info
    for record in pending:
        if math.dist(xy,record['centre'])>EPS:
            continue
        require(abs(angle-math.tau)<EPS and abs(r-record['outer'])<EPS)
        ctr=(xy[0]-origin[0],xy[1]-origin[1])
        sheet.circle(ctr,record['cut'],layer if iv else 'OUTER_PROFILE')
        if iv:
            from .layers import point
            up=record['up']
            point(sheet,ctr,'IV_TOOL_CENTER_DOWN' if up else 'IV_TOOL_CENTER')
            for side,name in (('front','IV_FEATURE_PROFILES'),('back','IV_FEATURE_PROFILES_DOWN')):
                for radius in record[side]:
                    sheet.circle(ctr,radius,name)
        pending.remove(record)
        return True
    return False
