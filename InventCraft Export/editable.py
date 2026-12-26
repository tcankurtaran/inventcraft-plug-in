from inventor_data import profile_capture as capture
import math
import re
from inventcraft.core.document import Document
from inventcraft.core.features import SketchFeature, ExtrudeFeature, MirrorFeature
from inventcraft.core.sketch import Sketch, SketchPlane


def boundary(curves):
    # Shared segments of adjacent profile regions are interior seams.
    edges = {}
    for c in curves:
        if c['type'] == 'circle':
            yield c
        elif c['type'] == 'line':
            key = tuple(sorted(tuple(round(x, 7) for x in c[p]) for p in ('a', 'b')))
            if key in edges:
                del edges[key]
            else:
                edges[key] = c
        else:
            raise ValueError('Unsupported arc')
    yield from edges.values()


def bind(doc, params, name, stack=()):
    key = 'IC_' + re.sub('[^a-zA-Z0-9_]', '_', name)
    if name in stack:
        raise ValueError('Cyclic expression')
    if key not in doc.params.names():
        expr, mm = params[name]
        def substitute(m):
            other = m.group()
            return other if other == 'mm' else bind(doc, params, other, stack+(name,))
        expr = re.sub(r'[a-zA-Z_]\w*', substitute, expr.replace(',', '.'))
        doc.params.add(key, expr, comment=name)
    return key


def build(data):
    d = Document()
    ids = {}
    flip = data['parent']
    if flip and flip['plane'] != 27393:
        raise ValueError('Only XY mirror supported')
    for r in data['rows']:
        name = r['name']
        if r['kind'] == 'mirror':
            feature = MirrorFeature(name=name, plane=r['plane'], scope='features',
                                    parents=[ids[p] for p in r['parents']])
        else:
            n = r['normal']
            if flip and (n != [0,0,1] or abs(r['origin'][2]) > 1e-8):
                raise ValueError('Noncoplanar mirror')
            plane = SketchPlane(tuple(r['origin']), tuple(n),
                                (1,0,0) if abs(n[0]) < .99 else (0,1,0), r['sketch'])
            s = Sketch(plane, r['sketch'])
            for curve in boundary(r['curves']):
                if curve['type'] == 'line':
                    s.add_line(plane.to_2d(curve['a']), plane.to_2d(curve['b']))
                else:
                    s.add_circle(plane.to_2d(curve['c']), curve['r'])
            if not r.get('distance') and data['rows'][0].get('direction') == 20995:
                rectangle(d, s, data['params'], data['rows'][0]['distance'])
            sk = d.add_feature(SketchFeature(name=r['sketch'], sketch=s))
            rev = (r['direction'] == 20994) ^ bool(flip)
            dist = r.get('distance')
            extent = ('symmetric' if r['direction'] == 20995 else 'distance') if dist else 'through_all'
            feature = ExtrudeFeature(name=name, operation=r['operation'], sketch_id=sk.id,
                                     distance=bind(d, data['params'], dist) if dist else '1',
                                     extent=extent, reversed=rev)
        ids[name] = d.add_feature(feature).id
        report = d.rebuild()
        if not report.ok or report.warnings:
            raise ValueError(name, report.errors, report.warnings)
    return d

from inventcraft.core import kernel



def drive(s, pid, exprs):
    origin = s.ensure_origin_point()
    for axis, expr in zip('xy', exprs):
        s.add_constraint('distance_'+axis, points=[origin, pid], expression=expr)


def rectangle(doc, s, params, end=None):
    if len(s.points) != 4 or len(s.entities) != 4:
        return
    points = [(pid, p.as_tuple()) for pid,p in s.points.items()]
    ranges = [sorted(set(round(p[i],7) for _,p in points)) for i in range(2)]
    if any(len(r) != 2 for r in ranges):
        return
    def match(a,b):
        return abs(a-b) < 1e-6
    if end is None and any(abs(sum(r)) > 1e-6 for r in ranges):
        return
    keys = []
    for a,b in ranges:
        hits = [name for name,(_,v) in params.items() if re.fullmatch('d[0-9]+',name) and match(v,b-a)]
        if len(hits)==2 and not end and ranges[0]==ranges[1]:
            hits = [hits[len(keys)]]
        if len(hits) != 1:
            return
        keys.append(hits[0])
    if end and (s.plane.normal != (0,1,0) or not match(s.plane.origin[2], params[end][1]/2)):
        return
    width, height = [bind(doc, params, key) for key in keys]
    for pid,(x,y) in points:
        if end:
            # Local Y points towards -Z. Keep the notch at its end margin.
            a,b = ranges[0]
            ex = str(a) if match(x,a) else f'{a} + {width}'
            ey = f'{ranges[1][1] + s.plane.origin[2]} - IC_{end}/2'
            if match(y,ranges[1][0]):
                ey += ' - ' + height
        else:
            ex = ('-' if x < 0 else '') + width + '/2'
            ey = ('-' if y < 0 else '') + height + '/2'
        drive(s, pid, (ex,ey))


def unpack(payload):
    import io, base64, zlib
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape
    shape = TopoDS_Shape()
    BRepTools.Read_s(shape, io.BytesIO(zlib.decompress(base64.b64decode(payload))), BRep_Builder())
    return shape


def lip(row, joined, thick, height, key):
    # Split the straight portions from the exact relief and cylindrical bend.
    # Slide each free corner along its own side, retaining miter angles.
    import numpy as np
    z = row['edges'][0][0][2]
    sign = 1 if z > 0 else -1
    sketch = Sketch(SketchPlane((0,0,z)), row['name']+' profil')
    roots = []
    for solid in kernel.solids(joined):
        face = max((f for f in kernel.faces(solid)
                    if all(abs(kernel.vertex_point(v)[2]-z)<1e-6 for v in kernel.vertices(f))),
                   key=kernel.face_area)
        verts = np.array([kernel.vertex_point(v)[:2] for v in kernel.vertices(face)])
        if len(verts) != 4:
            raise ValueError('Non-quadrilateral lip')
        for a,b in row['edges']:
            vec = np.subtract(b[:2], a[:2])
            side = vec/np.linalg.norm(vec)
            offsets = abs((verts-a[:2]) @ [-side[1],side[0]])
            high = np.abs(offsets-height) < 1e-5
            low = ~high
            if sum(high) == 2 and max(offsets[low]) < height-1e-4 and np.ptp(offsets[low]) < 1e-5:
                break
        else:
            raise ValueError('Unmatched flange edge')
        points = []
        for moving, group in [(False,low),(True,high)]:
            pair = sorted(verts[group],key=lambda x:x @ side)
            if not moving:
                anchor = pair
            for i,p in enumerate(pair):
                pid = sketch.add_point(*p)
                points.append(pid)
                if moving:
                    slopes = (p-anchor[i])/(height-offsets[low][0])
                    drive(sketch, pid, [f'{x:.12f} + ({m:.14f}) * ({key} - {height})'
                                        for x,m in zip(p,slopes)])
                else:
                    sketch.points[pid].fixed = True
        for i,j in [(0,1),(1,3),(3,2),(2,0)]:
            sketch.add_line_ids(points[i],points[j])
        prism = kernel.extrude(face,(0,0,-sign),thick)
        roots.extend(kernel.solids(kernel.boolean(solid,prism,'cut')))
    return sketch, kernel.compound(roots), sign > 0


def promote(d, record, meta):
    params = {p['Name']:(p['Expression'],float(p['Value'])*10)
              for p in meta['Parameters'] if p['Units']=='mm'}
    attrs = {f['Name']:f for f in meta['Features']}
    features = {f.name:f for f in d.features}
    groups = {name:[f.id] for name,f in features.items()}
    partial, converted = [], []
    from inventcraft_plugin_ipt_bridge.ipt_history import pack
    from dataclasses import replace
    for row in record['features']:
        name = row['name']
        f = features.get(name)
        if not f:
            continue
        if f.type_name == 'flange' and attrs[name].get('heightParameter'):
            f.height = bind(d,params,attrs[name]['heightParameter'])
        if f.type_name == 'contour_flange' and row['direction']==20993 and attrs[name].get('widthParameter'):
            contour(d,params,attrs[name]['widthParameter'])
        if f.type_name == 'sheet_face' and len(record['features']) == 1:
            rectangle(d, d.features[0].sketch, params)
        if f.type_name == 'extrude' and row['kind']=='punch':
            key = name+':Cap'
            if key in params and abs(2*row['initial_radius']-params[key][1]) < 1e-6:
                for c in features[row['sketch']].sketch.constraints.values():
                    if c.kind == 'diameter':
                        c.expression = bind(d,params,key)
        if row['kind']=='round':
            for j,g in enumerate(row['groups'],1):
                param = attrs[name].get('radiusParameter'+str(j))
                if param and abs(params[param][1]-g['radius']) < 1e-6:
                    features[name if j==1 else name+' '+str(j)].radius = bind(d,params,param)
        if f.type_name != 'ipt_solid_tool' or f.operation != 'pair':
            continue
        pos = d.features.index(f)
        if row['kind'] == 'mirror':
            parents = [i for p in row['parents'] for i in groups[p]]
            d.features[pos] = MirrorFeature(id=f.id, name=name, plane=row['plane'],
                                            scope='features', parents=parents)
            converted.append(name)
            continue
        cut, join = f.payload.split(':')
        if row.get('ide','').lower().endswith('emboss.ide'):
            groups[name] = emboss(d,pos,row,cut,join,params,record['thickness'])
            converted.append(name)
            continue
        f.operation, f.payload = 'cut', cut
        other = replace(f, id=0, name=name+' +', operation='join', payload=join)
        d.add_feature(other, pos+1)
        groups[name].append(other.id)
        if row['kind'] == 'flange':
            # Inclined mitered walls lack the common end plane used by lip().
            # Keep their exact operands independent from the other live features.
            if abs(float(row['angle'].replace(',','.').split()[0])-90)>1e-6:
                f.name,other.name = name+' kaynak kesimi',name+' kaynak bükümü'
                continue
            p = attrs[name]['heightParameter']
            thick = record['thickness']
            sk, root, rev = lip(row,unpack(join),thick,params[p][1],bind(d,params,p))
            other.payload = pack(root)
            f.name, other.name = name+' kesim', name+' büküm'
            sf = d.add_feature(SketchFeature(name=sk.name, sketch=sk),pos+2)
            tip = d.add_feature(ExtrudeFeature(name=name, sketch_id=sf.id, distance='Thickness',
                                               reversed=rev,operation='join'),pos+3)
            groups[name].append(tip.id)
            partial.append(name)
    report = d.rebuild()
    if not report.ok or report.warnings:
        raise ValueError(report.errors,report.warnings)
    return partial, converted

def emboss(d, pos, row, cut, join, params, thick):
    """Revolve the axial section of a conical annular punch, including the offset wall."""
    import numpy as np
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from inventcraft.core.features import RevolveFeature
    curves = [BRepAdaptor_Curve(e) for e in kernel.edges(unpack(cut))]
    circles = sorted([a.Circle() for a in curves if a.GetType()==GeomAbs_Circle],
                     key=lambda c:c.Radius())
    inner, outer = circles
    o = np.array(outer.Location().Coord())
    n = (o-np.array(inner.Location().Coord()))/thick
    if abs(np.linalg.norm(n)-1)>1e-6 or abs(n[2])>1e-7:
        raise ValueError('Unsupported emboss axis')
    normal = np.cross([0,0,1],n)
    plane = SketchPlane(tuple(o),tuple(normal),(0,0,1),'Punch')
    section = BRepAlgoAPI_Section(unpack(join),gp_Pln(gp_Pnt(*o),gp_Dir(*normal)))
    lines = []
    for e in kernel.edges(section.Shape()):
        a = BRepAdaptor_Curve(e)
        if a.GetType()!=GeomAbs_Line:
            raise ValueError('Unsupported non-linear emboss')
        pair = []
        for t in (a.FirstParameter(),a.LastParameter()):
            pt = tuple(round(x,12) for x in plane.to_2d(a.Value(t).Coord()))
            pair.append(next((q for line in lines for q in line if math.dist(pt,q)<1e-7),pt))
        if min(p[0] for p in pair)>0:
            lines.append(pair)
    pts = sorted({p for pair in lines for p in pair})
    if len(pts)!=10 or len(lines)!=10:
        raise ValueError('Unsupported emboss section',pts)
    a,b,p,q,u,v,w,x,y,z = pts
    if abs(q[1]-a[1])+abs(p[1]-b[1])+abs(y[1]+thick)>1e-6:
        raise ValueError('Unsupported wall')
    key, = [k for k in row['inputs'] if abs(params[k][1]-p[0])<1e-6]
    radius = bind(d,params,key)
    dx = f'({u[0]} - {radius})'
    dy = u[1]-p[1]
    off = f'({thick} * sqrt({dx}*{dx} + {dy*dy}))'
    # Intersect the offset first slope with the bottom and next offset slope.
    m = (x[1]-v[1])/(x[0]-v[0])
    qx = f'{u[0]} + ({dx}*({q[1]-u[1]}) + {off})/{dy}'
    vx = f'{u[0]} + ({dx}*({v[1]-u[1]+m*(u[0]-v[0])}) + {off})/({dy}-{dx}*({m}))'
    vy = f'{v[1]} + ({m})*(({vx}) - {v[0]})'
    moving = {a:(f'{radius} - {p[0]-a[0]}',str(a[1])),
              b:(f'{radius} - {p[0]-b[0]}',str(b[1])),
              p:(radius,str(p[1])), q:(qx,str(q[1])), v:(vx,vy)}
    name = row['name']
    wall = Sketch(plane,name+' kesit')
    for pair in lines:
        wall.add_line(*pair)
    for pid, point in list(wall.points.items()):
        if point.as_tuple() in moving:
            drive(wall, pid, moving[point.as_tuple()])
        else:
            point.fixed = True
    old = d.features.pop(pos)
    # The constant mouth also identifies a formed punch during unfolding.
    from dataclasses import replace
    mouth = replace(old,id=0,name=name+' kesim',operation='cut',payload=cut,source_kind='tool')
    d.add_feature(mouth,pos)
    sk = d.add_feature(SketchFeature(name=wall.name,sketch=wall),pos+1)
    rev = RevolveFeature(id=old.id,name=name,axis='Y',sketch_id=sk.id,operation='join')
    d.add_feature(rev,pos+2)
    return [mouth.id,rev.id]

def contour(d, params, key):
    # Centered faces and equally pitched holes on a full-length support.
    base = d.features[1]
    width = float(base.width)
    name = bind(d,params,key)
    base.width = name
    for f in d.features[2:]:
        if f.type_name != 'sketch':
            continue
        s = f.sketch
        if abs(s.plane.origin[2]-width)>1e-6 or abs(s.plane.xdir[2]+1)>1e-6:
            continue
        pts = [(pid,p.x) for pid,p in s.points.items()]
        xs = sorted(set(round(x,7) for _,x in pts))
        if len(xs)<2 or abs(xs[0]+xs[-1]-width)>1e-6:
            raise ValueError('Unsymmetrical support')
        circles = all(e.kind=='circle' for e in s.entities.values())
        for pid,x in pts:
            ratio = (x-xs[0])/(xs[-1]-xs[0]) if circles else .5
            if ratio>1e-8:
                s.add_constraint('distance_x', points=[s.ensure_origin_point(),pid],
                                 expression=f'{x} + {ratio} * ({name} - {width})')


def verify_motion(path, d, key, work, probes=None):
    """Reject inferred dimension bindings unless a second Inventor shape agrees."""
    from ipt_com import session, _typed, _translate, STEP_ID
    from inventcraft.core import fileio
    from inventcraft_plugin_ipt_bridge.ipt_history import compare
    name = 'IC_'+re.sub('[^a-zA-Z0-9_]', '_', key)
    target = d.params[name].value+2
    if probes is None:
        ref = work/(key+'-plus2.step')
        with session() as (app,owned):
            src = _typed(app.Documents.Open(str(path),False))
            owned.append(src)
            p = src.ComponentDefinition.Parameters.Item(key)
            p.Value = target/10
            if not src.Update2(False) or abs(p.Value*10-target)>1e-6:
                raise ValueError('Inventor rejected '+key)
            _translate(app, src, ref, STEP_ID)
    else:
        row = probes['refs'][key]
        target = row['target']
        if (not re.fullmatch(r'probe-[0-9]+\.step',row['file'])
                or abs(target-d.params[name].value)<1e-6):
            raise ValueError('Geçersiz ölçü referansı')
        ref = work/row['file']
    original = d.params[name].expression
    try:
        d.params.set_expression(name,str(target))
        r = d.rebuild()
        if (not r.ok or not kernel.is_valid(d.shape)
                or sum(compare(d.shape,fileio.read_step(str(ref))))>1e-4):
            raise ValueError('Probe mismatch '+key)
    finally:
        d.params.set_expression(name,original)
        if not d.rebuild().ok:
            raise ValueError('Probe restore failed')

def attached_holes(path, doc, record, meta, probes=None):
    """Measure only cut sketches supported by editable native flanges."""
    import copy
    from ipt_motion import enrich, sample, expressions
    features = {f.name:f for f in doc.features}
    owners = {s['name']:s.get('owner') for s in meta['Sketches']}
    for name,f in features.items():
        if f.type_name!='flange' or not f.height.startswith('IC_') or name not in owners.values():
            continue
        data = copy.deepcopy(record)
        if probes is None:
            enrich(data,name,lambda mm:sample(path,name,mm))
        else:
            if not probes['holes'].get(name):
                raise ValueError('Büküm ölçümü doğrulanamadı · '+name)
            pair = iter(probes['holes'][name])
            enrich(data,name,lambda mm:next(pair))
        data['motion']['parameter'] = f.height
        for row in data['features']:
            if owners.get(row.get('sketch'))!=name:
                continue
            for c in row.get('curves',[]):
                if not c.get('samples'):
                    continue
                s = features[row['sketch']].sketch
                centre = s.plane.to_2d(c['c'])
                pid, = [i for i,p in s.points.items() if math.dist(centre,p.as_tuple())<1e-6]
                pair = [s.plane.to_2d(x) for x in c['samples']]
                for axis,expr in expressions(centre,pair,data['motion']).items():
                    s.add_constraint('distance_'+'xy'[axis],points=[s.ensure_origin_point(),pid],
                                     expression=expr)
        if not doc.rebuild().ok:
            raise ValueError('Flange attachment failed '+name)



def recover_measures(model, folder, meta, history, probes):
    """Isolate working drivers when a shared flange probe failed in Inventor."""
    from inventcraft_plugin_ipt_bridge.ipt_history import compare
    params = {p['Name']:(p['Expression'],float(p['Value'])*10)
              for p in meta['Parameters'] if p['Units']=='mm'}
    heights = {f.get('heightParameter'):f['Name'] for f in meta['Features'] if f.get('heightParameter')}
    punches = {f['name']+':Cap':f for f in history['features']
               if f['kind']=='punch' and f.get('initial_radius')}
    def attach(doc, key):
        lookup = {f.name:f for f in doc.features}
        if key in heights:
            f = lookup[heights[key]]
            if f.type_name!='flange':raise ValueError('Sabit flanş')
            f.height = bind(doc,params,key)
        else:
            row = punches[key]
            if lookup[row['name']].type_name!='extrude' or abs(2*row['initial_radius']-params[key][1])>1e-6:
                raise ValueError('Zımba ölçüsü farklı')
            sk = lookup[row['sketch']].sketch
            cs = [c for c in sk.constraints.values() if c.kind=='diameter']
            if not cs:raise ValueError('Çap kısıtı bulunamadı')
            for c in cs:c.expression=bind(doc,params,key)
    best = Document.load(str(model))
    baseline = best.shape
    accepted,issues = [],dict(probes['issues'])
    for key in probes['refs']:
        if key not in heights and key not in punches:continue
        try:
            trial = Document.load(str(model),build=False)
            for k in accepted+[key]:attach(trial,k)
            attached_holes(None,trial,history,meta,probes)
            if not trial.rebuild().ok or trial.last_report.warnings:
                raise ValueError('Yeniden oluşturma başarısız')
            verify_motion(None,trial,key,folder,probes)
            if not kernel.is_valid(trial.shape) or sum(compare(baseline,trial.shape))>1e-4:
                raise ValueError('Başlangıç geometrisi değişti')
            best = trial
            accepted.append(key)
            print('Doğrulandı',key,flush=True)
        except Exception as exc:
            issues[key] = str(exc)
            print('Sabit tutuldu',key,exc,flush=True)
    return best,accepted,issues
