"""Replay an ICExport package using the local InventCraft conversion engine."""
import re, sys, time
from pathlib import Path
from ic_archive import digest, extract, folder, load
import export as engine


def audit(base,model,row):
    info=dict(file=row['file'],mode=row['mode'],model=row['model'],sourceSha=row['sourceSha'],
              modelSha=row['modelSha'],fixed=row.get('fixedSteps',[]),blocked=row.get('blockedDrivers',{}),
              bindingError=row.get('bindingError'),driving=row.get('driving',[]))
    if row['mode']=='assembly':
        info.update(placements=row['placements'],constraints=row['solverCount'],
                    historyParts=row['historyParts'],review=row['review'])
    else:
        info['foldedDelta']=row.get('delta')
        info['flat']=row.get('flat')
        if (model.parent/'flat.json').is_file():
            data=load(model.parent/'flat.json')
            info['flatCheck']={k:v for k,v in data.items() if k!='bends'}
        if (base/'Resources.json').is_file():
            used=load(base/'Resources.json')
            info['bendAudit']=used.get('bendAudit')
            info['punches']=[dict(feature=f['feature'],catalog=f['method'],sameIdentity=f.get('sameIdentity'),
                                  sha256=f['template'].get('sha256')) for f in used['punches']]
            plan=base/'Plan'/model.stem
            info['tableSha']=digest(plan/'table.txt') if (plan/'table.txt').exists() else None
            info['outsideTable']=row.get('outsideTable')
            info['unfold']=load(plan/'history.json')['unfold']
    return info


def validate(row, base):
    p = Path(row['file'])
    meta, library = load(base/'Record.json'), load(base/'Library.json')
    if Path(meta['source']).name!=p.name:
        raise ValueError('iLogic belge adı uyuşmuyor')
    src = base/'Plan'/p.stem
    if row['kind']=='sheet':
        plan = engine.ipt_engine.checked_plan(src)
        if plan['history']['sha256']!=row['sourceSha']:
            raise ValueError('Sac kaynak özeti farklı')
        used = load(base/'Resources.json')
        for punch in used['punches']:
            sig = punch['template'].get('sha256')
            if len(punch['files'])==1 and sig:
                if not re.fullmatch('[a-f0-9]{64}',sig) or digest(base/(sig+'.ide'))!=sig:
                    raise ValueError('Zımba dosyası farklı')
    elif row['kind']=='assembly':
        graph = load(src/'graph.json')
        if (not all(re.fullmatch('[0-9]+',k) for k in graph['nodes'])
                or graph['nodes'][graph['root']]['sha']!=row['sourceSha']):
            raise ValueError('Montaj planı hatalı')
    return meta,library


def offline_only():
    import win32com.client
    def blocked(*args,**kwargs):
        raise RuntimeError('ICExport içe aktarımında Inventor çalıştırılamaz')
    win32com.client.DispatchEx=blocked


def sheet(entry,base):
    tick=time.monotonic()
    meta,library=validate(entry,base)
    model,result=engine.part(Path(entry['file']),base,meta,library,{},offline=True)
    return model,result,time.monotonic()-tick


def build(source, dest):
    if source.suffix.lower()!='.icexport': raise ValueError('ICExport paketi seçin')
    start = time.monotonic()
    items = extract(source,dest)['documents']
    from concurrent.futures import ProcessPoolExecutor
    import os
    # Separate OCC processes. Keep sibling documents independent, and finish
    # children before resolving the original assembly graph in package order.
    large=[r for r in items if r['kind']=='sheet' and len(load(dest/folder(r)/'Record.json')['Features'])>=8]
    if len(large)<2 or (os.cpu_count() or 1)<4:
        return assemble(items,dest,start,{})
    with ProcessPoolExecutor(max_workers=2,initializer=offline_only) as pool:
        work={r['id']:pool.submit(sheet,r,dest/folder(r)) for r in large}
        return assemble(items,dest,start,work)


def assemble(items,dest,start,work):
    verified, rows, checks = {}, [], []
    for entry in items:
        tick = time.monotonic()
        path, base = Path(entry['file']),dest/folder(entry)
        print('İçe aktarılıyor',path,flush=True)
        meta,library = validate(entry,base)
        if entry['kind']=='assembly':
            model, result = engine.assembly(path,base,meta,library,verified,offline=True)
        else:
            if entry['kind']=='profile':
                model, result = engine.stored(path,base,meta,library,offline=True)
            elif entry['id'] in work:
                model,result,seconds=work[entry['id']].result()
                tick=time.monotonic()-seconds
            else:
                model, result = engine.part(path,base,meta,library,{},offline=True)
            if result.get('derivedCopy'):
                plan = load(base/'Plan'/path.stem/'profiles.json')
                relative = engine.linked.publish(model,plan,verified,offline=True)
                result.update(derivedCopy=False,parent=relative,reason='Bağlı XY aynası · '+relative,
                              linkedParameters=result.pop('driving'))
            if result['mode']!='stored':
                verified[entry['sourceSha']] = (model,digest(model))
        result.update(file=path.name,status='ready',model=str(model.relative_to(dest)),modelSha=digest(model),
                      sourceSha=entry['sourceSha'],parameters=len(meta['Parameters']),features=len(meta['Features']),
                      sketches=len(meta['Sketches']),seconds=round(time.monotonic()-tick,3))
        engine.write(base/'Export.json',result)
        checks.append(audit(base,model,result))
        rows.append(result)
        print('OK',path,result['mode'],result.get('flat'),result.get('bindingError'),flush=True)
    rows.sort(key=lambda r:r['model'])
    engine.write(dest/'index.json',rows)
    engine.write(dest/'Dogrulama.json',checks)
    engine.summary(dest,rows)
    print('Süre',round(time.monotonic()-start,2),flush=True)
    return rows


def run(source, dest):
    source = source.resolve(strict=True)
    if dest.exists():raise FileExistsError(dest)
    stage = dest.with_name(dest.name+'.hazirlaniyor')
    from replay06 import replay
    rows = replay(source,stage,engine,build)
    stage.rename(dest)
    primary = next((r for r in rows if r['mode']=='assembly'),rows[0])
    print('Sonuç',dest/primary['model'],flush=True)
    return dest/primary['model']


if __name__=='__main__':
    offline_only()
    run(Path(sys.argv[1]),Path(sys.argv[2]).resolve())
