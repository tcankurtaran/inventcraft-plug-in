"""Local, size-limited replay of pristine conversions. No links to user edits."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from ic_archive import digest, load


def identity(source, engine):
    import OCP
    code = hashlib.sha256()
    code.update(repr((sys.version, getattr(OCP,'__version__',None))).encode())
    for root in (engine.HERE, engine.BRIDGE, engine.IC_SOURCE/'inventcraft/core'):
        for p in sorted(root.rglob('*.py')):
            code.update(str(p.relative_to(root)).encode()+b'\0'+digest(p).encode())
    for proof in ('punch-coupons.json','bend-samples.json'):
        p=engine.HERE/proof
        if p.exists():code.update(digest(p).encode())
    return code.hexdigest(), digest(source)


def inventory(root):
    result = {}
    for p in root.rglob('*'):
        if p.is_symlink() or getattr(p,'is_junction',lambda:False)():
            raise ValueError('Önbellek bağlantı içeriyor')
        if p.is_file():
            result[p.relative_to(root).as_posix()] = digest(p)
    return result


def recover(slot, stage, key):
    # Hash the independent copy, never share editable files with the cache.
    with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:
        copy = Path(tmp)/'IC'
        meta = load(slot/'stamp.json')
        if meta['key']!=list(key):raise ValueError('Sürüm farklı')
        shutil.copytree(slot/'IC',copy,symlinks=True)
        if inventory(copy)!=meta['files']:raise ValueError('Yerel kopya değişmiş')
        rows = load(copy/'index.json')
        for r in rows:
            model = (copy/r['model']).resolve(strict=True)
            if not model.is_relative_to(copy.resolve()) or digest(model)!=r['modelSha']:
                raise ValueError('Model tutarsız')
        copy.rename(stage)
    print('Doğrulandı · değişmeyen paket yerel kopyadan açıldı',flush=True)
    return rows


def remember(slot, stage, key):
    slot.parent.mkdir(parents=True,exist_ok=True)
    if slot.exists():return
    size = sum(p.stat().st_size for folder in (slot.parent,stage)
               for p in folder.rglob('*') if p.is_file())
    if size>1024**3:return
    with tempfile.TemporaryDirectory(dir=slot.parent) as tmp:
        unit = Path(tmp)/'entry'
        files = inventory(stage)
        shutil.copytree(stage,unit/'IC')
        (unit/'stamp.json').write_text(json.dumps(dict(files=files,key=key)),'utf8')
        unit.rename(slot)


def replay(source,stage,engine,build):
    if source.suffix.lower()!='.icexport':raise ValueError('ICExport paketi seçin')
    if os.environ.get('ICEXPORT_NO_CACHE')=='1':return build(source,stage)
    try:
        key=identity(source,engine)
    except OSError:
        return build(source,stage)
    slot=engine.ROOT/'local/icexport-cache'/hashlib.sha256(''.join(key).encode()).hexdigest()[:32]
    if slot.is_dir():
        try:
            return recover(slot,stage,key)
        except (OSError,ValueError,KeyError,TypeError) as exc:
            print('> Önbellek atlandı',exc,flush=True)
    rows=build(source,stage)
    if not any(r.get('bindingError') for r in rows):
        try:
            if digest(source)==key[1]:remember(slot,stage,key)
        except (OSError,ValueError) as exc:
            print('> Önbelleğe yazılamadı',exc,flush=True)
    return rows
