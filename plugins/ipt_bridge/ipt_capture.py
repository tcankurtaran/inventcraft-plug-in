"""Capture a read-only Inventor history and independent folded and flat references."""
import json
import math
from pathlib import Path
from win32com.client import CastTo as cast
from ipt_read import digest, xyz, bounds, edge_record, flange, profile, sketch_data, punch, require, mirror


def rectangle(f):
    parents = [x.Name for x in f.ParentFeatures]
    positions = []
    for e in f.PatternElements:
        if not e.Suppressed:
            positions.append(xyz(e.Transform.Translation))
    return dict(kind='array', parents=parents, positions=positions,
                count=f.XCount.Value, spacing=f.XSpacing.Value*10)


def tool(f, t):
    pts = list(f.PunchCenterPoints)
    rec, world = sketch_data(pts[0].Parent)
    rec.update(kind='tool', centres=[world(p) for p in pts], angle=f.Angle.Value,
               surfaces=[g.SurfaceType for g in f.Faces])
    descriptor = f.iFeatureTemplateDescriptor
    rec['ide'] = Path(descriptor.LastKnownSourceFileName).name
    rec['identity'] = descriptor.InternalName
    rec['inputs'] = {}
    for item in f.iFeatureDefinition.iFeatureInputs:
        try:
            param = cast(item, 'iFeatureParameterInput').Parameter
            rec['inputs'][item.Name] = [param.Expression, param.Value, param.Units]
        except Exception:
            rec['inputs'][item.Name] = None
    try:
        rec.update(punch(f, t))
    except Exception as exc:
        rec['detail'] = str(exc)
    return rec


def capture(path, folder, active):
    from contextlib import nullcontext
    from ipt_com import session, _typed, _translate, STEP_ID
    out = dict(source=path.name, sha256=digest(path), schema=1)
    folder.mkdir(parents=True, exist_ok=False)
    with nullcontext(active) as (app, owned, doc):
        cd = cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
        ft = cast(cd.Features,'SheetMetalFeatures')
        try:
            if doc.ReferencedDocumentDescriptors.Count==0:
                refs={}
                for ref in doc.File.ReferencedFileDescriptors:
                    dep=Path(ref.FullFileName)
                    if (dep.parent!=path.parent or dep.suffix.lower() not in ('.dwg','.xlsx','.xls','.dxf')
                            or ref.ReferenceMissing or ref.ReferenceDisabled or dep.resolve().parent!=path.parent):
                        raise ValueError('Unresolved link')
                    refs[dep.name]=digest(dep)
                out['local_dependencies']=refs
        except Exception:
            out['local_dependencies']=None
        m = cd.UnfoldMethod
        t = cd.Thickness.Value*10
        out.update(params={p.Name:p.Expression for p in cd.Parameters.UserParameters},
                   thickness=t, radius=cd.BendRadius.Value*10,
                   volume=cd.MassProperties.Volume*1000,
                   unfold=dict(name=m.Name, type=m.UnfoldMethodType),
                   k=doc.UnitsOfMeasure.GetValueFromExpression(m.kFactor,'ul'))
        def step(document, name):
            _translate(app,document,str(folder/(name+'.step')),STEP_ID)
        print('Katı referansı kaydediliyor', flush=True)
        step(doc,'folded')
        if m.UnfoldMethodType==28674:
            try:
                m.WriteBendTableToFile(str(folder/'table.txt'))
            except Exception as exc:
                out['table_issue']=str(exc)
        try:
            print('Açınım okunuyor', flush=True)
            if not cd.HasFlatPattern:
                cd.Unfold()
                cd.FlatPattern.ExitEdit()
            flat=cd.FlatPattern
            out['flat'] = dict(size=[flat.Length*10,flat.Width*10], bends=[])
            body=app.TransientBRep.Copy(flat.Body)
            target=_typed(app.Documents.Add(12290,'',False))
            owned.append(target)
            target.ComponentDefinition.Features.NonParametricBaseFeatures.Add(body)
            step(target,'flat')
            target.Close(True)
            owned.pop()
            out['flat']['edges']=[edge_record(edge) for edge_type in (64004,64005)
                                 for edge in flat.GetEdgesOfType(edge_type,True)]
            for bend in flat.FlatBendResults:
                if not bend.IsOnBottomFace:
                    out['flat']['bends'].append(dict(angle=math.degrees(bend.Angle),
                        radius=bend.InnerRadius*10, line=edge_record(bend.Edge)))
        except Exception as exc:
            out['flat_issue']=str(exc)
        chain=list(ft)
        rows=[dict(name=f.Name, type=f.Type, health=f.HealthStatus, kind='unmapped') for f in chain]
        out['features']=rows
        position=len(chain)-1
        for i in reversed(range(len(chain))):
            raw=chain[i]
            r=rows[i]
            print(f"  [{len(chain)-i}/{len(chain)}]  {r['name']}",flush=True)
            kind=r['type']
            if r['health']==11783 or raw.Suppressed:
                r['kind']='suppressed'
                continue
            try:
                if position!=i:
                    raw.SetEndOfPart(False)
                position=i
                if i == len(chain)-1:
                    from shutil import copyfile
                    copyfile(folder/'folded.step',folder/(str(i)+'.step'))
                else:
                    step(doc,str(i))
                r['volume']=cd.MassProperties.Volume*1000
                if kind==151002368:
                    f=cast(raw,'PunchToolFeature')
                    r.update(tool(f,t))
                if kind==83913728:
                    r.update(rectangle(cast(raw,'RectangularPatternFeature')))
                if kind==83912192:
                    f=cast(raw,'HoleFeature')
                    r.update(kind='hole',diameter=f.HoleDiameter.Value*10,
                             walls=[bounds(g) for g in f.Faces if g.SurfaceType==5891])
                if kind==151000832 and i==0:
                    r.update(profile(cast(raw,'FaceFeature'),True))
                if kind==151001856:
                    r.update(kind='contour')
                if i==0:
                    continue
                raw.SetEndOfPart(True)
                position=i-1
                if kind==83913216:
                    r.update(mirror(raw))
                if kind==151000832:
                    r.update(profile(cast(raw,'FaceFeature'),False,attached_sheet=True))
                if kind==83912192:
                    hole = cast(raw,'HoleFeature')
                    if hole.ExtentType==20743 and hole.HoleType==21505:
                        points = list(hole.HoleCenterPoints)
                        placement, world = sketch_data(points[0].Parent)
                        r.update(placement, centres=[world(p) for p in points],
                                 hole_diameter=hole.HoleDiameter.Expression)
                if kind==83911680:
                    definition = cast(raw,'FilletFeature').FilletDefinition
                    require(definition.EdgeSetCount==1,'Multiple fillet sets')
                    group = cast(definition.EdgeSetItem(1),'FilletConstantRadiusEdgeSet')
                    r.update(kind='fillet',radius=group.Radius.Expression,
                             edges=[edge_record(e) for e in group.Edges])
                if kind==150998016:
                    r.update(profile(cast(raw,'CutFeature'),False))
                if kind==151001344:
                    f=cast(raw,'FlangeFeature')
                    r.update(position_code=f.Definition.BendPosition, width_code=f.Definition.DefaultWidthExtentType)
                    r.update(flange(f,cd))
                if kind==150999808:
                    d=cast(raw,'CornerRoundFeature').Definition
                    groups=[]
                    for j in range(1,d.EdgeSetCount+1):
                        g=d.EdgeSetItem(j)
                        groups.append(dict(radius=g.Radius.Value*10,edges=[edge_record(e) for e in g.Edges]))
                    r.update(kind='round',groups=groups)
                if kind==151002368:
                    r['support']=sketch_data(list(f.PunchCenterPoints)[0].Parent)[0]['support']
            except Exception as exc:
                r['error']=str(exc)
        require(digest(path)==out['sha256'],'Source changed')
        (folder/'record.json').write_text(json.dumps(out,ensure_ascii=False,indent=2), encoding='utf8')


def contour(f):
    definition = f.Definition
    extent = cast(definition.DefaultWidthExtent, 'DistanceExtent')
    path = list(definition.Path)
    sketch = cast(path[0].SketchEntity.Parent,'PlanarSketch')
    points=[]
    for item in path:
        line=cast(item.SketchEntity,'SketchLine')
        a,b=[xyz(sketch.SketchToModelSpace(p.Geometry)) for p in (line.StartSketchPoint,line.EndSketchPoint)]
        if item.OpposedToSketchEntity:
            a,b=b,a
        if not points:
            points.append(a)
        require(math.dist(points[-1],a)<1e-5,'Contour gap')
        points.append(b)
    return dict(kind='contour', sketch=sketch.Name, points=points,
                normal=xyz(sketch.PlanarEntityGeometry.Normal), width=extent.Distance.Value*10,
                direction=extent.Direction, side=definition.ExtentDirection, radius=definition.BendRadius.Value*10)


def tool_curves(f):
    s=cast(list(f.PunchCenterPoints)[0].Parent,'PlanarSketch')
    plane=s.PlanarEntityGeometry
    curves=[]
    for face in f.Faces:
        for e in face.Edges:
            if any(abs(plane.DistanceTo(p))>1e-6 for p in
                   (e.StartVertex.Point,e.StopVertex.Point,e.PointOnEdge)):
                continue
            a,b=xyz(e.StartVertex.Point),xyz(e.StopVertex.Point)
            from win32com.client import constants as K
            if e.GeometryType==K.kLineSegmentCurve:
                curves.append(dict(type='line',a=a,b=b))
            elif e.GeometryType==K.kCircularArcCurve:
                curves.append(dict(type='arc',a=a,b=b,c=xyz(e.Geometry.Center),mid=xyz(e.PointOnEdge)))
            else:
                raise ValueError('Non-planar tool geometry')
    require(len(curves)>=3,'Missing punch perimeter')
    return curves


def catalog_index(folder):
    from win32com.client import Dispatch
    apprentice=Dispatch('Inventor.ApprenticeServer')
    rows=[]
    for path in sorted(folder.rglob('*.ide')):
        if 'OldVersions' in path.parts:
            continue
        row=dict(file=path.relative_to(folder).as_posix(),sha256=digest(path))
        try:
            doc=apprentice.Open(str(path))
            try:
                row['identity']=doc.InternalName
            finally:
                apprentice.Close()
        except Exception as exc:
            row['error']=str(exc)
        rows.append(row)
    return rows


def supplement(path, folder, library, catalog=None):
    """Read profile geometry at its native history position and IDE identity."""
    from ipt_com import session, _typed
    record=json.loads((folder/'record.json').read_text(encoding='utf8'))
    require(record['sha256']==digest(path),'Modified source')
    with session() as (app,owned):
        doc=_typed(app.Documents.Open(str(path),False))
        owned.append(doc)
        cd=cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
        features=list(cast(cd.Features,'SheetMetalFeatures'))
        record['parameters']={p.Name:dict(expression=p.Expression,units=p.Units,value=p.Value)
                              for p in cd.Parameters if p.Units in ('mm','ul','deg')}
        if features[0].Type==151000832:
            try:
                record['features'][0].update(profile(cast(features[0],'FaceFeature'),True))
            except Exception as error:
                record['features'][0]['extra_issue']=str(error)
        for seq,(raw,r) in enumerate(reversed(list(zip(features,record['features']))),1):
            print(f"  [{seq}/{len(features)}]  {r['name']}",flush=True)
            if r['kind']=='suppressed':
                continue
            try:
                if r['type']==150998016 and (r.get('error') or r['kind']!='cut'):
                    f=cast(raw,'CutFeature')
                    f.SetEndOfPart(True)
                    r.update(profile(f,False))
                    r.pop('error',None)
                if r['type']==151001856:
                    raw.SetEndOfPart(False)
                    r.update(contour(cast(raw,'ContourFlangeFeature')))
                if r['type']==151002368:
                    f=cast(raw,'PunchToolFeature')
                    if r['kind']=='tool':
                        raw.SetEndOfPart(False)
                    matches=[x for x in library if x.get('identity')==r.get('identity') and x.get('identity')]
                    r['catalog']=[x['file'] for x in matches]
                    r['catalog_method']='identity' if matches else 'unresolved'
                    if not matches:
                        same=[x for x in library if Path(x['file']).name.casefold()==r['ide'].casefold()]
                        if len(same)==1:
                            r['catalog']=[same[0]['file']]
                            r['catalog_method']='filename_only'
                    if r['kind']=='punch':
                        r['diameter']=r['diameter'].replace(',','.')
                    if r['kind']=='tool':
                        r['curves']=tool_curves(f)
                        raw.SetEndOfPart(True)
                        r['support']=sketch_data(list(f.PunchCenterPoints)[0].Parent)[0]['support']
            except Exception as exc:
                r['extra_issue']=str(exc)
        if catalog and library:
            from ipt_catalog import inspect_definitions
            inspect_definitions(cast(cd.Features,'SheetMetalFeatures').PunchToolFeatures,
                                catalog,record['features'])
    require(record['sha256']==digest(path),'Modified source')
    (folder/'history.json').write_text(json.dumps(record,indent=2,ensure_ascii=False),encoding='utf8')


def native_operands(source,folder,indices):
    """Use Inventor solid operations for nearly coincident sheet interfaces."""
    from ipt_com import session, _typed, _translate, STEP_ID
    before_hash=digest(source)
    with session() as (app,owned):
        doc=_typed(app.Documents.Open(str(source),False))
        owned.append(doc)
        cd=cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
        chain=list(cast(cd.Features,'SheetMetalFeatures'))
        tr=app.TransientBRep
        for i in sorted(indices,reverse=True):
            feature=chain[i]
            feature.SetEndOfPart(False)
            after=tr.Copy(cd.SurfaceBodies.Item(1))
            feature.SetEndOfPart(True)
            before=tr.Copy(cd.SurfaceBodies.Item(1))
            for mode,x,y in [('cut',before,after),('join',after,before)]:
                delta=tr.Copy(x)
                tr.DoBoolean(delta,tr.Copy(y),74241)
                if delta.Faces.Count==0:
                    continue
                target=_typed(app.Documents.Add(12290,'',False))
                owned.append(target)
                target.ComponentDefinition.Features.NonParametricBaseFeatures.Add(delta)
                _translate(app,target,str(folder/(str(i)+'-'+mode+'.step')),STEP_ID)
                target.Close(True)
                owned.pop()
            (folder/(str(i)+'.operands')).write_text(before_hash,encoding='ascii')
    require(digest(source)==before_hash,'Source changed')


if __name__=='__main__':
    import sys
    import traceback
    sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
    from ipt_com import shutdown
    try:
        import argparse
        parser=argparse.ArgumentParser()
        parser.add_argument('bridge')
        parser.add_argument('out',type=Path)
        parser.add_argument('sources',nargs='+',type=Path)
        parser.add_argument('--catalog',type=Path)
        parser.add_argument('--supplement',action='store_true')
        args=parser.parse_args()
        library=catalog_index(args.catalog.resolve()) if args.catalog else []
        args.out.mkdir(parents=True,exist_ok=True)
        (args.out/'library.json').write_text(json.dumps(library,indent=2,ensure_ascii=False),encoding='utf8')
        failed=[]
        for path in args.sources:
            print(path.name,flush=True)
            try:
                folder=args.out.resolve()/path.stem
                if not args.supplement:
                    capture(path.resolve(),folder)
                supplement(path.resolve(),folder,library,args.catalog)
            except Exception:
                traceback.print_exc()
                failed.append(path.name)
        if failed:
            raise SystemExit(str(failed))
    finally:
        shutdown()
