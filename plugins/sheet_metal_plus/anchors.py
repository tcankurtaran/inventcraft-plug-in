"""Additional, per-body identity for planar stops and linear flange edges."""
from inventcraft.core import kernel as k, sheetmetal as sm
from .geometry import sub, unit, dot, plane


def signature(owner,part,edge):
    box=k.exact_bounding_box(owner.shape)
    def rel(point):
        return [(point[i]-box[i])/max(box[i+3]-box[i],1.e-8) for i in range(3)]
    if edge:
        if not sm._is_line(part):
            return
        a,b=sm.edge_ends_ordered(part)
        return dict(body=owner.name,axis=unit(sub(b,a)),points=[rel(a),rel(b)])
    if plane(part):
        return dict(body=owner.name,axis=k.face_normal(part),points=[rel(k.shape_centre(part))])


def capture(bodies,parts,edge):
    out=[]
    for part in parts:
        owner=next((b for b in bodies if b.shape is not None and any(
            p.IsSame(part) for p in (k.edges if edge else k.faces)(b.shape))),None)
        if not owner:
            raise ValueError('Sınır seçimi etkin gövdeye ait değil.')
        info=signature(owner,part,edge)
        if not info:
            raise ValueError('Düz kenar ve düz yüz seçin.')
        out.append(info)
    return out


def resolve(ctx,refs,anchors,edge):
    if not anchors:
        from .engine import resolve as native
        return native(refs,ctx.shape)
    if len(anchors)!=len(refs):
        raise ValueError('Eksik sınır bilgisi.')
    out=[]
    for ref,anchor in zip(refs.refs,anchors):
        owner=ctx.body(anchor['body'])
        if owner is None or owner.shape is None:
            raise ValueError('Sınırın ait olduğu gövde bulunamadı.')
        def compatible(signature):
            return signature and dot(signature['axis'],anchor['axis'])>0.9999999
        def exact(signature):
            return compatible(signature) and all(abs(x-y)<1e-6 for a,b in
                zip(signature['points'],anchor['points']) for x,y in zip(a,b))
        pool=(k.edges if edge else k.faces)(owner.shape)
        first=ref.rebind(ctx.shape)
        direct=(first is not None and ref.resolved and any(first.IsSame(p) for p in pool)
                and compatible(signature(owner,first,edge)))
        if direct and (ref.via=='role' or exact(signature(owner,first,edge))):
            part=first
        else:
            # Thickness may change a narrow face area by much more than the
            # general matcher allows. A unique normalized match is mandatory.
            candidates=[p for p in pool if exact(signature(owner,p,edge))]
            if len(candidates)==1:
                part=candidates[0]
            elif not candidates and direct:
                part=first
            else:
                raise ValueError('Sınır kayıp veya belirsiz. Yüzleri yeniden seçin.')
        if any(part.IsSame(p) for p in out):
            raise ValueError('İki sınır aynı yüze bağlandı.')
        out.append(part)
    return out
