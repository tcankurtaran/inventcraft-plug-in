"""Map sheet material through its neutral surface. Only the v0.6.7 adapter uses
InventCraft's private tangent walk. The original document is never replayed.
"""
import math
from OCP.gp import gp_Ax3, gp_Trsf, gp_Dir, gp_Pnt, gp_Vec
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Surface
from inventcraft.core import sheetmetal as sm, kernel as k, warp
from .geometry import add, sub, mul, dot, unit, length, cross, plane, validate, precise_volume


def xyz(p):
    return p.X(),p.Y(),p.Z()


def transform(tr, p):
    return xyz(gp_Pnt(*p).Transformed(tr))


def axis(face):
    return BRepAdaptor_Surface(TopoDS.Face_s(face)).Cylinder().Axis()


def same_axis(a,b):
    return a.IsCoaxial(b,1e-6,1e-5) or a.IsCoaxial(b.Reversed(),1e-6,1e-5)


def world_frame(face):
    centre=k.point_on_face(face) or k.shape_centre(face)
    n=sm.face_normal(face,centre)
    x=unit(cross(n,(0,0,1) if abs(n[2])<0.9 else (1,0,0)))
    tr=gp_Trsf()
    tr.SetTransformation(gp_Ax3(gp_Pnt(*centre),gp_Dir(*n),gp_Dir(*x)))
    return tr.Inverted(),n


def bend_graph(body,base,n,t,factor,selected,panels=None,table=None,patches=None,layout=None):
    """Same breadth-first order as the 0.6.7 flat-pattern solver. Keep the
    direction across each hinge, including the side not encoded in flat_info.
    """
    engine=sm
    if table and table.get('ipt'):
        from .tables import provider
        engine=provider()
    found=sm._neighbours(body)
    queue=[(base,gp_Trsf())]
    seen=[base]
    moves=[]
    for face,where in queue:
        for edge in k.explore(face,TopAbs_EDGE):
            for adj in sm._faces_of(found,edge):
                if any(adj.IsSame(f) for f in seen) or not sm._tangent(found,face,adj,edge):
                    continue
                if plane(adj):
                    seen.append(adj)
                    queue.append((adj,where))
                    continue
                if sm._kind(adj)!=GeomAbs_Cylinder:
                    continue
                rule=factor if engine is sm else dict(table,fallback_k=factor)
                result=engine._unbend(body,found,face,adj,edge,where,t,rule)
                if result is None:
                    continue
                current=factor
                if engine is not sm:
                    info=result[-1]
                    current=(info['allowance']/math.radians(info['angle'])-info['radius'])/t
                elif table:
                    from .tables import factor_for
                    current=factor_for(table,t,result[-1]['radius'],result[-1]['angle'])
                    result=sm._unbend(body,found,face,adj,edge,where,t,current)
                children,tr,strip,(line,angle),info=result
                if patches is not None and engine is sm:
                    patches.append(strip)
                seen.append(adj)
                use=not selected or any(same_axis(axis(adj),axis(s)) for s in selected)
                if layout is not None and not use:
                    tr=where
                for child in children:
                    if not any(child.IsSame(f) for f in seen):
                        seen.append(child)
                        queue.append((child,tr))
                a,b=line
                direction=unit(sub(b,a))
                v=sub(a,transform(where,k.edge_middle(edge)))
                u=unit(sub(v,mul(direction,dot(v,direction))))
                front=info['toward']=='front'
                neutral=mul(n,-t*(current if front else 1-current))
                start=add(add(a,neutral),mul(u,-info['allowance']/2))
                radius=info['radius']+t*current
                if layout is not None:
                    n=unit(sub(transform(where,k.face_normal(face)),transform(where,(0.,0.,0.))))
                moves.append(dict(id=len(moves)+1,kind='line',a=a,b=b,start=start,along=direction,
                                  toward=u,up=n if front else mul(n,-1),radius=radius,
                                  radians=math.radians(angle),selected=use,info=info))
                if layout is not None:
                    layout.append((adj,where,strip,moves[-1]))
                if patches is not None and engine is not sm:
                    patches.append((strip,where,dict(moves[-1])))
    if selected and not all(any(same_axis(axis(f),axis(s)) for f in seen
                                if sm._kind(f)==GeomAbs_Cylinder) for s in selected):
        raise ValueError('Seçim sabit yüze bağlı bir büküm değil.')
    if panels is not None:
        panels.extend(queue)
    return moves


def local_carry(body,bend,m):
    """Move the branch touching this finite hinge. A neighbouring tray wall
    can cross the infinite bend plane without being part of this hinge."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    pieces=k.split_solid(body,m['start'],m['toward'])
    if len(pieces)<=2:
        return warp.carry(body,bend)[0],None
    center=mul(add(m['a'],m['b']),.5)
    a,b=(add(center,mul(m['along'],dot(sub(m[key],center),m['along']))) for key in ('a','b'))
    axis=BRepBuilderAPI_MakeEdge(gp_Pnt(*a),gp_Pnt(*b)).Edge()
    moving=[]
    result=[]
    for piece in pieces:
        if k.distance_between(piece,axis)<1.e-5:
            moving.append(piece)
            piece=warp.carry(piece,bend)[0]
        result.append(piece)
    if not moving:
        raise ValueError('Büküm bandında katlanacak malzeme yok.')
    bent=k.unify_h(k.fuse_all(result))[0]
    if abs(precise_volume(bent)-sum(precise_volume(p) for p in result))>.001:
        raise ValueError('Geri katlanan iki duvar üst üste biniyor.')
    return bent,moving


def carry(body, pending, numbers=None):
    """Fold outside-in. Update surviving axes when their entire parent moves."""
    keep=[dict(m) for m in pending]
    ids={m['id'] for m in keep}
    if numbers is None:
        numbers=ids
    if not numbers.issubset(ids):
        raise ValueError('Büküm numarası bu açmada bulunamadı.')
    for m in reversed(keep[:]):
        if m['id'] not in numbers:
            continue
        bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
        bent,moving=local_carry(body,bend,m)
        if not k.sound(bent):
            fixed=k.heal(bent)
            if abs(precise_volume(bent)-precise_volume(fixed))>1e-5:
                raise ValueError('Onarım hacim değişimine neden oldu.')
            bent=fixed
        body=validate(bent)
        keep.remove(m)
        for line in keep:
            levels=[float(bend.level(line[key])) for key in ('a','b')]
            if max(levels)<=1e-6:
                continue
            if moving and not any(k.distance_to_point(p,line[key])<1.e-5
                                  for p in moving for key in ('a','b')):
                continue
            if min(levels)<bend.length-1e-6:
                raise ValueError('Kesişen büküm bölgeleri. Bükümleri ayrı seçin.')
            tr=bend.rigid(bend.length)
            for key in ('start','a','b'):
                line[key]=transform(tr,line[key])
            for key in ('along','toward','up'):
                line[key]=xyz(gp_Vec(*line[key]).Transformed(tr))
    return body,keep


def same_hinge(a,b):
    return (abs(dot(a['along'],b['along']))>1-1e-9 and
            dot(a['toward'],b['toward'])>1-1e-9 and dot(a['up'],b['up'])>1-1e-9 and
            abs(a['radius']-b['radius'])<1e-6 and abs(a['radians']-b['radians'])<1e-7 and
            length(cross(sub(a['start'],b['start']),a['along']))<1e-5)


def develop(shape,picks,t,factor,table=None,webs=False):
    if len(k.solids(shape))!=1:
        raise ValueError('Açmak için tek bir sac gövde gerekli.')
    body=k.solids(shape)[0]
    bases=[p for p in picks if plane(p)]
    curved=[p for p in picks if sm._kind(p)==GeomAbs_Cylinder]
    if len(bases)>1 or len(bases)+len(curved)!=len(picks):
        raise ValueError('En fazla bir sabit düz yüz ve istenen silindirik bükümleri seçin.')
    base=bases[0] if bases else sm.base_face(body)
    if webs:
        from . import fan_open
        return fan_open.open_selected(body,base,t,factor,curved,table)
    to_world,n=world_frame(base)
    if table and table.get('ipt'):
        from .tables import provider
        flat=provider().unfold(body,dict(table,fallback_k=factor),base=base,thickness=t,
                               preserve_form=table['preserve_form'])
        panels,patches=[],[]
        moves=bend_graph(body,base,n,t,factor,curved,panels,table,patches)
    elif table:
        from .tables import blank
        flat,moves,_=blank(body,base,t,factor,curved,table)
    else:
        flat=sm.unfold(body,factor,base=base,thickness=t)
        moves=bend_graph(body,base,n,t,factor,curved)
    if flat.left_out or flat.solid is None:
        raise ValueError('Eksik açınım. '+', '.join(flat.left_out))
    opened=validate(BRepBuilderAPI_Transform(flat.solid,to_world,True).Shape())
    if not moves or len(moves)!=len(flat.bends):
        raise ValueError('İzlenebilen bir büküm bulunamadı.')
    # A cut can split one physical hinge into two or more cylindrical faces.
    distinct=[]
    for line in moves:
        match=next((other for other in distinct if same_hinge(line,other)),None)
        if match is None:
            distinct.append(dict(line,id=len(distinct)+1))
        else:
            coords=sorted([line['a'],line['b'],match['a'],match['b']],
                          key=lambda p: dot(p,match['along']))
            match.update(a=coords[0],b=coords[-1])
    moves=distinct
    opened,rest=carry(opened,moves,{m['id'] for m in moves if not m['selected']})
    if not rest:
        raise ValueError('Seçilen yüz bir büküm değil.')
    if table and table.get('ipt') and not curved:
        from . import transfer
        rest[0]['reference']=transfer.source(body,opened,panels,patches,n,t)
        return opened,rest
    # Reject a transform which would lose a wall even before the user edits it.
    test,_=carry(opened,rest)
    difference=abs(precise_volume(test)-precise_volume(body))
    delta=max(abs(a-b) for a,b in zip(k.exact_bounding_box(body),k.exact_bounding_box(test)))
    if difference>max(0.001,1e-6*k.volume(body)) or delta>0.001:
        raise ValueError(f'Geri katlama ön kontrolü başarısız. Hacim farkı {difference:.5g} mm³, sınır farkı {delta:.5g} mm.')
    return opened,rest


def apply(ctx,item,t,picks,size):
    body=ctx.require_shape(item.name)
    if len(ctx.live)!=1:
        raise ValueError('Tek sac gövde seçin.')
    def open_blank():
        from . import pairing
        pair=pairing.active(ctx.curves)
        if pair:
            return pairing.develop(pair,body,picks,item.settings.get('table'),item.settings.get('work_shape',False))
        return develop(body,picks,t,ctx.k_factor,item.settings.get('table'),item.settings.get('webs'))
    if item.kind=='across':
        opened,lines=open_blank()
        sketch=ctx.sketches.get(item.sources[0])
        if sketch is None:
            raise ValueError('Kesim eskizi bulunamadı.')
        n=sketch.plane.normal
        if abs(dot(n,k.face_normal(picks[0])))<0.999999:
            raise ValueError('Eskiz sabit yüze paralel olmalı.')
        n=k.face_normal(picks[0])
        profile=k.sketch_profile(sketch)
        if abs(dot(sub(sketch.plane.origin,k.shape_centre(picks[0])),n))>1e-5:
            raise ValueError('Kesim eskizi artık sabit yüzde değil.')
        extent=item.settings.get('extent','Tam kat')
        lo,hi=-1.1*t,.1*t
        if extent!='Tam kat':
            depth=size('depth')
            if depth>=t-1e-6:
                raise ValueError('Cep derinliği sacdan küçük olmalı.')
            if extent=='Eskiz tarafından':
                lo=-depth
            else:
                hi=depth-t
        tool=k.extrude(k.translate(profile,mul(n,lo)),n,hi-lo)
        blank=validate(k.boolean(opened,tool,'cut'))
        if k.volume(opened)-k.volume(blank)<1e-6:
            raise ValueError('Kesim profili açınımın dışında kaldı.')
        if lines[0].get('pair'):
            from . import pairing
            result=pairing.refold(ctx,blank,lines)
        elif lines[0].get('reference'):
            from . import transfer
            result=transfer.refold(blank,lines)
        else:
            result,_=carry(blank,lines)
        ctx.live[0].shape=result
        ctx.live[0].tags=None
        return
    if item.kind=='unfold':
        result,lines=open_blank()
    else:
        lines=ctx.curves.get(item.sources[0])
        if lines and lines[0].get('profile_open'):
            from .rolled import reprofile
            ctx.live[0].shape=reprofile(body,lines[0])
            ctx.live[0].tags=None
            ctx.curves[item.id]=[]
            return
        if lines and lines[0].get('cone'):
            from .cone import restore
            ctx.live[0].shape=restore(body,lines[0])
            ctx.live[0].tags=None
            ctx.curves[item.id]=[]
            return
        if lines and lines[0].get('cylinder'):
            from .rolled import reroll
            ctx.live[0].shape=reroll(body,lines[0])
            ctx.live[0].tags=None
            ctx.curves[item.id]=[]
            return
        if not lines or any('start' not in m for m in lines):
            raise ValueError('Eşleşen açık büküm yok.')
        ids=item.settings.get('ids','').strip()
        numbers={int(i) for i in ids.replace(',',' ').split()} if ids else None
        if lines[0].get('pair'):
            from . import pairing
            remaining={m['id'] for m in lines}
            pair=lines[0]['pair']
            if numbers is not None and not numbers.issubset(remaining):
                raise ValueError('Büküm numarası bu köşede açık değil.')
            result=pairing.refold(ctx,body,lines)
            lines=[]
            if numbers and numbers!=remaining:
                rest=remaining-numbers
                saved=ctx.curves[pair['key']][0]
                if 'triple' in pair:
                    from . import triple
                    result,lines=triple.intermediate(saved,rest)
                else:
                    result,lines=pairing.partial(saved,rest.pop())
        elif lines[0].get('reference') and (numbers is None or numbers=={m['id'] for m in lines}):
            from . import transfer
            result,lines=transfer.refold(body,lines),[]
        elif lines[0].get('reference',{}).get('webs'):
            from . import fan_open
            result,lines=fan_open.partial(body,lines,numbers)
        else:
            result,lines=carry(body,[{k:v for k,v in m.items() if k!='reference'} for m in lines],numbers)
    ctx.live[0].shape=result
    ctx.live[0].tags=None
    # The host snapshots numeric 3D lines across partial rebuilds and workers.
    ctx.curves[item.id]=lines
