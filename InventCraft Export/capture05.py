"""Inventor-side capture. Persist measurements, never an InventCraft model."""
from pathlib import Path
import json, math, re, shutil, sys, traceback, os, subprocess
from ic_archive import package
from inventor_data import (ordered, shared, resources, inspect_xml, snapshot, sha, session,
                    shutdown, _typed, _translate, STEP_ID, write, read_iam, read_ipt,
                    profile_capture, sample as span_sample, relation_capture, corner_capture)
from ipt_motion import sample


def probes(folder, path, history, meta):
    attrs = {f['Name']: f for f in meta['Features']}
    owners = {s.get('owner') for s in meta['Sketches']}
    params = {p['Name']:p for p in meta['Parameters']}
    rows = history['features']
    data = dict(holes={}, span={}, refs={}, issues={})
    def measure(label, action):
        try:
            return action()
        except Exception as exc:
            print('Ölçüm atlandı', label, exc, flush=True)
            data['issues'][label] = str(exc)
    keys = set()
    if len(rows)==1 and rows[0]['kind']=='sheet':
        keys.update(k for k,v in params.items() if re.fullmatch('d[0-9]+',k)
                    and v['Units']=='mm' and float(v['Value'])>history['thickness']/10)
    for f in rows:
        name = f['name']
        a = attrs[name]
        if a.get('widthParameter'):
            key = a['widthParameter']
            keys.add(key)
            if f.get('direction')==20995:
                data['span'] = measure(key,lambda:span_sample(path,key))
        if f.get('kind')=='punch' and f.get('initial_radius') and name+':Cap' in params:
            keys.add(name+':Cap')
        if f['kind']!='flange' or not a.get('heightParameter'):
            continue
        if len(f['edges'])==1:
            keys.add(a['heightParameter'])
            if name in owners:
                h = float(params[a['heightParameter']]['Value'])*10
                data['holes'][name] = measure(name,lambda:[sample(path,name,x) for x in (h-1,h+1)])
        elif rows[0]['kind']=='contour' and 'angleParameter' in a and 'bendParameter' in a:
            angle, radius = a['angleParameter'], a['bendParameter']
            x = round(math.degrees(float(params[angle]['Value'])),8)
            y = round(float(params[radius]['Value'])*10,8)
            def bend(j, changes):
                dest = folder/'Bends'/str(j)
                truth = corner_capture(path,dest,name,changes)
                write(dest/'measure.json',dict(flat=truth,changes=changes,feature=name))
            for j,change in enumerate(({angle:x-5},{angle:x+5},{radius:y*1.5},{radius:y*2})):
                measure(name+str(j),lambda:bend(j,change))
            width = meta['Features'][0].get('widthParameter')
            if width and float(params[width]['Value'])>1:
                def shorter():
                    changes = {width:float(params[width]['Value'])*10-10}
                    dest = folder/'Bends'/'shorter'
                    truth = corner_capture(path,dest,None,changes)
                    write(dest/'measure.json',dict(flat=truth,changes=changes))
                measure('boy -10 mm',shorter)
    for j,key in enumerate(sorted(keys)):
        def reference():
            delta = .25 if ':' in key else 2.
            with session() as (app, owned):
                src = _typed(app.Documents.Open(str(path),False))
                owned.append(src)
                cd = src.ComponentDefinition
                p = cd.Parameters.Item(key)
                target = float(p.Value)*10+delta
                health = {f.Name:f.HealthStatus for f in cd.Features}
                p.Value = target/10
                if not src.Update2(False) or abs(p.Value*10-target)>1e-6:
                    raise ValueError('Inventor ölçüyü reddetti')
                bad = [f.Name for f in cd.Features if f.HealthStatus not in (11778,health[f.Name])]
                if bad:raise ValueError('Unsur hatası '+', '.join(bad))
                dest = folder/f'probe-{j}.step'
                _translate(app,src,dest,STEP_ID)
                data['refs'][key] = dict(target=target,file=dest.name)
        measure(key,reference)
    write(folder/'Probes.json',data)


def styles(folder, library, used):
    from xml.etree import ElementTree as ET
    for name, digest in library['styles'].items():
        path = Path(library['paths']['designData'])/name
        root = ET.parse(path).getroot()
        for el in list(root):
            if el.tag!='Style' or el.get('InternalName','').strip() not in used[name]['matches']:
                root.remove(el)
        ET.ElementTree(root).write(folder/name,encoding='utf8')
    for row in used['punches']:
        if len(row['files'])==1 and row['template'].get('sha256'):
            catalog = Path(library['paths']['catalog']).resolve()
            p = (catalog/row['files'][0]).resolve(strict=True)
            if not p.is_relative_to(catalog) or p.suffix.lower()!='.ide':
                raise ValueError('Katalog yolu')
            digest = row['template']['sha256']
            dest = folder/(digest+'.ide')
            shutil.copyfile(p,dest)
            if sha(dest)!=digest:raise ValueError('Katalog sürümü değişti')


def profile(path, source):
    source.mkdir(parents=True,exist_ok=True)
    with session() as (app,owned):
        doc = _typed(app.Documents.Open(str(path),False))
        owned.append(doc)
        bodies = [b for b in doc.ComponentDefinition.SurfaceBodies if b.IsSolid]
        values = dict(volume=sum(float(b.Volume(.00001)) for b in bodies)*1000,count=len(bodies))
        _translate(app,doc,source/'folded.step',STEP_ID)
        try:
            plan = profile_capture(doc)
        except Exception as e:
            values['issue'] = str(e)
        else:
            write(source/'profiles.json',plan)
        write(source/'solid.json',values)


def collect(root):
    paths = list(dict.fromkeys(Path(x).resolve(strict=True) for x in
                (root/'sources.txt').read_text('utf-8-sig').splitlines() if x.strip()))
    if not paths or any(p.suffix.lower() not in ('.ipt','.iam') for p in paths):
        raise ValueError('IPT/IAM seçin')
    active = len(paths)==1 and (root/'active.xml').is_file()
    for assembly in [p for p in paths if p.suffix.lower()=='.iam']:
        with session() as (app,owned):
            doc = app.Documents.Open(str(assembly),False)
            owned.append(doc)
            for component in doc.AllReferencedDocuments:
                child = Path(component.FullFileName)
                if child.suffix.lower()=='.ipt' and child.resolve() not in paths:
                    paths.append(child.resolve(strict=True))
    if len({p.stem.casefold() for p in paths})!=len(paths):
        raise ValueError('Aynı isimli bileşenleri ayrı paketleyin')
    signatures = {p:sha(p) for p in paths}
    stage = root/'Capture'
    stage.mkdir()
    batch, entries, coupons = {}, [], {}
    for i,path in ordered(paths):
        print('Paket', i, path.name, flush=True)
        (root/'Durum.txt').write_text(f'Inventor verisi alınıyor   {len(entries)+1}/{len(paths)}   {path.name}','utf-8-sig')
        folder = stage/f'{i:03d}-{path.stem}'
        folder.mkdir()
        xml = folder/'Inventor.xml'
        if active and path==paths[0]:
            shutil.copyfile(root/'active.xml',xml)
        else:
            snapshot(path,xml)
        meta = inspect_xml(path,xml)
        library = shared(meta)
        write(folder/'Library.json',library)
        write(folder/'Record.json',meta)
        source = folder/'Plan'/path.stem
        if path.suffix.lower()=='.iam':
            kind = 'assembly'
            read_iam(path,source,False)
            write(folder/'Relations.json',relation_capture(path))
        else:
            kind = 'profile'
            if meta.get('sheetStyle') and not (meta['Features'] and meta['Features'][0]['Type']=='83910656'):
                try:
                    history = read_ipt(path,source,Path(library['paths']['catalog']),batch=batch)['history']
                except ValueError as exc:
                    if str(exc)!='Transformed derived root':raise
                else:
                    kind = 'sheet'
                    used = resources(library,meta,history)
                    write(folder/'Resources.json',used)
                    styles(folder,library,used)
                    from punch07 import capture,tangents
                    capture(history,folder,coupons)
                    if history.get('flat') and history.get('unfold',{}).get('type')==28674:
                        try:tangents(path,folder)
                        except Exception as exc:print('Teğetler okunamadı',exc,flush=True)
                    probes(folder,path,history,meta)
            if kind=='profile':
                profile(path,source)
        if shared(meta)!=library:raise ValueError('Ortak kütüphane değişti')
        entries.append(dict(id=i,file=path.name,kind=kind,sourceSha=signatures[path]))
        write(root/'captured.json',entries)
    if any(sha(p)!=sig for p,sig in signatures.items()):raise ValueError('Kaynak değişti')
    return entries


def publish(root):
    try:
        entries=collect(root)
    finally:
        shutdown()
    selected=(root/'sources.txt').read_text('utf-8-sig').splitlines()
    name=Path(selected[0]).stem if len(selected)==1 else root.name
    out=package(root/'Capture',entries,root.parent/(name+'.icexport'))
    note=str(out)+'\nInventCraft → Plugins → ICExport içe aktar\n'+str(len(entries))+' belge'
    (root/'Sonuc.txt').write_text(note,'utf-8-sig')
    (root/'Durum.txt').write_text('Paket hazır. '+note,'utf-8-sig')
    print(note,flush=True)
    return out


if __name__=='__main__':
    root=Path(sys.argv[1]).resolve(strict=True)
    class Tee:
        def __init__(self,log):self.log=log
        def write(self,line):
            self.log.write(line)
            self.log.flush()
            if sys.__stdout__:sys.__stdout__.write(line)
        def flush(self):
            if sys.__stdout__:sys.__stdout__.flush()
    with (root/'export.log').open('x',encoding='utf8') as log:
        sys.stdout=sys.stderr=Tee(log)
        try:
            out=publish(root)
        except Exception as exc:
            traceback.print_exc()
            (root/'Durum.txt').write_text('Hata · '+str(exc)+'\nexport.log dosyasına bakın.','utf-8-sig')
            if '--show-result' in sys.argv:os.startfile(str(root))
            raise SystemExit(1)
        finally:
            sys.stdout,sys.stderr=sys.__stdout__,sys.__stderr__
    if '--show-result' in sys.argv:
        subprocess.Popen([str(Path(os.environ['SystemRoot'])/'explorer.exe'),'/select,',str(out)])
