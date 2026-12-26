"""Sheet corner groups, with all radii solved at once on each original body."""
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.TopoDS import TopoDS
from inventcraft.core import kernel as k, features as F
from inventcraft.core.params import evaluate
from . import anchors,geometry as g


def adjacent(shape,edge,wall,flip=False):
    faces=k.faces_beside(shape,edge)
    for i,face in enumerate(faces):
        if face.IsSame(wall):
            return faces[1-i] if flip else face
    raise ValueError('Pah köşeleri aynı referans kenarı üzerinde olmalı.')


def reference(shape,edges,side):
    matches=[f for f in k.faces_beside(shape,side) if g.plane(f) and
             all(any(s.IsSame(f) for s in k.faces_beside(shape,e)) for e in edges)]
    if len(matches)!=1:
        raise ValueError('Köşelere komşu tek bir ölçü kenarı seçin.')
    return matches[0]


def feature_edges(doc,feature_id):
    faces=doc.feature_faces(feature_id)
    t=evaluate(doc.sheet_metal.thickness,doc.parameter_scope())
    # Require both side faces to belong to this feature. The intersection
    # between an extrusion/cut and an earlier wall must not become a corner.
    seen={}
    for face in faces:
        if not g.plane(face):
            continue
        for edge in k.edges(face):
            if g.straight(edge) and abs(k.edge_length(edge)-t)<max(1e-5,t*1e-5):
                seen.setdefault(hash(edge),[]).append((face,edge))
    result=[]
    for pairs in seen.values():
        if len(pairs)!=2:
            continue
        (a,e),(b,x)=pairs
        if x.IsSame(e) and abs(g.dot(k.face_normal(a),k.face_normal(b)))<.999999:
            result.append(e)
    if not result:
        raise ValueError('Bu unsurun iki komşu düz yan yüzü olan serbest köşesi bulunamadı.')
    return result


def make(doc,key,picks,settings,limits=()):
    from .engine import PlusFeature,refs,TASKS
    task=TASKS[key]
    if key=='round':
        groups=settings['groups']
        if not groups or sum(n for n,r in groups)!=len(picks) or any(n<=0 for n,r in groups):
            raise ValueError('Köşe grupları ve seçim sayısı uyuşmuyor.')
        settings['radius']=groups[0][1]
    else:
        if len(limits)!=1:
            raise ValueError('Pah için bir referans yüzü seçin.')
        for e in picks:
            adjacent(doc.shape,e,limits[0])
    item=PlusFeature(kind=key,name=task.title,settings=settings,thickness=doc.sheet_metal.thickness,icon=task.icon)
    item.refs=refs(doc.shape,'edge',picks)
    item.limits=refs(doc.shape,'face',limits)
    item.anchors=dict(edges=anchors.capture(doc.bodies,picks,True),
                      faces=anchors.capture(doc.bodies,limits,False))
    return item


def apply(ctx,item,t,size):
    from .engine import positive
    p=item.settings
    edges=[TopoDS.Edge_s(e) for e in anchors.resolve(ctx,item.refs,item.anchors['edges'],True)]
    g.corner(ctx.shape,edges,t)
    if item.kind=='round':
        groups=p['groups']
        if sum(n for n,r in groups)!=len(edges) or any(n<=0 for n,r in groups):
            raise ValueError('Eksik köşe grubu.')
        radii=[positive(ctx.evaluate(expr,item.name),'Yarıçap') for n,expr in groups for _ in range(n)]
    else:
        wall,=anchors.resolve(ctx,item.limits,item.anchors['faces'],False)
    for owner,mine in ctx.by_owner(edges,item.name):
        old=ctx.tags_of(owner)
        local=[TopoDS.Edge_s(e) for e in mine]
        if item.kind=='round':
            mk=BRepFilletAPI_MakeFillet(owner.shape)
            for e in local:
                i=next(i for i,edge in enumerate(edges) if e.IsSame(edge))
                mk.Add(float(radii[i]),e)
            mk.Build()
            if not mk.IsDone() or not k.is_valid(mk.Shape()):
                raise ValueError('Köşe yarıçapları sığmadı. Ölçüleri küçültün.')
            result,post=k.check_h(mk.Shape(),item.name)
            hist=k.algo_history(mk).then(post)
        else:
            beside=[adjacent(owner.shape,e,wall,p['flip']) for e in local]
            result,hist=k.chamfer_h(owner.shape,local,size('distance'),
                size('second') if p['mode']=='İki uzaklık' else None,
                size('angle') if p['mode']=='Uzaklık ve açı' else None,
                search=False,beside=beside)
        if len(k.solids(result))!=len(k.solids(owner.shape)):
            raise ValueError('Köşe işlemi gövde sayısını değiştirdi.')
        owner.tags=F._rounded(ctx,old,hist,result,local,item.id)
        owner.shape=result
