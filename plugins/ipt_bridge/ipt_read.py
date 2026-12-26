"""Read supported Inventor sheet-metal histories. Never save a source document."""
import hashlib
import json
import math
from pathlib import Path
from win32com.client import CastTo as cast, constants as K


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def xyz(point):
    return [round(getattr(point, k)*10, 12) for k in 'XYZ']


def bounds(face):
    box = face.Evaluator.RangeBox
    return xyz(box.MinPoint) + xyz(box.MaxPoint)


def sketch_data(sketch, base=False):
    s = cast(sketch, 'PlanarSketch')
    record = dict(sketch=s.Name)
    if base:
        n = xyz(s.PlanarEntityGeometry.Normal)
        require(n == [0, 0, 10] and abs(s.PlanarEntityGeometry.RootPoint.Z) < 1e-7,
                'First sheet face must start on XY')
    else:
        face = cast(s.PlanarEntity, 'Face')
        require(face.SurfaceType == 5890, 'Non-planar support')
        record['support'] = bounds(face)
    return record, lambda p: xyz(s.SketchToModelSpace(p.Geometry))


def mixed_profile(rec, profile, world, base, definition):
    curves = []
    for path in profile:
        require(path.Closed, 'Open profile')
        for item in path:
            obj = item.SketchEntity
            if obj.Type == K.kSketchCircleObject:
                obj = cast(obj, 'SketchCircle')
                curves.append(dict(type='circle', c=world(obj.CenterSketchPoint), r=obj.Radius*10))
            elif obj.Type == K.kSketchArcObject:
                obj = cast(obj, 'SketchArc')
                curves.append(dict(type='arc', c=world(obj.CenterSketchPoint),
                                   a=world(obj.StartSketchPoint), b=world(obj.EndSketchPoint),
                                   sweep=abs(obj.SweepAngle)))
            elif obj.Type == K.kSketchLineObject:
                curves.append(dict(type='line',a=world(item.StartSketchPoint), b=world(item.EndSketchPoint)))
            else:
                raise ValueError(f'Unsupported profile curve {obj.Type}')
    return dict(rec, curves=curves, kind='sheet' if base else 'cut',
                reverse=base and definition.Direction==20994)


def profile(feature, base, *, attached_sheet=False):
    d = feature.Definition
    p = d.Profile
    rec, world = sketch_data(p.Parent, base)
    if attached_sheet:
        rec["sheet_normal"] = xyz(cast(p.Parent, "PlanarSketch").PlanarEntityGeometry.Normal)
        base = True  # A face uses the thickness, not a cut extent.
    if not base and d.ExtentType == K.kThroughAllExtent:
        axis = cast(p.Parent, 'PlanarSketch').PlanarEntityGeometry.Normal
        rec['through'] = [cast(d.Extent, 'ThroughAllExtent').Direction, xyz(axis)]
    if not base and d.ExtentType != K.kThroughAllExtent:
        require(d.ExtentType == K.kDistanceExtent, 'Unsupported cut extent')
        extent = cast(d.Extent, 'DistanceExtent')
        require(extent.Direction == 20994, 'Positive or symmetric distance cut')
        rec['distance'] = extent.Distance.Expression
    s = cast(p.Parent, 'PlanarSketch')
    single = (p.Count==1 and p.Item(1).Count==1 and s.SketchCircles.Count==1
              and p.Item(1).Item(1).SketchEntity.Type==K.kSketchCircleObject)
    if (s.SketchCircles.Count or s.SketchArcs.Count) and not (
            single and (any(l.Reference for l in s.SketchLines) or
                        (s.DimensionConstraints.Count==1 and s.DimensionConstraints.Item(1).Type==83906560))):
        return mixed_profile(rec, p, world, base, d)
    if s.SketchCircles.Count:
        require(s.SketchCircles.Count == 1 and p.Count == 1 and p.Item(1).Count == 1 and
                p.Item(1).Item(1).SketchEntity.Type == K.kSketchCircleObject, 'Expected single circle')
        circle = s.SketchCircles.Item(1)
        centre = world(circle.CenterSketchPoint)
        rec.update(centre=centre, radius=circle.Radius*10)
        offsets = {}
        for dim in s.DimensionConstraints:
            if dim.Type == 83906560:
                rec['diameter'] = dim.Parameter.Expression
            elif dim.Type == 83905792:
                dim = cast(dim, 'TwoPointDistanceDimConstraint')
                require(world(dim.PointTwo) == centre, 'Unsupported projected dimension')
                anchor = world(dim.PointOne)
                lines = [[world(l.StartSketchPoint),world(l.EndSketchPoint)]
                         for l in s.SketchLines if l.Reference]
                line, = [line for line in lines if anchor in line]
                require(rec.get('anchor',anchor)==anchor, 'Mixed dimension anchors')
                rec.update(anchor=anchor, projection=line)
                offsets[dim.Orientation] = dim.Parameter.Value*10
            else:
                raise ValueError(f'Unsupported circular profile dimension {dim.Type}')
        if offsets:
            require(set(offsets)=={19201,19202}, 'Expected horizontal and vertical dimensions')
            rec['distances'] = sorted(offsets.values())
        return dict(rec, kind='sheet' if base else 'cut', reverse=base and d.Direction==20994)
    loops = []
    for path in p:
        require(path.Closed, 'Open profile')
        pts = []
        for entity in path:
            require(entity.SketchEntity.Type == K.kSketchLineObject, 'Expected line profile')
            pts.append(world(entity.StartSketchPoint))
        require(len(pts) >= 3, 'Degenerate profile')
        loops.append(pts)
    return dict(rec, loops=loops, kind='sheet' if base else 'cut',
                reverse=base and d.Direction == 20994)


def edge_record(e):
    require(e.GeometryType == K.kLineSegmentCurve, 'Curved flange edge')
    return [xyz(v.Point) for v in (e.StartVertex, e.StopVertex)]


def flange(f, cd):
    d = f.Definition
    extent = cast(d.HeightExtent, 'DistanceHeightExtent')
    require(extent.HeightDatumType == 75521, 'Unsupported flange height datum')
    require(d.BendPosition in (75009, 75010), 'Unsupported bend position')
    edges = list(d.Edges or [])
    require(edges, 'Missing original edge')
    w = d.DefaultWidthExtent
    rec = dict(kind='flange', position='inside' if d.BendPosition == 75009 else 'adjacent',
               flipped=extent.FlangeDirection == 20994, height=extent.Distance.Expression,
               angle=d.FlangeAngle.Expression, radius=d.BendRadius.Expression,
               edges=[edge_record(e) for e in edges])
    for e in edges:
        local = d.GetWidthExtent(e)
        require(not local or local.Type == w.Type, 'Per-edge width override')
    if w.Type == 83996672:
        require(len(edges) == 1 and d.BendPosition == 75010, 'Only single adjacent centred bends')
        opt = d.BendOptions
        style = opt.BendReliefShape
        if style == 27907:
            style = cd.ActiveSheetMetalStyle.BendReliefShape
        require(style == 27905, f'Unsupported bend relief {style}')
        rec.update(width=cast(w, 'CenteredWidthExtent').Width.Expression,
                   gap=opt.BendReliefWidth.Value*10, depth=opt.BendReliefDepth.Value*10)
    else:
        require(w.Type == 83996416, f'Unsupported width extent {w.Type}')
    return rec


def punch(f, thickness):
    pts = list(f.PunchCenterPoints)
    rec, world = sketch_data(pts[0].Parent)
    centres = [world(p) for p in pts]
    faces = list(f.Faces)
    require(len(faces) == len(pts) and all(face.SurfaceType == 5891 for face in faces),
            'Expected one cylindrical wall per punch')
    diameter = faces[0].Geometry.Radius*20
    for face in faces:
        require(abs(face.Geometry.Radius*20-diameter) < 1e-6 and
                abs(face.Evaluator.Area*100 - math.pi*diameter*thickness) < 1e-4,
                'Only full round through punches')
    param, = [cast(i, 'iFeatureParameterInput').Parameter for i in f.iFeatureDefinition.iFeatureInputs]
    require(abs(param.Value*10-diameter) < 1e-6, 'Unknown punch size input')
    return dict(rec, kind='punch', centres=centres, diameter=param.Expression, initial_radius=diameter/2)


def mirror(raw):
    f = cast(raw, 'MirrorFeature')
    require(not f.MirrorOfBody, 'Body mirror')
    wp = cast(f.MirrorPlaneEntity, 'WorkPlane')
    rec = dict(kind='mirror', parents=[p.Name for p in f.ParentFeatures])
    if wp.DefinitionType == 12041:
        normal = [abs(v) for v in xyz(wp.Plane.Normal)]
        require(10 in normal and xyz(wp.Plane.RootPoint)==[0,0,0], 'Non-origin plane')
        rec['plane'] = ('YZ','XZ','XY')[normal.index(10)]
    elif wp.DefinitionType == 12038:
        definition = cast(wp.Definition, 'PlaneAndOffsetWorkPlaneDef')
        support = cast(definition.Plane, 'Face')
        rec.update(plane=wp.Name, support=bounds(support),
                   normal=xyz(wp.Plane.Normal), offset=definition.Offset.Expression)
    else:
        raise ValueError('Unsupported mirror plane')
    return rec


def read_document(doc, path):
    cd = cast(doc.ComponentDefinition, 'SheetMetalComponentDefinition')
    ft = cast(cd.Features, 'SheetMetalFeatures')
    require(cd.SurfaceBodies.Count == 1, 'Expected a single sheet-metal solid')
    params = {p.Name:p.Expression for p in cd.Parameters.UserParameters}
    t = cd.Thickness.Value*10
    result = dict(schema=1, source=path.name, sha256=digest(path), params=params,
                  volume=cd.MassProperties.Volume*1000, thickness=t,
                  unfold=dict(name=cd.UnfoldMethod.Name, type=cd.UnfoldMethod.UnfoldMethodType),
                  k=doc.UnitsOfMeasure.GetValueFromExpression(cd.UnfoldMethod.kFactor, 'ul'))
    chain = list(ft)
    require(all(f.HealthStatus == 11778 for f in chain), 'Unhealthy or suppressed feature')
    rows = []
    parent = None
    for raw in reversed(chain):
        name, kind = raw.Name, raw.Type
        print(path.name, name, kind, flush=True)
        if kind == 83921152:
            require(cd.ReferenceComponents.DerivedPartComponents.Count == 1 and raw is chain[0],
                    'Expected a single derived root')
            dc = cd.ReferenceComponents.DerivedPartComponents.Item(1)
            scale = cast(dc.Definition, 'DerivedPartUniformScaleDef')
            require(not scale.Mirror and abs(scale.ScaleFactor-1) < 1e-8, 'Transformed derived root')
            parent = Path(dc.ReferencedDocumentDescriptor.ReferencedDocument.FullFileName).resolve()
            rec = dict(kind='derived', source=parent.name, sha256=digest(parent))
        elif kind == K.kFaceFeatureObject:
            require(raw is chain[0], 'Only first sheet face supported')
            rec = profile(cast(raw, 'FaceFeature'), True)
        elif kind == K.kCutFeatureObject:
            f = cast(raw, 'CutFeature')
            f.SetEndOfPart(True)
            rec = profile(f, False)
        elif kind == 83911680:
            f = cast(raw, 'FilletFeature')
            f.SetEndOfPart(True)
            fd = f.FilletDefinition
            require(fd.EdgeSetCount == 1, 'Only one fillet radius group')
            group = cast(fd.EdgeSetItem(1), 'FilletConstantRadiusEdgeSet')
            rec = dict(kind='fillet', radius=group.Radius.Expression,
                       edges=[edge_record(e) for e in group.Edges])
        elif kind == 83913216:
            rec = mirror(raw)
        elif kind == K.kFlangeFeatureObject:
            f = cast(raw, 'FlangeFeature')
            f.SetEndOfPart(True)
            rec = flange(f, cd)
        elif kind == 151002368:
            f = cast(raw, 'PunchToolFeature')
            f.SetEndOfPart(False)
            rec = punch(f, t)
            f.SetEndOfPart(True)
            rec['support'] = sketch_data(list(f.PunchCenterPoints)[0].Parent)[0]['support']
        else:
            raise ValueError(f'Unsupported Inventor feature {kind} ({name})')
        rows.append(dict(rec, name=name))
    result['features'] = rows[::-1]
    return result, parent


def extract(path, ancestors=()):
    from ipt_com import session, _typed
    path = path.resolve(strict=True)
    require(path.suffix.lower()=='.ipt' and path not in ancestors, 'Invalid or cyclic IPT dependency')
    before = digest(path)
    with session() as (app, owned):
        doc = _typed(app.Documents.Open(str(path), False))
        owned.append(doc)
        data, parent = read_document(doc, path)
    require(before == digest(path) == data['sha256'], 'Source changed during extraction')
    if parent:
        data['base'] = extract(parent, ancestors+(path,))
        require(data['base']['sha256'] == data['features'][0]['sha256'], 'Dependency changed')
    return data


if __name__ == '__main__':
    import sys
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    from ipt_com import shutdown
    target = Path(sys.argv[2])
    target.mkdir(parents=True, exist_ok=False)
    try:
        for name in sys.argv[3:]:
            part = Path(name)
            with (target/(part.stem+'.json')).open('x', encoding='utf8') as stream:
                json.dump(extract(part), stream, indent=2, ensure_ascii=False)
    finally:
        shutdown()
