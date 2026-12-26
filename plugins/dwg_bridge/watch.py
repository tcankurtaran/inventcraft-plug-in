"""Qt-owned watcher. Debounce saves, never close a tab or save a user's open work."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
from . import sync


class Busy(Exception):
    pass


def windows():
    from PySide6.QtWidgets import QApplication
    return [w for w in QApplication.topLevelWidgets() if hasattr(w,'session') and hasattr(w,'reload_components')]


def guard(parts,assemblies):
    from PySide6.QtWidgets import QApplication
    if QApplication.activeModalWidget():raise Busy('Açık ileti kutusu')
    for win in windows():
        if win.editor.active or win.in_place or getattr(win,'dialog',None):
            raise Busy('Düzenleme sürüyor')
        for p in parts+assemblies:
            entry=win.session.by_path(str(p))
            if entry is not None and entry.modified:raise Busy('Kaydedilmemiş değişiklik · '+p.name)


def refresh(parts,assemblies):
    from inventcraft.core.document import Document
    for win in windows():
        entries=[]
        for path in parts:
            e=win.session.by_path(str(path))
            if not e:continue
            if e.modified:raise Busy('Kaydedilmemiş belge · '+path.name)
            fresh=Document.load(str(path))
            e.document.load_dict(fresh.to_dict())
            e.document.forget_results()
            report=e.document.rebuild()
            if not report.ok:raise ValueError(str(report.errors))
            e.document.modified=False
            e.touch()
            e.publish()
            entries.append(e)
        for path in assemblies:
            e=win.session.by_path(str(path))
            if not e:continue
            doc=e.document
            for changed in parts+assemblies:
                doc.library.forget(str(changed))
            if e is win.session.active:
                report=win.assembly_ui.rebuild()
            else:
                report=doc.rebuild()
            if not report.ok:raise ValueError(report.message)
            e.touch()
            e.publish()
            win.session.record_sources(e)
        if any(e is win.session.active for e in entries):
            win.rebuild(keep_camera=True)
        if entries or any(win.session.by_path(str(x)) for x in assemblies):
            win.refresh_tabs()


def tell(message):
    for win in windows():
        win.status_message.setText('DWG · '+message)


def install(reader):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer,QLockFile
    app=QApplication.instance()
    if not isinstance(app,QApplication):return
    old=getattr(app,'_dwg_bridge',None)
    if old:
        old[0].stop()
        old[1].shutdown(wait=False,cancel_futures=True)
    home=sync.store()
    timer=QTimer(app)
    pool=ThreadPoolExecutor(max_workers=1)
    app._dwg_bridge=(timer,pool)
    state={'last':None,'since':0,'future':None,'bad':None,'msg':'','running':False,'next':0}

    def warning(text):
        if text!=state['msg']:
            state['msg']=text
            sync.log(home,text)
            tell(text)

    def tick():
        if state['running']:return
        state['running']=True
        lock=None
        try:
            config=home/'watch.json'
            if not config.is_file() or not windows():return
            from inventcraft.core import plugins
            plugin=plugins.registry().plugins.get('dwg_bridge')
            if not plugin or not plugin.on or not plugin.loaded:return
            cfg=sync.read(config)
            if cfg['paused']:return
            source=Path(cfg['drawing'])
            if (home/'transaction.json').exists():
                lock=QLockFile(str(home/'sync.lock'))
                if not lock.tryLock(0):return
                sync.rollback(home)
                lock.unlock()
                lock=None
            stat=source.stat()
            key=(str(source),stat.st_size,stat.st_mtime_ns,cfg['expected'],cfg['current'])
            now=time.monotonic()
            if key!=state['last']:
                state.update(last=key,since=now,bad=None,next=0)
                return
            if now-state['since']<1.25:return
            future=state['future']
            if future is None:
                if now<state['next']:return
                state['next']=now+5
                sig=sync.sha(source)
                if sig in (cfg['current'],state['bad']):return
                if not stat.st_size:return
                state.update(future=pool.submit(reader,source),pending=sig)
                tell('Çizim değişti · '+source.name)
                return
            if not future.done():return
            lock=QLockFile(str(home/'sync.lock'))
            if not lock.tryLock(0):return
            data=future.result()
            if data['sha256']!=state['pending'] or data['sha256']!=sync.sha(source):
                state.update(future=None,next=0)
                return
            changed=sync.update(home,data,guard)
            state.update(future=None,bad=None,msg='')
            if changed:
                refresh(*changed)
                tell(f'{len(changed[0])} dosya ve {len(changed[1])} montaj güncel')
        except Busy as exc:
            warning('Bekliyor · '+str(exc))
        except Exception as exc:
            if state['future'] is not None:
                state.update(future=None,bad=state['pending'])
            warning('Denetim gerekli · '+str(exc))
        finally:
            if lock is not None and lock.isLocked():lock.unlock()
            state['running']=False

    timer.timeout.connect(tick)
    timer.start(650)


def configure(ctx,reader):
    from PySide6.QtWidgets import QFileDialog,QMessageBox
    if not ctx.interactive:raise ValueError('Etkileşimli seçim gerekli')
    win=ctx.window
    home=sync.store()
    config=home/'watch.json'
    if config.exists():
        cfg=sync.read(config)
        action=QMessageBox.question(win,'Auto Update',
            cfg['drawing']+'\n'+cfg['root']+'\n'+str(len(cfg['targets']))+' parça dosyası\n'+
            ('İzlemeye devam edilsin mi?' if cfg['paused'] else 'İzleme duraklatılsın mı?')+
            '\nHayır ile farklı bir proje seçebilirsiniz.',
            QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel,QMessageBox.Cancel)
        if action==QMessageBox.Cancel:return
        if action==QMessageBox.Yes:
            cfg['paused']=not cfg['paused']
            sync.save(config,cfg)
            install(reader)
            tell('Duraklatıldı' if cfg['paused'] else 'İzleme etkin')
            return
    src=QFileDialog.getOpenFileName(win,'Auto Update • Source Drawing','','Çizim (*.dwg *.dxf)')[0]
    if not src:return
    part=QFileDialog.getOpenFileName(win,'Auto Update • Linked Part','','InventCraft (*.icpart)')[0]
    if not part:return
    folder=QFileDialog.getExistingDirectory(win,'Auto Update • Project Folder',str(Path(part).parent))
    if not folder:return
    if QMessageBox.question(win,'Auto Update',
            'Bu projedeki aynı ad ve içeriğe sahip parça kopyaları DWG değiştiğinde güncellenecek. '
            'Önceki sürümler yerelde tutulacak. Önceki izleme ayarı değiştirilsin mi?',
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
    cfg=sync.register(home,folder,part,src,reader(Path(src)))
    install(reader)
    ctx.say('İzleme etkin · '+str(len(cfg['targets']))+' dosya · '+str(len(cfg['assemblies']))+' montaj')
