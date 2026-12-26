"""Stamp a series of unsaved coupons in a private Inventor session."""
from pathlib import Path
from inventor_data import PUBLIC,session,shutdown,cast,_typed,sha,write


def stamp(template,thickness,row):
    file=(PUBLIC/'Catalog'/row['catalog'][0]).resolve(strict=True)
    if not file.is_relative_to((PUBLIC/'Catalog').resolve()) or file.suffix.lower()!='.ide':
        raise ValueError('Katalog dizini')
    before=sha(file)
    if before!=row['template']['sha256']:raise ValueError('IDE değişmiş')
    with session() as (app,owned):
        doc=_typed(app.Documents.Add(12290,str(template),False))
        owned.append(doc)
        cd=cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
        cd.UseSheetMetalStyleThickness=False
        cd.Thickness.Value=thickness/10
        ft=cast(cd.Features,'SheetMetalFeatures')
        sk=cd.Sketches.Add(cd.WorkPlanes.Item(3))
        point=app.TransientGeometry.CreatePoint2d
        sk.SketchLines.AddAsTwoPointRectangle(point(-10,-10),point(10,10))
        fd=ft.FaceFeatures.CreateFaceFeatureDefinition(sk.Profiles.AddForSolid())
        fd.Direction=20993
        ft.FaceFeatures.Add(fd)
        face=max(cd.SurfaceBodies.Item(1).Faces,key=lambda f:f.Evaluator.RangeBox.MinPoint.Z)
        centers=cd.Sketches.Add(face)
        pts=app.TransientObjects.CreateObjectCollection()
        p=app.TransientGeometry.CreatePoint(0,0,thickness/10)
        pts.Add(centers.SketchPoints.Add(centers.ModelToSketchSpace(p),True))
        punch=ft.PunchToolFeatures
        idef=punch.CreateiFeatureDefinition(str(file))
        values={k.rsplit(':',1)[-1].casefold():v for k,v in row['inputs'].items()}
        for item in idef.iFeatureInputs:
            expr,value,unit=values[item.Name.rsplit(':',1)[-1].casefold()]
            if unit!='mm':raise ValueError('Beklenmeyen giriş birimi')
            cast(item,'iFeatureParameterInput').Expression=str(round(float(value)*10,9)).replace('.',',')+' mm'
        f=punch.Add(pts,idef)
        if not doc.Update2(False) or f.HealthStatus!=11778:raise ValueError('Zımba uygulanamadı')
        verified={}
        for item in f.iFeatureDefinition.iFeatureInputs:
            key=item.Name.rsplit(':',1)[-1].casefold()
            param=cast(item,'iFeatureParameterInput').Parameter
            if abs(param.Value-values[key][1])>1e-7 or param.Units!='mm':raise ValueError(key)
            verified[key]=round(param.Value*10,8)
        if verified.keys()!=values.keys() or sha(file)!=before:raise ValueError('Eksik tanım')
        return dict(file=row['ide'],sha256=before,identity=f.iFeatureTemplateDescriptor.InternalName,
                    sourceIdentity=row['identity'],inputs=verified,thickness=thickness,faces=f.Faces.Count)


def capture(history,folder,seen):
    template=PUBLIC/'Templates/Metric/Sheet Metal (mm).ipt'
    records=[]
    for row in history['features']:
        if not row.get('ide') or len(row.get('catalog',[]))!=1:continue
        try:
            key=(row['template']['sha256'],history['thickness'],row.get('identity'),
                 tuple(sorted((k.rsplit(':',1)[-1],v[1],v[2]) for k,v in row['inputs'].items())))
            if key not in seen:seen[key]=stamp(template,history['thickness'],row)
            records.append(seen[key])
        except Exception as exc:
            print('IDE denemesi atlandı',row['name'],exc,flush=True)
    if records:write(folder/'PunchTests.json',records)


def tangents(path,folder):
    from inventor_data import edge_record
    with session() as (app,owned):
        doc=_typed(app.Documents.Open(str(path),False))
        owned.append(doc)
        cd=cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
        if not cd.HasFlatPattern:
            cd.Unfold()
            cd.FlatPattern.ExitEdit()
        lines=[edge_record(e) for e in cd.FlatPattern.GetEdgesOfType(64001,True)]
        if lines:write(folder/'Tangents.json',lines)
