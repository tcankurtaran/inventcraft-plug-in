"""Build an InventCraft document from the versioned IPT history record."""
import json
import math
import os
import sys
import tempfile
from pathlib import Path


if __package__:
    from .ipt_engine import literal, straight_runs, parameters
else:
    from ipt_engine import literal, straight_runs, parameters


def build(data, history=None):
    from inventcraft.core import kernel, sheetmetal as sm
    from inventcraft.core.document import Document
    from inventcraft.core.features import (SketchFeature, SheetFaceFeature, ExtrudeFeature,
        FlangeFeature, FEATURE_TYPES, plane_from_face, cast_onto,
        FilletFeature, HoleFeature, MirrorFeature, WorkPlaneFeature, PatternFeature, ContourFlangeFeature)
    from inventcraft.core.sketch import Sketch, SketchPlane
    from inventcraft.core.naming import RefSet

    from .owners06 import Trace
    ownership = Trace()
    doc = Document()
    sm.convert(doc, thickness=str(data['thickness']), k_factor=str(data['k']))

    doc.sheet_metal._ipt_model = True
    if history:
        history.configure(doc)

    def pick(kind, boxes, centres=None):
        pool = list(kernel.faces(doc.shape) if kind=='face' else kernel.edges(doc.shape))
        hits = []
        for box in boxes:
            found = [x for x in pool if math.dist(kernel.bounding_box(x), box) < 1e-4]
            if not found and history:
                # Imported STEP edges can carry an inflated tolerance envelope.
                # Require one exact B-rep match, never the nearest edge.
                found = [x for x in pool if math.dist(history.precise_box(x),box)<1e-4]
            if not found and history and kind=='face' and centres:
                # A join or mirror can leave a planar support split. Only a
                # single subface containing every drill centre can anchor it.
                found = [face for face in pool
                         if plane_from_face(face) is not None
                         and all(lo-1e-5<=v<=hi+1e-5 for lo,hi,v in
                                 zip(box[:3]*2,box[3:]*2,history.precise_box(face)))
                         and all(kernel.distance_to_point(face,p)<1e-5 for p in centres)]
            if len(found) != 1:
                raise ValueError(f'{kind} {box} has {len(found)} matches')
            hits.extend(found)
        refs = RefSet()
        refs.capture_from(doc.shape, kind, hits)
        return hits, refs

    def add(feature):
        doc.add_feature(feature)
        report = doc.rebuild()
        if not report.ok or report.warnings:
            raise ValueError(feature.name, report.errors, report.warnings)
        return feature

    def edge_refs(edges):
        boxes = [[min(pair) for pair in zip(a,b)]+[max(pair) for pair in zip(a,b)]
                 for a,b in edges]
        return pick('edge',boxes)

    def sketch(row):
        sk = SketchFeature(name=row['sketch'])
        if 'support' in row:
            (face,), refs = pick('face', [row['support']], row.get('centres') if row['kind']=='hole' else None)
            sk.face_ref, = refs
            from OCP.TopAbs import TopAbs_REVERSED
            reverse = face.Orientation() != TopAbs_REVERSED
            plane = plane_from_face(face)
        else:
            sk.plane_ref = 'XY'
            plane = SketchPlane()
            reverse = False
        s = sk.sketch = Sketch(plane, sk.name)
        for curve in row.get('curves', []):
            if curve['type']=='circle':
                centre = plane.to_2d(curve['c'])
                circle = s.add_circle(centre, curve['r'])
                if 'samples' in curve:
                    if __package__:
                        from .ipt_motion import expressions
                    else:
                        from ipt_motion import expressions
                    pair = [plane.to_2d(p) for p in curve['samples']]
                    for axis,expr in expressions(centre, pair, data['motion']).items():
                        s.add_constraint('distance_'+'xy'[axis],
                            points=[s.ensure_origin_point(),s.entities[circle].points[0]],
                            expression=expr)
            elif curve['type']=='line':
                s.add_line(plane.to_2d(curve['a']),plane.to_2d(curve['b']))
            elif curve['type']=='arc':
                c=plane.to_2d(curve['c'])
                def theta(p):
                    u,v=plane.to_2d(p)
                    return math.atan2(v-c[1],u-c[0])
                a,b=theta(curve['a']),theta(curve['b'])
                if 'mid' in curve:
                    swap=(theta(curve['mid'])-a)%math.tau>(b-a)%math.tau
                else:
                    swap=abs((b-a)%math.tau-curve['sweep'])>1e-5
                if swap:
                    a,b=b,a
                s.add_arc(c,math.dist(c,plane.to_2d(curve['a'])),a,b)
            else:
                raise ValueError('Invalid sketch curve')
        for loop in row.get('loops', []):
            ids = [s.add_point(*plane.to_2d(p)) for p in straight_runs(loop)]
            for a, b in zip(ids, ids[1:]+ids[:1]):
                s.add_line_ids(a, b)
        if 'centre' in row:
            centre = plane.to_2d(row['centre'])
            cid = s.add_circle(centre, row['radius'])
            if 'diameter' in row:
                s.add_constraint('diameter', entities=[cid], expression=literal(row['diameter']))
            if 'projection' in row:
                (edge,), refs = edge_refs([row['projection']])
                ref, = refs
                projection = cast_onto(s, edge, construction=True, source=ref.to_dict())
                line = s.entities[projection.entities[0]]
                anchor, = [p for p in line.points if math.dist(
                    plane.to_3d(*s.points[p].as_tuple()), row['anchor']) < 1e-5]
                delta = [v-u for u,v in zip(s.points[anchor].as_tuple(), centre)]
                if math.dist(sorted(map(abs,delta)), row['distances']) > 1e-5:
                    raise ValueError('Projected dimensions not aligned with sketch axes')
                for axis, value in zip('xy', delta):
                    s.add_constraint('distance_'+axis, points=[anchor,s.entities[cid].points[0]],
                                     expression=str(value))
        if row['kind'] == 'hole':
            for p in row['centres']:
                s.add_circle(plane.to_2d(p), row['diameter']/2)
        if row['kind'] == 'punch':
            # Start at the native radius. The dimension drives subsequent edits.
            for p in row['centres']:
                cid = s.add_circle(plane.to_2d(p), row['initial_radius'])
                s.add_constraint('diameter', entities=[cid], expression=literal(row['diameter']))
        return add(sk), reverse

    def apply(part):
        if part['schema'] != 1 or abs(part['thickness']-data['thickness']) > 1e-6:
            raise ValueError('Unsupported schema or derived thickness')
        for key, expression, unit in (part['ordered_parameters'] if 'ordered_parameters' in part else parameters(part)):
            doc.params.add(key, expression, unit=unit)

        def operation(row):
            kind, name = row['kind'], row['name']
            if kind == 'derived':
                if row['sha256'] != part['base']['sha256']:
                    raise ValueError('Inconsistent source chain')
                apply(part['base'])
            elif kind == 'sheet':
                face_sketch, _ = sketch(row)
                reverse = row['reverse']
                if 'sheet_normal' in row:
                    dot = sum(a*b for a,b in zip(face_sketch.sketch.plane.normal,row['sheet_normal']))
                    if abs(dot)<9.9999:
                        raise ValueError('Unexpected attached sheet orientation')
                    reverse ^= dot < 0
                add(SheetFaceFeature(name=name, sketch_id=face_sketch.id, reversed=reverse))
            elif kind=='hole' and row.get('centres'):
                add(HoleFeature(name=name, sketch_id=sketch(row)[0].id,
                                diameter=literal(row['hole_diameter']), through=True))
            elif kind == 'contour':
                pts=row['points']
                import numpy as np
                x=np.subtract(pts[1],pts[0])
                plane=SketchPlane(tuple(pts[0]),tuple(v/10 for v in row['normal']),
                                  tuple(float(v) for v in x/np.linalg.norm(x)),row['sketch'])
                if len(pts)==2:
                    # A straight contour has no bend. Its sweep is a sheet face
                    # spanning the line and the original sketch's normal.
                    width = row['width']
                    low = {20993:0,20994:-width,20995:-width/2}[row['direction']]
                    length = math.dist(*pts)
                    axis = tuple(float(v) for v in x/length)
                    normal = tuple(float(v) for v in np.cross(axis,plane.normal))
                    base = Sketch(SketchPlane(tuple(pts[0]),normal,axis,row['sketch']),row['sketch'])
                    ids = [base.add_point(u,v) for u,v in
                           [(0,low),(length,low),(length,low+width),(0,low+width)]]
                    for a,b in zip(ids,ids[1:]+ids[:1]):
                        base.add_line_ids(a,b)
                    sk = add(SketchFeature(name=row['sketch'],sketch=base))
                    add(SheetFaceFeature(name=name, sketch_id=sk.id,reversed=row['side']==20994))
                    return
                path=Sketch(plane,row['sketch'])
                ids=[path.add_point(*plane.to_2d(p)) for p in pts]
                for a,b in zip(ids,ids[1:]):
                    path.add_line_ids(a,b)
                sk=add(SketchFeature(name=row['sketch'],sketch=path))
                direction={20993:'positive',20994:'negative',20995:'symmetric'}[row['direction']]
                add(ContourFlangeFeature(name=name,sketch_id=sk.id,width=str(row['width']),
                    direction=direction,flipped=row['side']==20994,bend_radius=str(row['radius'])))
            elif kind == 'round':
                for j,group in enumerate(row['groups']):
                    _, refs=edge_refs(group['edges'])
                    add(FilletFeature(name=name if not j else f'{name} {j+1}',
                                      radius=str(group['radius']),refs=refs))
            elif kind == 'array':
                parents=[]
                for source in row['parents']:
                    f,=[f for f in doc.features if f.name==source]
                    parents.append(f.id)
                coords=row['positions']
                delta=coords[1]
                axis=max(range(3),key=lambda i:abs(delta[i]))
                if not all(math.dist(p,[j*delta[axis] if i==axis else 0 for i in range(3)])<1e-5
                           for j,p in enumerate(coords)):
                    raise ValueError('Nonuniform or non-axial array')
                add(PatternFeature(name=name,parents=parents,count1=str(len(coords)),dir1='XYZ'[axis],
                                   spacing1=str(abs(delta[axis])),flip1=delta[axis]<0))
            elif kind in ('cut', 'punch','tool'):
                if kind=='tool' and not row.get('curves'):
                    raise ValueError('Tool has no planar cutting perimeter')
                # A punch pierces only its host sheet, even with another wall behind it.
                depth = 'Thickness' if kind in ('punch','tool') else row.get('distance')
                limits = dict(distance=literal(depth)) if depth else dict(extent='through_all')
                profile, reverse = sketch(row)
                cut_type = ExtrudeFeature
                if 'through' in row and row['through'][0] != 20995 and 'ipt_directional_cut' in FEATURE_TYPES:
                    direction,normal = row['through']
                    dot = sum(a*b for a,b in zip(profile.sketch.plane.normal,normal))
                    if abs(dot)<9.9999 or direction not in (20993,20994):
                        raise ValueError('Unknown cut direction')
                    reverse = (dot < 0) != (direction == 20994)
                    cut_type = FEATURE_TYPES['ipt_directional_cut']
                add(cut_type(name=name, sketch_id=profile.id, operation='cut',
                                   reversed=reverse, **limits))
            elif kind == 'fillet':
                _, refs = edge_refs(row['edges'])
                add(FilletFeature(name=name, radius=row['radius'], refs=refs))
            elif kind == 'mirror':
                wp = row['plane']
                if 'support' in row and wp not in doc.planes:
                    (face,), refs = pick('face', [row['support']])
                    ref, = refs
                    normal = plane_from_face(face).normal
                    dot = sum(a*b for a,b in zip(normal,row['normal']))
                    if abs(dot)<9.9999:
                        raise ValueError('Mirror datum is not parallel to the support')
                    add(WorkPlaneFeature(name=wp,face_ref=ref,offset=row['offset'],flip=dot<0))
                parents = []
                for parent in row['parents']:
                    feature, = [feature for feature in doc.features if feature.name==parent]
                    parents.append(feature.id)
                add(MirrorFeature(name=name, plane=wp, scope='features', parents=parents))
            elif kind == 'flange':
                _, refs = edge_refs(row['edges'])
                args = dict(name=name, edges=refs, angle=literal(row['angle']), height=literal(row['height']),
                            bend_radius=row['radius'], flipped=row['flipped'], position=row['position'])
                if 'width' in row:
                    add(FEATURE_TYPES['centered_flange'](**args, width=row['width'],
                        gap_width=str(row['gap']), gap_depth=str(row['depth'])))
                else:
                    wall = FlangeFeature(**args)
                    wall._ipt_roles = True
                    add(wall)
            else:
                raise ValueError(f'Unsupported operation {kind}')
        from .progress067 import output
        for i,row in enumerate(part['features']):
            output(f"  [{i+1}/{len(part['features'])}]  {row['name']}")
            prior=len(doc.features)
            if history:
                history.apply(i,row,doc,operation)
            else:
                operation(row)
            if len(doc.features)>prior:
                ownership.step(doc.shape,doc.features[-1].id)
        actual = kernel.volume(doc.shape)
        # History mode checks both Boolean differences against the original STEP
        # after reload. Inventor MassProperties can be a lower precision estimate.
        if (not history and abs(actual-part['volume']) > 1e-4) or not kernel.is_valid(doc.shape):
            raise ValueError(f"Solid validation failed for {part['source']}: {actual} vs {part['volume']}")
    apply(data)
    ownership.save(doc)
    return doc


def convert(record, target):
    if target.exists():
        raise FileExistsError(target)
    doc = build(record)
    doc.save(str(target))
    print(target.name, len(doc.features), 'features', flush=True)


if __name__ == '__main__':
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    config = tempfile.TemporaryDirectory()
    os.environ['INVENTCRAFT_CONFIG_DIR'] = config.name
    out = Path(sys.argv[2])
    out.mkdir(exist_ok=False, parents=True)
    for src in map(Path, sys.argv[3:]):
        convert(json.loads(src.read_text(encoding='utf8')), out/(src.stem+'.icpart'))
