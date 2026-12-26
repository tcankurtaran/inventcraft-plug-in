"""Link stable DWG handles to a native InventCraft sketch, with an explicit refresh."""
import hashlib,json
from inventcraft.core import kernel,dxfprofile
from inventcraft.core.document import Document
from inventcraft.core.features import SketchFeature,ExtrudeFeature
from inventcraft.core.sketch import Sketch,SketchPlane

TAG='DWG Bridge v1'
PLANES={'XY':((0,0,1),(1,0,0)),'XZ':((0,-1,0),(1,0,0)),'YZ':((1,0,0),(0,1,0))}


def signature(sketch):
    value=json.dumps(sketch.to_dict(),sort_keys=True,separators=(',',':'),allow_nan=False)
    return hashlib.sha256(value.encode()).hexdigest()


def project(packet,keys,plane,origin):
    if not keys or len(keys)!=len(set(keys)):
        raise ValueError('Benzersiz nesne seçimi gerekli')
    drawing=dxfprofile.Drawing()
    layout=[]
    for key in keys:
        row=packet['items'].get(key)
        if row is None:
            raise ValueError('DWG nesnesi eksik '+key)
        k,data=row['kind'],row['data']
        shape=[]
        if k=='LWPOLYLINE':
            pts,closed=data
            shape=[len(pts),closed,[abs(p[2])>1e-12 for p in pts]]
            dxfprofile._add_polyline(drawing,[(tuple(p[:2]),p[2]) for p in pts],closed)
        elif k=='LINE':
            drawing.lines.append(data)
        elif k=='ARC':
            drawing.arcs.append(data)
        elif k=='CIRCLE':
            drawing.circles.append(data)
        else:
            raise ValueError(k)
        layout.append([key,row['layer'],k,shape])
    normal,xdir=PLANES[plane]
    sketch=Sketch(SketchPlane(tuple(origin),normal,xdir,plane+' Plane'),'DWG')
    ids=dxfprofile.into_sketch(sketch,drawing)
    if not ids or len(ids)!=drawing.count:
        raise ValueError('Eksik izdüşüm')
    return sketch,layout,ids


def rebuild(doc):
    result=doc.rebuild()
    if not result.ok or result.warnings or (doc.shape is not None and not kernel.is_valid(doc.shape)):
        raise ValueError(str(result.errors or result.warnings or 'Geçersiz katı'))


def create(packet,keys,plane='XY',origin=(0.,0.,0.),depth=0):
    doc=Document()
    sketch,layout,ids=project(packet,keys,plane,origin)
    feature=SketchFeature(name='DWG · '+packet['file'],sketch=sketch)
    doc.add_feature(feature)
    if depth:
        doc.add_feature(ExtrudeFeature(name='DWG Extrude',sketch_id=feature.id,distance=str(float(depth))))
    rebuild(doc)
    doc.properties[TAG]=json.dumps(dict(plane=plane,origin=origin,keys=keys,layout=layout,ids=ids,
        file=packet['file'],units=packet['units'],sha256=packet['sha256'],sketch=feature.id,
        signature=signature(feature.sketch)),ensure_ascii=False)
    return doc


def revise(previous,packet):
    meta=json.loads(previous.properties[TAG])
    if packet['file'].casefold()!=meta['file'].casefold() or packet['units']!=meta['units']:
        raise ValueError('Çizim adı veya birim değişti')
    if packet['sha256']==meta['sha256']:
        raise ValueError('Çizim değişmemiş')
    if signature(previous.feature(meta['sketch']).sketch)!=meta['signature']:
        raise ValueError('Bağlı eskiz yerelde değiştirildi')
    sketch,layout,ids=project(packet,meta['keys'],meta['plane'],meta['origin'])
    if layout!=meta['layout'] or ids!=meta['ids']:
        raise ValueError('Katman, nesne türü veya topoloji değişti. Yeniden seçim gerekli.')
    doc=Document()
    doc.load_dict(previous.to_dict())
    feature=doc.feature(meta['sketch'])
    feature.sketch=sketch
    rebuild(doc)
    if previous.shape is not None and (doc.shape is None or len(kernel.solids(previous.shape))!=len(kernel.solids(doc.shape))):
        raise ValueError('Katı sayısı değişti')
    meta.update(signature=signature(feature.sketch),sha256=packet['sha256'])
    doc.properties[TAG]=json.dumps(meta,ensure_ascii=False)
    return doc
