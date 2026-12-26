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
os.environ.update(INVENTCRAFT_CONFIG_DIR=str(PROFILE),INVENTCRAFT_NO_WORKERS='1',
                  INVENTCRAFT_SETTINGS_ORG='InventorExport01')
IC_SOURCE=Path((ROOT/'source.txt').read_text('utf8').strip())
sys.path[:0]=[str(IC_SOURCE),str(BRIDGE)]
from ipt_com import session,shutdown,STEP_ID,_translate,_typed
from ipt_engine import read_ipt,sha
from iam_read import job as read_iam
from inventcraft.core import plugins,kernel
from inventcraft.core.document import Document
from inventcraft.core.assembly import AssemblyDocument
reg=plugins.registry()
if not reg.plugins['ipt_bridge'].loaded:raise RuntimeError(reg.plugins['ipt_bridge'].error)
from inventcraft_plugin_ipt_bridge import plugin,iam_build,ipt_history,ipt_engine
from fast07 import compare as checked_difference
import editable, linked, relations, bends, masters, span, corners

from inventor_data import write,snapshot,inspect_xml,shared,resources

def stored(path,folder,meta,library,offline=False):
    from inventcraft.core import fileio
    source=folder/'Plan'/path.stem
    step=source/'folded.step'
    if offline:
        solid=json.loads((source/'solid.json').read_text('utf8'))
        expected,count=solid['volume'],solid['count']
        file=source/'profiles.json'
        plan=json.loads(file.read_text('utf8')) if file.is_file() else None
    else:
        source.mkdir(parents=True,exist_ok=True)
        with session() as (app,owned):
            doc=_typed(app.Documents.Open(str(path),False))
            owned.append(doc)
            bodies=[b for b in doc.ComponentDefinition.SurfaceBodies if b.IsSolid]
            expected=sum(float(b.Volume(.00001)) for b in bodies)*1000
            _translate(app,doc,step,STEP_ID)
            try:
                plan=editable.capture(doc)
            except Exception as e:
                print('Profil okunamadı',e,flush=True)
                plan=None
        count=len(bodies)
    shape=fileio.read_step(str(step))
    value=sum(ipt_history.volume(b) for b in kernel.solids(shape))
    if (not count or len(kernel.solids(shape))!=count or not kernel.is_valid(shape)
        or abs(value-expected)>max(.01,expected*1e-4)):
        raise ValueError('Standart parçanın STEP geometrisi doğrulanamadı')
    model=folder/'Model'/path.stem/(path.stem+'.icpart')
    model.parent.mkdir(parents=True)
    if plan:
        write(source/'profiles.json',plan)
        try:
            native=editable.build(plan)
            native.properties['Inventor.Export']=json.dumps(dict(ilogic=meta,shared=library,
                                                               derived=plan['parent']),ensure_ascii=False)
            native.save(str(model))
            check=Document.load(str(model))
            delta=checked_difference(shape,check.shape)
            if (not check.last_report.ok or not kernel.is_valid(check.shape) or
                    len(kernel.solids(check.shape))!=count or sum(delta)>1e-4):
                raise ValueError('Profil ile kaynak farklı',delta)
            return model,dict(mode='native',volume=value,sourceVolume=expected,delta=delta,
                              nativeSteps=len(plan['rows']),fixedSteps=[],driving=check.params.names(),
                              derivedCopy=bool(plan['parent']),flat=False if meta.get('sheetStyle') else None)
        except Exception as e:
            print('Profil doğrulanamadı',e,flush=True)
    iam_build.stored_part(model,dict(name=path.name,features=meta['Features']),shape)
    native=Document.load(str(model))
    native.properties['Inventor.Export']=json.dumps(dict(ilogic=meta,shared=library),ensure_ascii=False)
    native.save(str(model))
    check=Document.load(str(model))
    if not check.last_report.ok or not kernel.is_valid(check.shape) or sum(checked_difference(shape,check.shape))>1e-4:
        raise ValueError('Sabit katı doğrulanamadı')
    return model,dict(mode='stored',volume=value,sourceVolume=expected,nativeSteps=0,
                      fixedSteps=[f['Name'] for f in meta['Features']])

def part(path,folder,meta,library,batch,offline=False):
    if not offline and (not meta.get('sheetStyle') or
        (meta.get('Features') and meta['Features'][0]['Type']=='83910656')):
        return stored(path,folder,meta,library)
    source=folder/'Plan'/path.stem
    probes=None
    if offline:
        data=ipt_engine.checked_plan(source)
        probes=json.loads((folder/'Probes.json').read_text('utf8'))
    else:
        try:
            data=read_ipt(path,source,Path(library['paths']['catalog']),batch=batch)
        except ValueError as exc:
            if str(exc)!='Transformed derived root':raise
            # An unsupported mirrored/scaled parent must not silently become a
            # different editable solid. Preserve Inventor's actual folded shape.
            model,report=stored(path,folder,meta,library)
            report.update(reason='Türetilmiş bağımsız kopya',flat=False)
            return model,report
    record=data['history']
    if [r['Name'] for r in meta['Features']]!=[f['name'] for f in record['features']]:
        raise ValueError('Unsur sırası iLogic kaydıyla uyuşmuyor')
    params={r['Name']:r for r in meta['Parameters']}
    for name,entry in record.get('parameters',{}).items():
        if name not in params or entry['units']!=params[name]['Units']:
            raise ValueError('Parametre veya birim farklı · '+name)
        if abs(float(params[name]['Value'])-entry['value'])>1e-8*max(1,abs(entry['value'])):
            raise ValueError('Parametre değeri farklı · '+name)
    used=json.loads((folder/'Resources.json').read_text('utf8')) if offline else resources(library,meta,record)
    if offline:
        from library07 import check
        check(folder,data,used)
    write(folder/'Resources.json',used)
    output=folder/'Model'/path.stem
    if offline and record.get('route')!='linked':
        # The whole job is already staged. Reuse the STEP-checked reload and
        # defer flat verification until the final parameterized document.
        if source.name != Path(record['source']).stem:raise ValueError('Plan adı farklı')
        opened=[]
        report=None
        if any(row['kind']=='unmapped' and row['type']==83910656 for row in record['features']):
            from formed import Returns
            from inventcraft_plugin_ipt_bridge import ipt_build
            from inventcraft.core import fileio
            try:
                builder=Returns(source,data,meta)
                candidate=ipt_build.build(record,builder)
                reference=fileio.read_step(str(source/'folded.step'))
                if abs(ipt_history.volume(reference)-ipt_history.volume(candidate.shape))>.002:
                    raise ValueError('Uç profil hacmi farklı')
                report=dict(steps=builder.steps,status='native',source=record['source'],
                            sha256=record['sha256'],unfold=record['unfold'],pairedWalls=list(map(builder.height,builder.walls)))
                opened.append(candidate)
            except (ValueError,KeyError,IndexError,RuntimeError) as error:
                print('Uç profili desteklenmiyor, standart aktarım',error,flush=True)
        if report is None:
            report=ipt_history.run(source,output,plan=data,opened=opened)
        else:
            output.mkdir(parents=True)
        if report['status']=='rejected':raise ValueError(report.get('reason','Katı hatası'))
        doc,=opened
        model=output/(source.name+'.icpart')
    else:
        model,report=plugin.convert(source,output)
        doc=Document.load(str(model))
    formed='pairedWalls' in report
    before=reference if formed else doc.shape
    v=ipt_history.volume(before)
    partial,converted=[],[]
    if not formed:
        try:
            partial,converted=editable.promote(doc,record,meta)
            upgraded=bends.upgrade(doc,record,meta)
            partial=[name for name in partial if name not in upgraded]
            converted.extend(upgraded)
            editable.attached_holes(path,doc,record,meta,probes)
            def case(j,name,changes):
                out=folder/'Bends'/str(j)
                if offline:
                    case_data=json.loads((out/'measure.json').read_text('utf8'))
                    if case_data['feature']!=name or case_data['changes']!=changes:
                        raise ValueError('Büküm seçeneği değişti')
                    return out
                truth=corners.capture(path,out,name,changes)
                write(out/'measure.json',dict(flat=truth,changes=changes))
                return out
            span.connect(path,doc,record,meta,(probes["span"] or {}) if offline else None)
            options=corners.install(doc,record,meta,source,case)
            if options:
                doc.properties['Inventor.Bends']=json.dumps(options)
                report['bendOptions']=options
            if not doc.rebuild().ok:raise ValueError(doc.last_report.errors)
            for feature in doc.features:
                if feature.type_name=='flange' and feature.height.startswith('IC_') and feature.name not in upgraded and not feature.name.endswith(' (ayna)'):
                    editable.verify_motion(path,doc,feature.height[3:],folder.resolve(),probes)
            # Only publish inferred symmetry bindings after an independent +2 mm Inventor check.
            for feat in meta['Features']:
                key=feat.get('widthParameter')
                if key and 'IC_'+key in doc.params.names():
                    editable.verify_motion(path,doc,key,folder.resolve(),probes)
            if len(record['features'])==1 and record['features'][0]['kind']=='sheet':
                for key in doc.params.names():
                    if key.startswith('IC_'):
                        editable.verify_motion(path,doc,key[3:],folder.resolve(),probes)
            if (not kernel.is_valid(doc.shape) or len(kernel.solids(before))!=len(kernel.solids(doc.shape))
                    or abs(ipt_history.volume(doc.shape)-v)>max(1e-5,v*2e-9)
                    or (not offline and sum(checked_difference(before,doc.shape))>1e-4)):
                raise ValueError('Ölçü bağlantısı geometriyi değiştirdi')
        except Exception as exc:
            if offline and isinstance(exc,(NameError,ImportError,AttributeError)):
                raise
            print('Ölçü bağlantısı uygulanamadı',exc,flush=True)
            report.pop("bendOptions",None)
            report['bindingError']=str(exc)
            partial,converted=[],[]
            doc=Document.load(str(model))
            if offline and probes['issues']:
                doc,accepted,issues=editable.recover_measures(model,folder,meta,record,probes)
                report.update(verifiedDrivers=accepted,blockedDrivers=issues)
                if accepted:
                    report['bindingError']=None
    # Measure serialization against the promoted solid, not the previous BREP decomposition.
    v=ipt_history.volume(doc.shape)
    report.update(features=len(doc.features),partialSteps=partial,converted=converted)
    write(model.parent/'report.json',report)
    # Retain the complete native record, including unsupported parameters.
    doc.properties['Inventor.Export']=json.dumps(dict(ilogic=meta,shared=library,resources=used),ensure_ascii=False)
    doc.save(str(model))
    reopened=Document.load(str(model))
    if not reopened.last_report.ok or not kernel.is_valid(reopened.shape):
        raise ValueError('Yeniden kurma hatası')
    diff=checked_difference(before,reopened.shape)
    if formed:
        report.update(delta=diff,volume_gap=abs(ipt_history.volume(before)-ipt_history.volume(reopened.shape)))
    if (sum(diff)>1e-4 or (formed and (reopened.last_report.warnings or report['volume_gap']>.002
                                     or len(kernel.solids(before))!=len(kernel.solids(reopened.shape))))
            or len(reopened.features)!=report['features']
            or abs(ipt_history.volume(reopened.shape)-v)>1e-5
            or 'Inventor.Export' not in reopened.properties):
        raise ValueError('Yerel parça yeniden açılamadı')
    ipt_engine.checked_plan(source)
    from developments import publish
    report.update(publish(reopened,source,record,model.parent))
    if formed and not report['flat_verified']:
        raise ValueError('Uç profili açınımı referansla eşleşmedi')
    if offline:
        bends_used=report.get('bends')
        if bends_used is None:
            from inventcraft.core import sheetmetal
            bends_used=sheetmetal.flat_pattern(reopened).bend_info
        report['outside_table']=sum(b.get('method')=='outside_table_linear' for b in bends_used)
    write(model.parent/'report.json',report)
    steps=report.get('steps',[])
    fixed=[x['name'] for x in steps if x['mode'] not in ('native','suppressed')
           and x['name'] not in partial+converted]
    return model,dict(mode=report['status'] if fixed or partial else 'native',volume=v,flat=report['flat_verified'],
                      nativeSteps=sum(x['mode']=='native' for x in steps)+len(converted),fixedSteps=fixed,
                      partialSteps=partial,converted=converted,pairedWalls=report.get('pairedWalls'),bendOptions=report.get('bendOptions'),bindingError=report.get('bindingError'),
                      driving=[k for k in doc.params.names() if k.startswith('IC_')],
                      blockedDrivers=report.get('blockedDrivers',{}),
                      catalogTested=sum(bool(x.get('coupon')) for x in used['punches']),
                      catalogDifferent=sum(x.get('sameIdentity') is False for x in used['punches']),
                      filenameOnly=sum(x['method']=='filename_only' for x in used['punches']),
                      delta=report['delta'],built=len(reopened.features),
                      faces=len(kernel.faces(reopened.shape)),outsideTable=report.get('outside_table'))

def assembly(path,folder,meta,library,verified,offline=False):
    source=folder/'Plan'/path.stem
    if not offline:read_iam(path,source,False)
    nodes=json.loads((source/'graph.json').read_text('utf8'))['nodes']
    def retry(src,out,expected):
        if sha(src)!=expected:raise ValueError('Bileşen değişti')
        read_iam(src,out,True)
    # Limit reuse to this job, including derived models excluded by the global cache.
    previous=iam_build.use_history
    copied={}
    def reuse(n,shape,target):
        entry=verified.get(n.get('sha'))
        if entry and not n.get('embedded'):
            file,signature=entry
            d=Document.load(str(file))
            if (signature==sha(file) and d.last_report.ok and kernel.is_valid(d.shape)
                    and len(kernel.solids(shape))==len(kernel.solids(d.shape))
                    and sum(checked_difference(shape,d.shape))<=1e-4):
                copied[file.resolve()]=target
                shutil.copyfile(file,target)
                return True
        if offline and entry:raise ValueError("Paket bileşeni kaynak geometrisiyle eşleşmedi")
        return False if offline else previous(n,shape,target)
    try:
        iam_build.use_history=reuse
        model,r=iam_build.build(source,folder/'Model',None if offline else retry)
    finally:
        iam_build.use_history=previous
    if not offline and any(n.get('path') and sha(Path(n['path']))!=n['sha'] for n in nodes.values()):
        raise ValueError('Montaj kaynağı değişti')
    from inventcraft.core import paramlink
    for old,new in copied.items():
        if not paramlink.links_in(str(old)):
            continue
        original=Document.load(str(old))
        mirrors=paramlink.mirrored(original)
        if mirrors:
            parent=Path(paramlink.resolved(original,mirrors[0].mirror_of)).resolve()
            if parent not in copied:
                raise ValueError('Montajda aynanın kaynağı bulunamadı')
            linked.follow(new,copied[parent],original)
    d=AssemblyDocument.load(str(model))
    if not d.rebuild().ok:raise ValueError('Montaj yeniden açılamadı')
    if len(d.occurrences)!=len(meta['Occurrences']):raise ValueError('Montaj satır sayısı farklı')
    rows=json.loads((folder/'Relations.json').read_text('utf8')) if offline else relations.capture(path)
    write(folder/'Relations.json',rows)
    start=relations.positions(d)
    relations.apply(d,rows,meta)
    relations.check(d,start,rows)
    d.properties['Inventor.Export']=json.dumps(dict(ilogic=meta,shared=library),ensure_ascii=False)
    r["masters"]=masters.connect(model,d,copied.values())
    check=AssemblyDocument.load(str(model))
    if not check.rebuild().ok:raise ValueError('Kaydedilen montaj hatalı')
    movement=relations.check(check,start,rows)
    r.update(constraint_mode='solver',solverCount=len(check.constraints),maxSolverShift=movement)
    write(model.parent/'report.json',r)
    return model,dict(mode='assembly',placements=r['leaves'],rows=r['rows'],
                     historyParts=r['history_parts'],review=r['review'],constraints='solver',
                     solverCount=len(rows),maxSolverShift=movement,masters=r["masters"])

def summary(dest,results):
    lines=[]
    for row in results:
        note='HATA  '+row.get('error','')
        if row['status']=='ready':
            note=row['model']
            if row.get('driving'):note+='   |   Ölçüler  '+', '.join(row['driving'])
            if row.get('mode')=='stored':note+='   |   Sadece sabit katı ve kaynak geçmişi'
            if row.get('reason'):note+='   |   '+row['reason']
            if row.get('flat') is False:note+='   |   Açınım doğrulanmadı'
            if row.get('outsideTable'):note+='   |   Tablo dışında büküm var'
            if row.get('bendOptions'):note+='   |   Çok kenarlı büküm seçenekleri için report.json dosyasına bakın.'
            elif row.get('partialSteps'):note+='   |   Yükseklik ayarlı, büküm kökü sabit  '+', '.join(row['partialSteps'])
            if row.get('bindingError'):note+='   |   Ölçü bağlantısı kurulamadı  '+row['bindingError']
            if row.get('blockedDrivers'):note+='   |   Sınırlı ölçü bağlantısı  '+', '.join(row['blockedDrivers'])
            if row.get('pairedWalls'):note+='   |   Ortak duvar yüksekliği  '+' = '.join(row['pairedWalls'])
            if row.get('fixedSteps'):note+='   |   Sabit unsurlar  '+', '.join(row['fixedSteps'])
            if row.get('catalogDifferent'):note+='   |   IDE kimliği farklı, belge geometrisi korundu  '+str(row['catalogDifferent'])
            if row.get('filenameOnly'):note+='   |   Adla eşleşen katalog kaydı  '+str(row['filenameOnly'])
            if row.get('mode')=='assembly':note+='   |   Çözülen kısıt  '+str(row['solverCount'])+'   |   Geçmişli parça  '+str(row['historyParts'])+'   |   İncelenecek bileşen  '+str(len(row['review']))
        lines.append(row['file']+'   →   '+note)
    (dest/'Sonuc.txt').write_text('\n'.join(lines)+'\n','utf-8-sig')

def run(dest):
    paths=list(dict.fromkeys(Path(x).resolve() for x in (dest/'sources.txt').read_text('utf-8-sig').splitlines() if x.strip()))
    if not paths:raise ValueError('Boş iş listesi')
    print('InventCraft Export ·',dest,flush=True)
    active=dest/'active.xml'
    if active.exists() and len(paths)!=1:raise ValueError('Tek belge bekleniyor')
    results=[]
    batch={}
    verified={}
    for i,path in linked.ordered(paths):
        start=time.monotonic()
        row=dict(file=path.name,status='error')
        job=dest/(f'{i:03d}-'+path.stem)
        stage=job.with_name(job.name+'.hazirlaniyor')
        print(i,len(paths),path.name,flush=True)
        (dest/'Durum.txt').write_text(f'{i}/{len(paths)}   {path.name}\nAyrıntılar için export.log dosyasına bakın. Uzun beklemede Inventor bildirimlerini kontrol edin.','utf-8-sig')
        try:
            if path.suffix.lower() not in ('.ipt','.iam') or not path.is_file():raise ValueError('Geçersiz kaynak')
            if job.exists():raise FileExistsError(job)
            stage.mkdir()
            sig=sha(path)
            xml=stage/'Inventor.xml'
            if active.exists():shutil.copyfile(active,xml)
            else:snapshot(path,xml)
            meta=inspect_xml(path,xml)
            library=shared(meta)
            write(stage/'Library.json',library)
            print('iLogic',len(meta['Parameters']),len(meta['Features']),len(meta['Sketches']),flush=True)
            if path.suffix.lower()=='.ipt':
                model,report=part(path,stage,meta,library,batch)
                if report.get('derivedCopy'):
                    plan=json.loads((stage/'Plan'/path.stem/'profiles.json').read_text('utf8'))
                    relative=linked.publish(model,plan,verified)
                    report.update(derivedCopy=False,parent=relative,reason='Bağlı XY aynası · '+relative,
                                  linkedParameters=report.pop('driving'))
            else:model,report=assembly(path,stage,meta,library,verified)
            if sha(path)!=sig or shared(meta)!=library:raise ValueError('Kaynak veya stil dosyası değişti')
            rel=model.relative_to(stage)
            row.update(report,sourceSha=sig,parameters=len(meta['Parameters']),features=len(meta['Features']),
                       sketches=len(meta['Sketches']),model=str((job/rel).relative_to(dest)),modelSha=sha(model))
            write(stage/'Export.json',row|{'status':'ready'})
            stage.rename(job)
            if path.suffix.lower()=='.ipt' and report['mode']!='stored':
                verified[sig]=(job/rel,row['modelSha'])
            row['status']='ready'
        except Exception as e:
            traceback.print_exc()
            row['error']=str(e)
            # The reader session closes its documents even on conversion failure.
        row['seconds']=round(time.monotonic()-start,2)
        results.append(row)
        write(dest/'index.json',results)
        print('RESULT',row,flush=True)
    results.sort(key=lambda r:paths.index(next(p for p in paths if p.name==r['file'])))
    write(dest/'index.json',results)
    summary(dest,results)
    (dest/'Durum.txt').write_text('Bitti. Sonuc.txt dosyasını kontrol edin.','utf-8-sig')
    return int(any(x['status']!='ready' for x in results))

if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve(strict=True)
    class Tee:
        encoding="utf-8"
        def __init__(self,stream,log):self.stream,self.log=stream,log
        def write(self,s):
            self.log.write(s)
            self.log.flush()
            if self.stream:self.stream.write(s)
        def flush(self):
            if self.stream:self.stream.flush()
    with (dest/'export.log').open('x',encoding='utf8') as log:
        out,err=sys.stdout,sys.stderr
        sys.stdout,sys.stderr=Tee(out,log),Tee(err,log)
        try:
            code=run(dest)
            if '--show-result' in sys.argv[2:]:
                try:
                    from results import publish
                    publish(dest)
                except Exception:
                    traceback.print_exc()
                    with (dest/'Durum.txt').open('a',encoding='utf8') as status:
                        status.write('\nKısayol veya klasör gösterilemedi. Rapor: '+str(dest/'Sonuc.txt'))
                    try:os.startfile(str(dest))
                    except OSError:traceback.print_exc()
        finally:
            shutdown()
            sys.stdout,sys.stderr=out,err
    raise SystemExit(code)
