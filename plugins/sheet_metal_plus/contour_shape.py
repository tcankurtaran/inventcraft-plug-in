"""Profile-based sheet stock and side-plane extensions for Contour Flange."""
from inventcraft.core import features as F, kernel as k, sheetmetal as sm
from .geometry import add, sub, mul, dot, cross, unit, length, validate, precise_volume, plane
from .contours import path, section


def verify(doc,p,edges,limits):
    op=p['operation']
    if op not in ('edge','join','new') or p['direction'] not in ('positive','negative','symmetric'):
        raise ValueError('Choose an operation and a width direction.')
    if (op=='edge') != bool(edges) or (op!='edge' and limits):
        raise ValueError('Select the edges to join or choose New Solid.')
    if p['extension'] not in ('aligned','perpendicular'):
        raise ValueError('Choose a bend extension.')
    if op=='edge':
        if p['extension']=='aligned' and (len(edges)!=1 or p['span']!='Tam kenar'):
            raise ValueError('Aligned extension requires a single full edge.')
        if p['body']:
            body=next((b for b in doc.bodies if b.name==p['body'] and b.valid),None)
            if not body or any(not any(e.IsSame(x) for x in k.edges(body.shape)) for e in edges):
                raise ValueError('Select all edges on the chosen solid.')
    if op=='join' and not any(b.name==p['body'] and b.valid for b in doc.bodies):
        raise ValueError('Select a solid to join.')
    table=p.get('table')
    if table:
        from .tables import owner
        if owner(doc):
            raise ValueError('The existing corner controls the unfold rule. Choose Follow Defaults.')
        if table.get('method')=='k' and not 0 < float(table['factor']) < 1:
            raise ValueError('K Factor must be between 0 and 1.')


def outer_edges(face):
    from OCP.BRepTools import BRepTools
    if not plane(face):
        raise ValueError('Select a planar face for Loop.')
    wire=BRepTools.OuterWire_s(face)
    edges=list(k.edges(wire))
    if not edges or not all(sm._is_line(e) for e in edges):
        raise ValueError('Loop needs a straight-sided outer contour.')
    return edges


def stock(sketch,p,t,r,width):
    """Walk the upper skin of the strip. The width always follows the sketch normal."""
    rows=path(sketch,p['reverse'])
    a,b,c,sign=rows[0]
    axis=unit(sketch.plane.normal)
    def tangent(row):
        x,y,center,s=row
        return unit(sub(y,x)) if center is None else unit(cross(mul(axis,s),sub(x,center)))
    first=tangent(rows[0])
    # The first change of direction defines the inside even for a reversed sketch.
    side=unit(cross(axis,first))
    for row in rows:
        direction=tangent(row)
        change=dot(direction,side)
        if abs(change)>1.e-7 or row[2] is not None:
            if (change if abs(change)>1.e-7 else row[3])<0:
                side=mul(side,-1)
            break
    depth={'İç':0.,'Orta':t/2,'Dış':t}[p['skin']]
    start=add(a,mul(side,depth))
    _,steps=section(sketch,side,first,t,r,dict(p,flip=False),free=True)
    lo={'positive':0.,'negative':-width,'symmetric':-width/2}[p['direction']]
    origin=add(start,mul(axis,lo))
    pieces=sm._walk(origin,add(origin,mul(axis,width)),side,first,t,steps)
    if not pieces:
        raise ValueError('Profile has no usable length.')
    shape=validate(k.fuse_all(pieces) if len(pieces)>1 else pieces[0])
    # Intersecting returns may otherwise produce a single apparently valid solid.
    total=sum(precise_volume(x) for x in pieces)
    if abs(precise_volume(shape)-total)>max(1.e-5,total*1.e-7):
        raise ValueError('The contour overlaps itself. Check the profile and radius.')
    return shape


def build(ctx,item,t,size):
    p=item.settings
    sketch=ctx.sketches.get(item.sources[0])
    if sketch is None:
        raise ValueError('Contour Flange profile is missing or suppressed.')
    tool=stock(sketch,p,t,size('radius'),size('width'))
    if p['operation']=='new':
        ctx.apply(tool,F.NEW_BODY,item.id)
    elif p['operation']=='join':
        target=ctx.body(p['body'])
        if not target or not target.valid:
            raise ValueError('The selected solid is unavailable.')
        before=precise_volume(target.shape)
        ctx.apply(tool,F.JOIN,item.id,targets=[p['body']])
        validate(target.shape)
        if precise_volume(target.shape)<=before+1.e-7:
            raise ValueError('The contour adds no material to the selected solid.')
    else:
        raise ValueError('Unknown contour operation.')


def aligned(shape,edge,info,t):
    """Continue the two planar end faces across a full flange, including the bend."""
    from .edges import attach,trim_blank
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    a,b,n,out,_,_,d,_,back,steps,_=info
    def slope(point):
        slopes=[]
        for other in k.edges(shape):
            if edge.IsSame(other) or not sm._is_line(other):
                continue
            x,y=sm.edge_ends_ordered(other)
            if length(sub(x,point))<1.e-5:
                u=sub(y,x)
            elif length(sub(y,point))<1.e-5:
                u=sub(x,y)
            else:
                continue
            if abs(dot(u,n))<1.e-6 and dot(u,out)<-1.e-6:
                slopes.append(dot(u,d)/dot(u,out))
        if len(slopes)!=1:
            raise ValueError('Aligned extension needs a single straight side at each end.')
        return slopes[0]
    left,right=slope(a),slope(b)
    if max(abs(left),abs(right))<1.e-8:
        trimmed,x,y=trim_blank(shape,t,info)
        return attach(trimmed,k.fuse_all(sm._walk(x,y,n,out,t,steps)))
    # Extend the raw stock beyond both side planes, then cut at the actual side planes.
    reach=back+sum(row[1] if row[0]=='straight' else 2*(row[2]+t) for row in steps)
    pad=reach*max(abs(left),abs(right))+t
    x=add(sub(a,mul(d,pad)),mul(out,-back))
    y=add(add(b,mul(d,pad)),mul(out,-back))
    raw=k.fuse_all(sm._walk(x,y,n,out,t,steps))
    trimmed=shape
    if back>1.e-7:
        # Clip the trimming tool as well, to leave neighbouring material intact.
        cut=sm._trim_back(sub(a,mul(d,pad)),add(b,mul(d,pad)),n,out,t,back)[0]
    extent=6*(length(sub(x,y))+reach+t)
    for point,s,sign in ((a,left,1),(b,right,-1)):
        inside=mul(unit(sub(d,mul(out,s))),sign)
        block=sm._mitre_block(point,inside,extent)
        # Use an exact plane cut. Scaling a clipping block to heal a tangent
        # boolean would shift the side face and open the joint.
        raw=validate(BRepAlgoAPI_Cut(raw,block).Shape())
        if back>1.e-7:
            cut=validate(BRepAlgoAPI_Cut(cut,block).Shape())
    if back>1.e-7:
        trimmed=k.boolean(shape,cut,'cut')
    return attach(trimmed,validate(raw))
