"""Inventor COM extraction only. No InventCraft or geometry kernel imports."""
"""One Inventor reader per job. Publish checked native models, never touch source CAD."""
from pathlib import Path
import sys,os,json,time,traceback,shutil,xml.etree.ElementTree as ET
os.environ["OPENBLAS_NUM_THREADS"]="1"
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
PUBLIC=Path(r'C:\Users\Public\Documents\Autodesk\Inventor 2017')
RULE=HERE/'InventCraft Export.iLogicVb'
PROFILE=ROOT/'engine-profile'
BRIDGE=PROFILE/'plugins/ipt_bridge'
sys.path.insert(0,str(BRIDGE))
from ipt_com import session,shutdown,STEP_ID,_translate,_typed
from ipt_engine import read_ipt,sha
from iam_read import job as read_iam, optional, relation
from ipt_read import cast,xyz,bounds,edge_record,mixed_profile,mirror
import math

def write(p,data):
    p.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')

def snapshot(path,file):
    from win32com.client import dynamic
    with session() as (app,owned):
        # Activating iLogic in a new COM server before the ribbon is ready
        # triggers Inventor 2017's CustomizeZeroDocRibbon failure.
        print('Inventor hazır duruma geliyor ·',path.name,flush=True)
        limit=time.monotonic()+60
        while not app.Ready:
            if time.monotonic()>limit:
                raise RuntimeError('Inventor hazır değil. Açık Inventor bildirimlerini kontrol edin.')
            time.sleep(.25)
        doc=app.Documents.Open(str(path),False)
        owned.append(doc)
        print('iLogic kaydı hazırlanıyor ·',path.name,flush=True)
        addon=app.ApplicationAddIns.ItemById('{3BDD8D79-2179-4B11-8A5A-257B1C0263AC}')
        if not addon.Activated:addon.Activate()
        auto=dynamic.Dispatch(addon.Automation)
        auto.SilentOperation=True
        args=app.TransientObjects.CreateNameValueMap()
        args.Add('ICSnapshot',str(file))
        if auto.RunExternalRuleWithArguments(doc,str(RULE),args) or not file.is_file():
            raise ValueError('Inventor iLogic kaydı üretilemedi')

def inspect_xml(path,file):
    root=ET.parse(file).getroot()
    stat=path.stat()
    if (root.tag!='InventorExport' or root.get('schema')!='1'
        or Path(root.get('source')).resolve()!=path or int(root.get('sourceBytes'))!=stat.st_size
        or int(root.get('modifiedUtc'))!=stat.st_mtime_ns//100+621355968000000000):
        raise ValueError('iLogic kaydı ile diskteki kaynak farklı')
    result=dict(root.attrib)
    for group in root:result[group.tag]=[dict(x.attrib) for x in group]
    return result

def shared(meta):
    paths=dict(designData=Path(meta['designData'] or PUBLIC/'Design Data'),
               templates=Path(meta['templates'] or PUBLIC/'Templates'),catalog=PUBLIC/'Catalog')
    for p in paths.values():
        if not p.is_dir():raise FileNotFoundError(p)
    files=[paths['designData']/name for name in ('sheetmetalrules.xml','sheetmetalunfold.xml')]
    return dict(paths={k:str(v) for k,v in paths.items()},
                styles={p.name:sha(p) for p in files if p.is_file()},
                templates={p.name:sha(p) for p in paths['templates'].iterdir()
                           if p.is_file() and p.suffix.lower() in ('.iam','.ipt')})

def resources(library,meta,history):
    # Never substitute an identically named library style for a document override.
    used={}
    for name,style in [('sheetmetalrules.xml',meta.get('sheetStyle')),
                       ('sheetmetalunfold.xml',history['unfold'].get('name'))]:
        matches=[]
        if name in library['styles'] and style:
            for item in ET.parse(Path(library['paths']['designData'])/name).findall('Style'):
                if any((n.text or '').strip()==style for n in item.findall('Name')):
                    matches.append(item.get('InternalName','').strip())
        used[name]=dict(requested=style,matches=matches,source='document')
    used['punches']=[]
    for f in history['features']:
        if not f.get('ide'):continue
        files=f.get('catalog',[])
        tmpl=f.get('template',{})
        if len(files)==1 and tmpl.get('sha256'):
            path=(PUBLIC/'Catalog'/files[0]).resolve(strict=True)
            if not path.is_relative_to((PUBLIC/'Catalog').resolve()) or sha(path)!=tmpl['sha256']:
                raise ValueError('Katalog değişti · '+f['name'])
        used['punches'].append(dict(feature=f['name'],files=files,method=f.get('catalog_method'),template=tmpl))
    return used

def profile_capture(doc, parent=None):
    cd = doc.ComponentDefinition
    rows = []
    for f in cd.Features:
        if f.Suppressed:
            raise ValueError('Suppressed feature')
        if f.Type == 83921152 and not parent and cd.Features.Count == 1:
            dep = cd.ReferenceComponents.DerivedPartComponents.Item(1)
            df = cast(dep.Definition, 'DerivedPartUniformScaleDef')
            ref = dep.ReferencedDocumentDescriptor.ReferencedDocument
            path = Path(ref.FullFileName).resolve()
            if not df.Mirror or abs(df.ScaleFactor - 1) > 1e-8:
                raise ValueError('Unsupported derived transform')
            from ipt_com import _typed
            return profile_capture(_typed(ref), dict(path=str(path), sha=sha(path),
                                             plane=getattr(df, 'MirrorPlane', None)))
        if f.Type == 83913216:
            rows.append(dict(mirror(f), name=f.Name))
            continue
        if f.Type != 83910656:
            raise ValueError('Unsupported feature ' + f.Name)
        df = cast(f, 'ExtrudeFeature').Definition
        p = df.Profile
        s = cast(p.Parent, 'PlanarSketch')
        pl = s.PlanarEntityGeometry
        row = mixed_profile({}, p, lambda a: xyz(s.SketchToModelSpace(a.Geometry)), False, None)
        row.update(name=f.Name, sketch=s.Name, origin=xyz(pl.RootPoint),
                   normal=[x/10 for x in xyz(pl.Normal)],
                   operation={20485:'join', 20481:'join', 20482:'cut'}[df.Operation])
        if df.ExtentType == 20737:
            ext = cast(df.Extent, 'DistanceExtent')
            row.update(direction=ext.Direction, distance=ext.Distance.Name)
        elif df.ExtentType == 20743:
            row.update(direction=cast(df.Extent, 'ThroughAllExtent').Direction)
        else:
            raise ValueError('Unsupported extent')
        rows.append(row)
    params = {a.Name:[a.Expression, float(a.Value)*10] for a in cd.Parameters if a.Units == 'mm'}
    return dict(rows=rows, params=params, parent=parent)

def entity(e):
    occ = optional(e, 'ContainingOccurrence')
    name = occ.Name if occ else None
    obj = optional(e, 'NativeObject', e)
    if obj.Type == 67120176 and obj.GeometryType == 5123:
        return dict(owner=name, edge=[xyz(obj.StartVertex.Point),xyz(obj.StopVertex.Point)])
    if obj.Type == 83887616:
        p = obj.Plane
        return dict(owner=name, origin=xyz(p.RootPoint), normal=xyz(p.Normal), plane=obj.Name)
    if obj.Type == 67119408 and obj.SurfaceType == 5890:
        point = obj.PointOnFace
        return dict(owner=name, origin=xyz(point), normal=xyz(obj.Geometry.Normal),
                    box=bounds(obj), area=obj.Evaluator.Area*100)
    raise ValueError('Unsupported constraint entity '+str(obj.Type))


def relation_capture(path):
    rows = []
    with session() as (app,owned):
        raw = app.Documents.Open(str(path), False)
        owned.append(raw)
        cd = cast(raw,'AssemblyDocument').ComponentDefinition
        for item in cd.Constraints:
            row = relation(item)
            if row.get('kind') not in ('Mate','Flush') or row['suppressed']:
                raise ValueError('Unsupported constraint '+row['name'])
            c = cast(item, row['kind']+'Constraint')
            row.update(a=entity(c.EntityOne), b=entity(c.EntityTwo),
                       mm=c.Offset.Value*10, parameter=c.Offset.Name)
            rows.append(row)
    return rows
def corner_capture(path,folder,name,changes):
    folder.mkdir(parents=True)
    with session() as (app,owned):
        raw=app.Documents.Open(str(path),False)
        owned.append(raw)
        doc=_typed(raw)
        cd=cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
        for key,value in changes.items():
            p=cd.Parameters.Item(key)
            p.Value=math.radians(value) if p.Units=='deg' else value/10
        if not doc.Update2(False):
            raise ValueError('Büküm oluşturulamadı')
        _translate(app,doc,folder/'folded.step',STEP_ID)
        if not cd.HasFlatPattern:
            cd.Unfold()
            cd.FlatPattern.ExitEdit()
        flat=cd.FlatPattern
        body=app.TransientBRep.Copy(flat.Body)
        target=_typed(app.Documents.Add(12290,'',False))
        owned.append(target)
        target.ComponentDefinition.Features.NonParametricBaseFeatures.Add(body)
        _translate(app,target,folder/'flat.step',STEP_ID)
        truth=dict(size=[flat.Length*10,flat.Width*10],
            bends=[dict(angle=math.degrees(b.Angle),radius=b.InnerRadius*10,line=edge_record(b.Edge))
                   for b in flat.FlatBendResults if not b.IsOnBottomFace],
            edges=[edge_record(edge) for et in (64004,64005) for edge in flat.GetEdgesOfType(et,True)])
        if name is None:return truth
        f=next(f for f in cd.Features if f.Name==name)
        f.SetEndOfPart(False)
        _translate(app,doc,folder/'after.step',STEP_ID)
        return truth


def sample(path,key):
    from ipt_read import cast,xyz
    from ipt_com import session,_typed
    series={}
    for delta in (0,2,-2):
        with session() as (app,owned):
            doc=_typed(app.Documents.Open(str(path),False))
            owned.append(doc)
            cd=cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
            p=cd.Parameters.Item(key)
            start=p.Value
            if delta:
                p.Value=start+delta/10
                if not doc.Update2(False): raise ValueError('Boy testi başarısız')
            for f in cast(cd.Features,'SheetMetalFeatures').PunchToolFeatures:
                coords=[xyz(cast(c.Parent,'PlanarSketch').SketchToModelSpace(c.Geometry)) for c in f.PunchCenterPoints]
                series.setdefault(f.Name,[]).append(coords)
    return series


def ordered(paths):
    items = list(enumerate(sorted(paths,key=lambda p:p.suffix.lower()=='.iam'),1))
    if len(items)<2:
        return items
    derived = set()
    for i,p in items:
        if p.suffix.lower()!='.ipt' or not p.is_file():
            continue
        try:
            with session() as (app,owned):
                raw = app.Documents.Open(str(p),False)
                owned.append(raw)
                cd = _typed(raw).ComponentDefinition
                if cd.ReferenceComponents.DerivedPartComponents.Count:
                    derived.add(i)
        except Exception as exc:
            print('Bağımlılık ön okuması',p.name,exc,flush=True)
    return sorted(items,key=lambda pair:2 if pair[1].suffix.lower()=='.iam' else int(pair[0] in derived))
