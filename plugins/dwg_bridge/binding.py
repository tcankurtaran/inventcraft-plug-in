"""Match a native open contour and transport its panel-local features from an immutable master."""
from math import dist
from .panels import Panels,turn
import json,io,zlib,base64
from inventcraft.core import kernel as k,sheetmetal
from inventcraft.core.document import Document
from .link import TAG,revise


def chain(sketch):
    lines=[e for e in sketch.entities.values() if not e.construction]
    if not lines or any(e.kind!='line' for e in lines):
        return []
    ids=list(lines[0].points)
    for e in lines[1:]:
        if e.points[0]!=ids[-1]:return []
        ids.append(e.points[1])
    return [sketch.points[i] for i in ids]


def coords(packet,handle):
    item=packet['items'].get(handle,{})
    if item.get('kind')!='LWPOLYLINE':
        raise ValueError('Bağlı çoklu çizgi bulunamadı')
    vertices,closed=item['data']
    if closed or any(abs(p[2])>1e-10 for p in vertices):
        raise ValueError('Çizgi tipi değişti')
    return [tuple(v[:2]) for v in vertices]


def match(doc,packet):
    if TAG in doc.properties:
        meta=json.loads(doc.properties[TAG])
        if meta['sha256']!=packet['sha256']:
            raise ValueError('Başlangıç çizimi farklı')
        return dict(mode='linked')
    found=[]
    for feature in doc.features:
        if feature.type_name!='contour_flange':continue
        s=doc.feature(feature.sketch_id).sketch
        if s.plane.normal[2]<.999999 or s.constraints:continue
        points=[s.plane.to_3d(p.x,p.y) for p in chain(s)]
        if len(points)<2:continue
        for handle,row in packet['items'].items():
            try:v=coords(packet,handle)
            except ValueError:continue
            if len(v)!=len(points):continue
            for reverse in (False,True):
                vv=v[::-1] if reverse else v
                gap=max(dist(a[:2],b) for a,b in zip(points,vv))
                if gap<1e-5:
                    found.append(dict(mode='contour',handle=handle,sketch=feature.sketch_id,
                        reverse=reverse,layer=row['layer'],units=packet['units'],gap=gap,count=len(v)))
    if len(found)!=1:
        raise ValueError('Tekil profil eşleşmesi yok · '+str(len(found)))
    return found[0]


def transported(payload,panels,moves,name):
    from inventcraft_plugin_ipt_bridge.ipt_history import pack,box
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape
    obj=TopoDS_Shape()
    dec=zlib.decompressobj()
    data=dec.decompress(base64.b64decode(payload,validate=True),64000000)
    if not dec.eof:raise ValueError('Kesilmiş araç gövdesi')
    BRepTools.Read_s(obj,io.BytesIO(data),BRep_Builder())
    bodies=[]
    moved=False
    for i,body in enumerate(k.solids(obj)):
        b=box(body)
        tr=panels.motion([(b[j]+b[j+3])/2 for j in range(3)],name+'#'+str(i),
                         footprint=[(x,y) for x in (b[0],b[3]) for y in (b[1],b[4])])
        if tr is not None:
            body=BRepBuilderAPI_Transform(body,tr,True).Shape()
            moved=True
            moves.append([name,i])
        bodies.append(body)
    if not moved:return payload
    return pack(bodies[0] if len(bodies)==1 else k.compound(bodies))


def change(doc,packet,meta):
    from OCP.gp import gp_Pnt,gp_Vec
    vertices=coords(packet,meta['handle'])
    if (packet['units']!=meta['units']
            or packet['items'][meta['handle']]['layer']!=meta['layer']):
        raise ValueError('Birim veya katman değişti')
    if meta['reverse']:vertices.reverse()
    sketch=doc.feature(meta['sketch']).sketch
    pts=chain(sketch)
    old=[sketch.plane.to_3d(pt.x,pt.y)[:2] for pt in pts]
    if len(old)!=meta['count']:raise ValueError('Ana eskiz topolojisi değişti')
    panels=Panels(old,vertices)
    panels.apply(sketch,pts)
    moves=[]
    for f in doc.features:
        if f.type_name=='contour_flange' and f.sketch_id==meta['sketch']:
            if turn(*old[:3])*turn(*panels.new[:3])<0:f.flipped=not f.flipped
        if f.type_name=='ipt_solid_tool':
            f.payload=':'.join(transported(s,panels,moves,f.name) for s in f.payload.split(':'))
        if f.type_name=='sketch' and f.id!=meta['sketch']:
            pl=f.sketch.plane
            if abs(pl.normal[2])>1e-6:continue
            footprint=[pl.to_3d(p.x,p.y) for p in f.sketch.points.values() if not p.origin]
            for entity in f.sketch.entities.values():
                if entity.kind=='circle' and not entity.construction:
                    c=f.sketch.points[entity.points[0]]
                    for delta in (-entity.radius,entity.radius):
                        footprint.extend([pl.to_3d(c.x+delta,c.y),pl.to_3d(c.x,c.y+delta)])
            tr=panels.motion(pl.origin,f.name,pl.normal,footprint)
            if tr is not None:
                pl.origin=gp_Pnt(*pl.origin).Transformed(tr).Coord()
                pl.xdir=gp_Vec(*pl.xdir).Transformed(tr).Coord()
                pl.normal=gp_Vec(*pl.normal).Transformed(tr).Coord()
                moves.append([f.name,0])
    return moves,panels


def bind_faces(doc):
    """Capture new native references where their supporting faces actually exist."""
    from inventcraft.core.features import plane_from_face,reversed_plane
    from inventcraft.core.naming import ShapeRef
    from OCP.TopoDS import TopoDS
    expected={}
    for index,f in enumerate(doc.features):
        if f.type_name!='sketch' or f.face_ref is None or f.suppressed:continue
        doc.rollback_index=index
        report=doc._rebuild_here()
        if not report.ok:raise ValueError(f.name+' öncesi hatalı · '+str(report.errors))
        sk=f.sketch
        plane=sk.plane
        points={i:plane.to_3d(p.x,p.y) for i,p in sk.points.items()}
        centres=[points[e.points[0]] for e in sk.entities.values()
                 if e.kind=='circle' and not e.construction]
        matches=[]
        for j,face in enumerate(k.faces(doc.shape)):
            candidate=plane_from_face(TopoDS.Face_s(face))
            if candidate is None:continue
            dot=sum(x*y for x,y in zip(candidate.normal,plane.normal))
            if abs(dot)<1-1e-9:continue
            if abs(sum((x-y)*n for x,y,n in zip(candidate.origin,plane.origin,plane.normal)))>1e-5:
                continue
            if not all(k.distance_to_point(face,p)<1e-5 for p in centres):continue
            matches.append((j,face,candidate,dot<0))
        if len(matches)!=1:
            raise ValueError(f'{f.name} · tekil destek yüzeyi bulunamadı ({len(matches)})')
        j,face,new,flip=matches[0]
        if flip:new=reversed_plane(new)
        ref=ShapeRef.capture(face,'face',j)
        # Plane origins can move across a split. Re-express every point before
        # letting InventCraft solve the sketch in its new native coordinates.
        for i,xyz in points.items():
            pt=sk.points[i]
            pt.x,pt.y=new.to_2d(xyz)
        sk.plane=new
        f.face_ref=ref
        f.reverse_face=flip
        expected[f.id]=(points,new.normal,ref.to_dict())
    return expected


def verify_faces(doc,expected):
    for fid,(points,normal,ref) in expected.items():
        f=doc.feature(fid)
        sk=f.sketch
        plane=sk.plane
        if (not f.face_ref or not f.face_ref.resolved or dist(normal,plane.normal)>1e-6
                or dist(ref['centre'],f.face_ref.centre)>1e-4
                or abs(ref['size']-f.face_ref.size)>1e-4
                or set(sk.points)!=set(points)):
            raise ValueError('Yüzey bağı değişti · '+f.name)
        for i,p in sk.points.items():
            if dist(plane.to_3d(p.x,p.y),points[i])>1e-5:
                raise ValueError('Eskiz konumu değişti · '+f.name)


def flat_side(doc):
    face=sheetmetal.base_face(doc.shape)
    return sheetmetal.face_normal(face,k.point_on_face(face) or k.shape_centre(face))


def keep_flat_side(doc,normal):
    # A merged panel can make the opposite side the new largest face.
    # Preserve the original viewing side instead of mirroring the flat.
    if doc.sheet_metal.base:return
    def dot(n):return sum(a*b for a,b in zip(n,normal))
    if dot(flat_side(doc))>=0:return
    from inventcraft.core.naming import RefSet
    for face in sorted(k.faces(doc.shape),key=k.face_area,reverse=True):
        if sheetmetal._kind(face)!=sheetmetal.GeomAbs_Plane:continue
        n=sheetmetal.face_normal(face,k.point_on_face(face) or k.shape_centre(face))
        if dot(n)>.9:
            refs=RefSet()
            refs.capture_from(doc.shape,'face',[face])
            doc.sheet_metal.base=refs.to_list()
            return
    raise ValueError('Açınımın başlangıç yönü korunamadı')


def inspect_model(doc,flat=False):
    if not doc.last_report.ok or doc.last_report.warnings:
        raise ValueError(str(doc.last_report.errors or doc.last_report.warnings))
    if doc.shape is None:return dict(solids=0,features=len(doc.features))
    if not k.is_valid(doc.shape):raise ValueError('Geçersiz katı')
    info=dict(solids=len(k.solids(doc.shape)),features=len(doc.features),faces=len(k.faces(doc.shape)))
    if flat:
        from inventcraft_plugin_ipt_bridge.ipt_history import volume
        info['volume']=volume(doc.shape)
        info['owners']=[f.id for f in doc.features if f.type_name!='sketch' and doc.feature_faces(f.id)]
        if not all(doc.feature_owning(s) is not None for s in k.faces(doc.shape)):
            raise ValueError('Eşlenmeyen yüzey')
        pattern=sheetmetal.flat_pattern(doc)
        if pattern.left_out:raise ValueError(str(pattern.left_out))
        info['bends']=len(pattern.bends)
    return info


def rebuild(master,packet,meta,target):
    d=Document.load(str(master))
    changes=[]
    contour=meta['mode']=='contour'
    if contour:
        def downstream(doc):
            return {f.id:len(doc.feature_faces(f.id)) for f in doc.features
                    if f.type_name not in ('sketch','contour_flange')}
        normal=flat_side(d)
        counts=downstream(d)
        changes,panels=change(d,packet,meta)
        # An identical revision can already have a cached final solid. Construct
        # the prefix locally so that per-feature face ownership is available too.
        if d.rollback_index is not None:
            raise ValueError('Geri sarılmış parça')
        try:
            attached=bind_faces(d)
            d.rollback_index=len(d.features)-1
            if not d._rebuild_here().ok:
                raise ValueError('İşlem geçmişi oluşturulamadı')
        finally:
            d.rollback_index=None
        d._rebuild_here()
        d.rebuild()
        verify_faces(d,attached)
        keep_flat_side(d,normal)
    else:
        d=revise(d,packet)
    info=inspect_model(d,contour)
    for field in ('features','solids','owners','bends'):
        expected=meta['initial'].get(field)
        if field=='bends' and contour:expected+=panels.delta
        if info.get(field)!=expected:raise ValueError('Eşleşmeyen özellik · '+field)
    d.save(str(target))
    reopened=Document.load(str(target))
    check=inspect_model(reopened,contour)
    if check!=info:raise ValueError('Kayıt sonrası fark '+str(check))
    if contour:
        verify_faces(reopened,attached)
        if downstream(d)!=counts or downstream(reopened)!=counts:
            raise ValueError('Bağlı bir unsurun yüzey sayısı değişti')
        info.update(attached=len(attached),vertices=len(panels.new),links=panels.links)
    return dict(info,moved=changes)
