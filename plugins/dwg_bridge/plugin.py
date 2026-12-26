"""Opt-in link and revision commands. The drawing is never opened for editing."""
from pathlib import Path
from datetime import datetime
import json,subprocess,math,tempfile
from inventcraft.plugin_api import Command,Field,TEXT
from inventcraft.core import fileformat
from .link import Document,create,revise,TAG,PLANES


def packet(path):
    root=Path(__file__).parent
    python=Path(json.loads((root/'reader.json').read_text(encoding='utf8'))['python'])
    if not python.is_absolute() or python.name.lower()!='python.exe' or not python.exists():
        raise ValueError('Okuyucu Python bulunamadı.')
    proc=subprocess.run([str(python),'-B','-E','-s','-X','utf8',str(root/'dwg_reader.py'),str(path)],
                        stdin=subprocess.DEVNULL,capture_output=True,timeout=120,creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode:
        raise ValueError(proc.stderr.decode('utf8','replace')[-500:])
    return json.loads(proc.stdout.decode('utf8'))


def run(ctx,update=False):
    if ctx.interactive:
        from PySide6.QtWidgets import QFileDialog,QInputDialog,QApplication
        from PySide6.QtCore import Qt
        win=ctx.window
        old=''
        if update:
            old=QFileDialog.getOpenFileName(win,'Update DWG','','Model (*.icpart)')[0]
            if not old:return
        src=QFileDialog.getOpenFileName(win,'Update DWG' if update else 'Link DWG','','AutoCAD (*.dwg *.dxf)')[0]
        if not src:return
        out=QFileDialog.getExistingDirectory(win,'Select Output Folder')
        if not out:return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:data=packet(Path(src).resolve(strict=True))
        finally:QApplication.restoreOverrideCursor()
        if not update:
            labels={k+' · '+v['layer']+' · '+v['kind']:[k] for k,v in data['items'].items()}
            for k,v in data['items'].items():
                labels.setdefault('Katman · '+v['layer'],[]).append(k)
            if not labels:raise ValueError('Desteklenen çizgi yok.')
            choice,ok=QInputDialog.getItem(win,'DWG Objects','Nesne veya katman',
                    ['Tüm desteklenen nesneler']+sorted(labels),0,False)
            if not ok:return
            keys=labels.get(choice,list(data['items']))
            plane,ok=QInputDialog.getItem(win,'Link DWG','Plane',list(PLANES),0,False)
            if not ok:return
            depth,ok=QInputDialog.getDouble(win,'Extrude','Yükseklik (mm) · Yalnızca eskiz için 0',0,0,100000,3)
            if not ok:return
    else:
        values=ctx.ask('DWG',[Field(k,k,TEXT,'') for k in ['source','output','previous','keys','plane','depth']])
        src,out=values['source'],values['output']
        old=values.get('previous','')
        data=packet(Path(src).resolve(strict=True))
        keys=values.get('keys','').split(',') if values.get('keys') else list(data['items'])
        plane=values.get('plane') or 'XY'
        depth=float(values.get('depth') or 0)
    if update:
        path=Path(old).resolve(strict=True)
        info=fileformat.read(str(path),expected_type=fileformat.PART).geometry
        if TAG not in info['properties'] or any(f['type'] not in ('sketch','extrude') for f in info['features']):
            raise ValueError('Bu sürüm yalnızca DWG Bridge eskiz ve ekstrüzyon modellerini günceller.')
        doc=revise(Document.load(str(path)),data)
    else:
        if not math.isfinite(depth) or depth<0:raise ValueError('Geçersiz yükseklik')
        doc=create(data,keys,plane,depth=depth)
    folder=Path(out).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    model=folder/(Path(src).stem+datetime.now().strftime('-DWG-%Y%m%d-%H%M%S-%f.icpart'))
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        temp=Path(tmp)/model.name
        doc.save(str(temp))
        reopened=Document.load(str(temp))
        if not reopened.last_report.ok or reopened.properties.get(TAG)!=doc.properties[TAG]:
            raise ValueError('DWG bağlantısı kaydedilemedi.')
        temp.rename(model)
    ctx.say(str(model)+'\nAyrı kopya oluşturuldu. Atlanan nesneler '+str(data['skipped']))
    if ctx.interactive:
        ctx.window.open_path(str(model))


def setup(api):
    from . import watch
    watch.install(packet)
    api.add_command(Command(id='watch',title='Auto Update', icon='watch.svg',run=lambda ctx: watch.configure(ctx,packet),
                            description='İzlemeyi duraklat, sürdür veya başka bir proje seç'))
    api.add_command(Command(id='link',title='Link DWG', icon='link.svg',run=run,description='Bağlı eskiz oluştur'))
    api.add_command(Command(id='update',title='Update DWG', icon='update.svg',run=lambda ctx:run(ctx,True),
                            description='Yeni bir kopya oluştur'))
