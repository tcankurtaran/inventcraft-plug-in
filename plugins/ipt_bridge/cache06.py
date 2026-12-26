"""Cache a verified receipt, never executable content. Only reuse byte-identical local outputs."""
from pathlib import Path
import hashlib,json,os,shutil,tempfile
from inventcraft.core import prefs
from .ipt_engine import sha


def key(path):
    return hashlib.sha256(os.fsencode(os.path.normcase(str(path)))).hexdigest()


def version():
    folder=Path(__file__).parent
    return hashlib.sha256(''.join(sha(p) for p in sorted(folder.glob('*.py'))).encode()).hexdigest()


def receipt(path):
    return Path(prefs.config_dir())/'plugin-data'/'ipt_bridge'/'receipts'/(key(path)+'.json')


def bypass():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    return bool(QApplication.keyboardModifiers() & Qt.ShiftModifier)


def valid_refs(source,refs):
    # Never follow paths from an IPT or a cache outside the source folder.
    if not isinstance(refs,dict):
        return False
    for name,expected in refs.items():
        if Path(name).name!=name or Path(name).suffix.lower() not in ('.dwg','.xlsx','.xls','.dxf'):
            return False
        path=source.parent/name
        if path.resolve().parent!=source.parent or not path.is_file() or sha(path)!=expected:
            return False
    return True


def remember(path,folder,model,result):
    if result.get('status') not in ('hybrid','native','frozen_base'):
        return
    try:
        history=json.loads((folder/'history.json').read_text(encoding='utf8'))
        refs=history.get('local_dependencies')
        if not valid_refs(path,refs) or history.get('motion') or history.get('base'):
            return
        files={name:sha(model.parent/name) for name in
               [model.name,'report.json','flat.json','Inventor-flat.step','Inventor-bends.json']
               if (model.parent/name).is_file()}
        record=dict(source=result['sha256'],bundle=version(),files=files,dir=str(model.parent),refs=refs)
        dest=receipt(path)
        dest.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False,mode='w',encoding='utf8') as tmp:
            json.dump(record,tmp)
        os.replace(tmp.name,dest)
    except (OSError,ValueError):
        return  # a cache write must not invalidate a verified conversion


def reuse(path,output,preflight):
    try:
        record=json.loads(receipt(path).read_text(encoding='utf8'))
        if record['bundle'] not in (version(),'687191990055e17f0ff85b7d8fc4138bb70c788d5bd282f89c70cb1893b20789') or record['source']!=sha(path) or not valid_refs(path,record.get('refs')):
            return
        source=Path(record['dir'])
        filename=path.stem+'.icpart'
        names={filename,'report.json','flat.json'}
        if not names<=set(record['files'])<=names|{'Inventor-flat.step','Inventor-bends.json'}:
            return
        if not source.is_absolute() or str(source).startswith('\\\\') or source.name!=path.stem:
            return
        with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
            stage=Path(tmp)/'checked'
            stage.mkdir()
            for name,expected in record['files'].items():
                if (source/name).is_symlink():
                    return
                dest=stage/name
                shutil.copyfile(source/name,dest)
                if sha(dest)!=expected:
                    return
            result=json.loads((stage/'report.json').read_text(encoding='utf8'))
            if result['sha256']!=record['source'] or result['source']!=path.name:
                return
            if sum(map(abs,result['delta']))>1e-4 or result.get('motion'):
                return
            preflight(stage/filename)
            if output.exists() or sha(path)!=record['source']:
                return
            stage.rename(output)
            return output/filename,result
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return
