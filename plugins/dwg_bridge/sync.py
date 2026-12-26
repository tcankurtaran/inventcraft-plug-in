"""One explicit local project binding. Only its registered, unedited parts are writable."""
from pathlib import Path
import hashlib,json,os,tempfile,shutil,zipfile
from datetime import datetime
from inventcraft.core import prefs,fileformat
from inventcraft.core.document import Document
from .binding import match,inspect_model,rebuild


def store():
    return Path(prefs.config_dir())/'plugin-data'/'dwg_bridge'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text(encoding='utf8'))


def replace(p,data,old=None):
    p.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
        tmp=Path(f.name)
    try:
        if old and (p.is_symlink() or sha(p)!=old):
            raise ValueError('Yerel dosya değişti · '+str(p))
        os.replace(tmp,p)
    finally:
        tmp.unlink(missing_ok=True)


def save(p,obj):
    replace(p,json.dumps(obj,ensure_ascii=False,indent=2).encode('utf8'))


def project(state):
    root=Path(state['root']).resolve(strict=True)
    paths=[root/p for p in state['targets']]
    if not paths or len(set(paths))!=len(paths):
        raise ValueError('Geçersiz hedef listesi')
    for p in paths:
        if (not p.resolve().is_relative_to(root) or p.resolve()!=p or p.is_symlink()
                or p.suffix.lower()!='.icpart' or p.name!=state['name']):
            raise ValueError('Güvensiz hedef yolu')
    return root,paths


def parents(root,parts):
    """Native assembly links are relative. Read the actual placements, including repeats."""
    reverse={}
    for p in root.rglob('*.icasm'):
        if p.is_symlink() or not p.resolve().is_relative_to(root):continue
        with zipfile.ZipFile(p) as z:
            data=json.loads(z.read('geometry.json'))
        for row in data.get('occurrences',[]):
            name=row['ref']['path']
            ref=Path(name)
            if str(ref).startswith('\\\\'):continue
            target=(p.parent/ref).resolve()
            reverse.setdefault(target,[]).append((p,row['name']))
    affected=[]
    def visit(p,trail):
        for holder,name in reverse.get(p,[]):
            if holder in trail:raise ValueError('Döngülü montaj')
            if holder not in affected:affected.append(holder)
            visit(holder,trail+[holder])
    for part in parts:visit(part,[])
    return affected


def register(home,root,part,source,packet):
    root,part,source=[Path(p).resolve(strict=True) for p in (root,part,source)]
    if not part.is_relative_to(root) or part.suffix.lower()!='.icpart' or root==Path(root.anchor):
        raise ValueError('Parçayı içeren proje klasörünü seçin')
    if source.suffix.lower() not in ('.dwg','.dxf') or sha(source)!=packet['sha256']:
        raise ValueError('Çizim kaynağı değişti')
    sig=sha(part)
    paths=[p for p in sorted(root.rglob('*.icpart')) if p.name==part.name and
           p.resolve().is_relative_to(root) and not p.is_symlink() and sha(p)==sig]
    info=fileformat.read(str(part),expected_type=fileformat.PART).geometry
    if any(f['type'] in ('code','script') for f in info['features']) or info.get('rules'):
        raise ValueError('Kod veya kural içeren parçalar otomatik güncellenemez')
    doc=Document.load(str(part))
    binding=match(doc,packet)
    binding['initial']=inspect_model(doc,binding['mode']=='contour')
    state=dict(root=str(root),targets=[str(p.relative_to(root)) for p in paths],name=part.name,
               master=sig,expected=sig,drawing=str(source),baseline=packet['sha256'],
               current=packet['sha256'],binding=binding,paused=False)
    project(state)
    state['assemblies']=[str(p.relative_to(root)) for p in parents(root,paths)]
    home.mkdir(parents=True,exist_ok=True)
    path=home/(sig+'.master')
    if not path.exists():replace(path,part.read_bytes())
    if sha(path)!=sig:raise ValueError('Ana kopya uyuşmuyor')
    save(home/'watch.json',state)
    return state


def log(home,text):
    with (home/'updates.log').open('a',encoding='utf8') as f:
        f.write(datetime.now().isoformat(timespec='seconds')+' · '+text+'\n')


def rollback(home):
    pending=home/'transaction.json'
    if not pending.exists():return
    tx=read(pending)
    state=read(home/'watch.json')
    root,paths=project(state)
    if state['expected']!=tx['new']:
        backup=home/(tx['old']+'.backup')
        if sha(backup)!=tx['old']:raise ValueError('Kurtarma kopyası uyuşmuyor')
        for p in paths:
            if sha(p)==tx['new']:replace(p,backup.read_bytes(),tx['new'])
    pending.unlink()


def update(home,packet,guard):
    rollback(home)
    config=home/'watch.json'
    state=read(config)
    if state['paused'] or state['current']==packet['sha256']:return
    root,paths=project(state)
    source=Path(state['drawing'])
    if source.name!=packet['file'] or sha(source)!=packet['sha256']:
        raise ValueError('Okuma sırasında DWG değişti')
    expected=state['expected']
    for p in paths:
        if sha(p)!=expected:raise ValueError('Yerel değişiklik korunuyor · '+str(p))
    assemblies=parents(root,paths)
    if not set(state['assemblies']).issubset({str(p.relative_to(root)) for p in assemblies}):
        raise ValueError('Mevcut montaj bağlantısı eksik')
    guard(paths,assemblies)
    master=home/(state['master']+'.master')
    if sha(master)!=state['master']:raise ValueError('Ana kopya değişmiş')
    with tempfile.TemporaryDirectory(dir=home) as temp:
        seed=Path(temp)/state['name']
        shutil.copyfile(master,seed)
        if packet['sha256']==state['baseline']:
            data=seed.read_bytes()
            metrics=state['binding']['initial']
        else:
            dst=Path(temp)/'rebuilt.icpart'
            metrics=rebuild(seed,packet,state['binding'],dst)
            data=dst.read_bytes()
    new=hashlib.sha256(data).hexdigest()
    if sha(source)!=packet['sha256'] or read(config)!=state:
        raise ValueError('Yayın öncesinde kaynak değişti')
    guard(paths,assemblies)
    if new!=expected:
        backup=home/(expected+'.backup')
        replace(backup,paths[0].read_bytes())
        if sha(backup)!=expected:raise ValueError('Yedek farklı')
        save(home/'transaction.json',dict(old=expected,new=new))
        try:
            for p in paths:replace(p,data,expected)
            if not all(sha(p)==new for p in paths) or sha(source)!=packet['sha256']:
                raise ValueError('Yayın doğrulanamadı')
            state.update(current=packet['sha256'],expected=new,last=metrics)
            save(config,state)
        finally:
            rollback(home)
    else:
        state['current']=packet['sha256']
        save(config,state)
    log(home,f"{source.name} · {len(paths)} parça dosyası · {len(assemblies)} montaj · {new}")
    return paths,assemblies
