"""Inventor-style Face joined in the same feature to one existing sheet edge."""
from inventcraft.core import kernel as k
from .geometry import add,sub,mul,dot,unit,length,straight,validate
from . import anchors,bridge


def profile(sketch,t,reverse):
    normal=mul(sketch.plane.normal,-1 if reverse else 1)
    face=k.sketch_profile(sketch)
    if len(k.faces(face))!=1:
        raise ValueError('Tek bir kapalı yüz profili seçin. İç delikler olabilir.')
    return validate(k.extrude(face,normal,t))


def sides(sketch,solid,key=None):
    # Bind to the original sketch entity rather than an index of a generated solid.
    pool=[e for e in k.edges(solid) if straight(e)]
    for ident,entity in sketch.entities.items():
        if entity.construction or entity.kind!='line' or (key is not None and ident!=key):
            continue
        a,b=[sketch.plane.to_3d(sketch.points[p].x,sketch.points[p].y) for p in entity.points]
        for e in pool:
            c,d=k.edge_ends(e)
            if min(length(sub(a,c))+length(sub(b,d)),length(sub(a,d))+length(sub(b,c)))<1.e-5:
                yield ident,e


def distance(a,b):
    p,q=k.edge_ends(a)
    c,d=k.edge_ends(b)
    axis=unit(sub(q,p))
    if abs(dot(axis,unit(sub(d,c))))<1-1.e-8:
        return None
    coords=sorted(dot(axis,sub(x,p)) for x in (c,d))
    if min(length(sub(q,p)),coords[1])-max(0.,coords[0])<1.e-5:
        return None
    rel=sub(c,p)
    return length(sub(rel,mul(axis,dot(rel,axis))))


def select(shape,sketch,solid,picks,t):
    if not shape or len(picks)>1:
        raise ValueError('Tek bağlantı kenarı seçin. İlk levha için Ayrı yüz kullanın.')
    lines=picks or [e for e in k.edges(shape) if straight(e) and length(sub(*k.edge_ends(e)))>t+1.e-5]
    candidates=[]
    for key,b in sides(sketch,solid):
        for a in lines:
            if not straight(a):
                continue
            gap=distance(a,b)
            if gap is not None and (picks or gap<1.e-5):
                candidates.append((gap,key,a))
    if not candidates:
        raise ValueError('Çakışan bağlantı çizgisi yok. Levhadaki paralel kenarı seçin.')
    candidates.sort(key=lambda x:x[0])
    if len(candidates)>1 and candidates[1][0]-candidates[0][0]<1.e-5:
        raise ValueError('Bağlantı belirsiz. Bir levha kenarı ve tek bir yakın profil çizgisi kullanın.')
    _,key,edge=candidates[0]
    return edge,key


def apply(ctx,item,t,size):
    sketch=ctx.sketches[item.sources[0]]
    p=item.settings
    solid=profile(sketch,t,p['reverse'])
    edge,=anchors.resolve(ctx,item.refs,item.anchors['edges'],True)
    owner=ctx.owner_of(edge)
    side=list(sides(sketch,solid,item.anchors['line']))
    if not owner or len(side)!=1:
        raise ValueError('Bağlı eskiz çizgisi kayıp veya belirsiz.')
    full=(bridge.frame(owner.shape,edge,t),bridge.frame(solid,side[0][1],t))
    first,second=bridge.common(*full)
    if p.get('transition','Standart')!='Standart':
        from . import taper
        owner.shape=taper.join(ctx,item,owner.shape,solid,first,second,full,t,p,size)
        owner.tags=None
        return
    if abs(dot(first[2],second[2]))>.999999 and abs(dot(sub(first[0],second[0]),first[2]))<1.e-6:
        gap=dot(sub(second[0],first[0]),first[3])
        if abs(gap)<1.e-6 and dot(first[3],second[3])<-.999999:
            owner.shape=validate(k.unify_h(k.boolean(owner.shape,solid,'join'))[0])
            owner.tags=None
            return
    owner.shape=bridge.connect(owner.shape,solid,first,second,t,p,size,full=full)
    owner.tags=None
