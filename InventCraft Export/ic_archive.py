"""ICExport v1 data-only archive. Never unpack into an existing project."""
from pathlib import Path, PureWindowsPath
import hashlib, json, os, re, tempfile, zipfile

FORMAT = 'inventcraft-inventor/1'
LIMIT = 2 * 1024**3


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def load(path):
    return json.loads(path.read_text('utf8'))


def check_name(name):
    if not isinstance(name,str) or len(name)>460 or any(
            not s or s in ('.','..') or s[-1] in ' .' or PureWindowsPath(s).is_reserved()
            or re.search(r'[<>:"\\|?*\x00-\x1f]',s) for s in name.split('/')):
        raise ValueError('Geçersiz paket yolu')
    if Path(name).suffix.lower() not in {'.xml','.json','.step','.ide','.txt','.operands'}:
        raise ValueError('Paket öğesi desteklenmiyor '+name)


def folder(row):
    ident = row['id']
    source = row['file']
    if type(ident)!=int or not 1<=ident<=9999 or '/' in source:
        raise ValueError('Geçersiz belge')
    check_name(source+'.json')
    part = Path(source)
    if (row['kind'] not in ('profile','sheet','assembly')
        or part.suffix.lower()!=('.iam' if row['kind']=='assembly' else '.ipt')
        or not re.fullmatch('[0-9a-f]{64}',row['sourceSha'])):
        raise ValueError('Belge türü veya özeti hatalı')
    return f'{ident:03d}-'+part.stem


def inspect(z):
    infos = z.infolist()
    if (not infos or len(infos)>40000 or sum(i.file_size for i in infos)>LIMIT
            or len({i.filename.casefold() for i in infos})!=len(infos)
            or z.getinfo('manifest.json').file_size>16*1024**2):
        raise ValueError('Paket sınırı veya yinelenen ad')
    m = json.loads(z.read('manifest.json'))
    rows = m['documents']
    if m['format']!=FORMAT or not rows or len({r['id'] for r in rows})!=len(rows):
        raise ValueError('Paket sürümü veya belge dizini')
    roots = {folder(r) for r in rows}
    if len({Path(r['file']).stem.casefold() for r in rows})!=len(roots):
        raise ValueError('Belge adları tekrarlanıyor')
    files = m['sha256']
    if 'manifest.json' in files or set(files)|{'manifest.json'}!=set(z.namelist()):
        raise ValueError('Eksik veya fazladan paket öğesi')
    for name in files:
        check_name(name)
        if name.split('/')[0] not in roots:
            raise ValueError('Belge dışı dosya')
    for r in rows:
        base = folder(r)
        for item in ('Inventor.xml','Library.json','Record.json'):
            if base+'/'+item not in files:raise ValueError('Eksik '+item)
    return m


def extract(src,dest):
    dest.mkdir()
    with zipfile.ZipFile(src) as z:
        m = inspect(z)
        for name,expected in m['sha256'].items():
            path = dest/name
            path.parent.mkdir(parents=True,exist_ok=True)
            with z.open(name) as data,path.open('xb') as out:
                while chunk:=data.read(1024**2):
                    out.write(chunk)
            if digest(path)!=expected:
                raise ValueError('Paket öğesi değişmiş '+name)
    return m


def package(stage,rows,target):
    files = {}
    for row in rows:
        for p in sorted((stage/folder(row)).rglob('*')):
            if p.is_file():
                name = p.relative_to(stage).as_posix()
                check_name(name)
                files[name] = digest(p)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        path = Path(temp)/'new.icexport'
        meta = dict(format=FORMAT,documents=rows,sha256=files)
        with zipfile.ZipFile(path,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
            z.writestr('manifest.json',json.dumps(meta,ensure_ascii=False,indent=2))
            for name in files:z.write(stage/name,name)
        extract(path,Path(temp)/'verify')
        for n in range(1,10001):
            p = target if n==1 else target.with_name(f'{target.stem} ({n}).icexport')
            try:
                os.link(path,p)
            except FileExistsError:
                continue
            except OSError:
                if os.name!='nt':raise
                try:path.rename(p)
                except FileExistsError:continue
            return p
    raise FileExistsError(target)
