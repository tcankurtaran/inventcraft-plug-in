from inventor_data import relation_capture as capture
import math
import numpy as np
from inventcraft.core import kernel
from inventcraft.core.asm_work import ORIGIN_FRAMES
from inventcraft.core.assembly import Attachment, AssemblyConstraint
from inventcraft.core.constraints3d import frame_from_shape
from inventcraft_plugin_ipt_bridge.ipt_history import box


def anchor(doc, item, occ):
    o = occ[item['owner']] if item['owner'] else None
    if 'plane' in item:
        if math.dist(item['origin'],(0,0,0)) > 1e-5:
            raise ValueError('Unsupported offset datum')
        key, = [k for k in ('XY','YZ','XZ')
                if abs(abs(np.dot(ORIGIN_FRAMES[k].direction,item['normal']))-10)<1e-7]
        return Attachment(occurrence=o.id if o else 0,kind='plane',
                          frame=ORIGIN_FRAMES[key],text='origin.'+key)
    if 'edge' in item:
        a,b = item['edge']
        bounds = [min(pair) for pair in zip(a,b)]+[max(pair) for pair in zip(a,b)]
        hit, = [e for e in kernel.edges(o.shape) if math.dist(box(e),bounds)<1e-4
                and all(kernel.distance_to_point(e,p)<1e-5 for p in (a,b))]
        return doc.attach(o,'edge',hit)
    hits = []
    for f in kernel.faces(o.shape):
        frame = frame_from_shape(f)
        if (frame and frame.kind=='plane'
                and abs(abs(np.dot(frame.direction,item['normal']))-10)<1e-6
                and kernel.distance_to_point(f,item['origin'])<1e-5):
            hits.append(f)
    face, = hits
    return doc.attach(o,'face',face)


def pose(end, occurrences):
    p,n = end.frame.origin, end.frame.direction
    if end.occurrence:
        placement = occurrences[end.occurrence].placement
        p,n = placement.apply_point(p), placement.apply_direction(n)
    return np.array(p), np.array(n)


def apply(doc, rows, meta):
    occ = {o.name:o for o in doc.occurrences}
    ids = {o.id:o for o in doc.occurrences}
    if doc.constraints or len(occ)!=len(doc.occurrences):
        raise ValueError('Ambiguous occurrence names or existing constraints')
    from editable import bind
    params = {p['Name']:(p['Expression'],float(p['Value'])*10)
              for p in meta['Parameters'] if p['Units']=='mm'}
    for row in rows:
        try:
            a,b = [anchor(doc,row[key],occ) for key in ('a','b')]
            pa,na = pose(a,ids)
            pb,nb = pose(b,ids)
            aligned = np.dot(na,nb)
            mm = float((pb-pa)@na)
            if abs(abs(mm)-abs(row['mm']))>1e-4:
                raise ValueError(('Offset mismatch',mm,row['mm']))
            kind = row['kind'].lower()
            if a.frame.kind == b.frame.kind == 'plane':
                if abs(abs(aligned)-1)>1e-6:
                    raise ValueError('Nonparallel planes')
                kind = 'flush' if aligned>0 else 'mate'
            key = row['parameter']
            expression = str(row['mm'])
            if key in params:
                expr,v = params[key]
                params[key] = (expr.replace(' ul',''),v)
                expression = bind(doc,params,key)
            if mm*row['mm']<0:
                expression = '-('+expression+')'
            doc.add_constraint(AssemblyConstraint(kind=kind,name=row['name'],a=a,b=b,offset=expression))
        except Exception as exc:
            raise ValueError(row['name'],str(exc)) from exc
    report = doc.rebuild()
    if not report.ok or report.warnings:
        raise ValueError(report.errors,report.warnings)

def positions(doc):
    return {o.name:(np.array(o.placement.position),o.placement.matrix().copy()) for o in doc.occurrences}


def check(doc, start, rows):
    if ([c.name for c in doc.constraints]!=[r['name'] for r in rows]
            or any(c.error or c.suppressed for c in doc.constraints)):
        raise ValueError('Montaj kısıtlarının tümü çözülemedi')
    movement = 0.
    for name,(p,m) in positions(doc).items():
        p0,m0 = start[name]
        move = float(np.linalg.norm(p-p0))
        if move>1e-4 or np.max(abs(m-m0))>1e-7:
            raise ValueError('Kısıt yerleşimi değiştirdi '+name)
        movement = max(move,movement)
    return movement
