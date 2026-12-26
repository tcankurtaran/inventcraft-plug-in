"""ICExport button and File > Open handler for InventCraft 0.6.7."""
import json
import os
from pathlib import Path
import subprocess
import time
from inventcraft.plugin_api import Command, FileFormat


def open_package(path, ctx):
    from inventcraft.core import plugins
    bridge = plugins.registry().plugins.get('ipt_bridge')
    if not bridge or not bridge.loaded:
        raise RuntimeError('Önce Plugins > Manage Plugins içinde IPT Bridge 0.7 etkin olmalı.')
    from inventcraft_plugin_ipt_bridge.runtime067 import reader
    script = Path(__file__).with_name('engine.txt').read_text('utf8').strip()
    if not Path(script).is_absolute() or not Path(script).is_file():
        raise ValueError('Export 05 motorunun kurulum yolunu kontrol edin.')
    package = Path(path).resolve(strict=True)
    if package.suffix.lower()!='.icexport':
        raise ValueError('Bir .icexport dosyası seçin.')
    dest = Path(ctx.folder).resolve()
    log = dest/'import.log'
    job = dest/'IC'
    cmd = [reader(),'-B','-E','-s','-u','-X','utf8',script,str(package),str(job)]
    start = time.monotonic()
    with log.open('xb') as out:
        proc = subprocess.Popen(cmd,cwd=Path(script).parent,stdin=subprocess.DEVNULL,
                                stdout=out,stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        with log.open('rb') as stream:
            stage = 'Paket doğrulanıyor'
            while proc.poll() is None:
                if time.monotonic()-start>90 and not stream.tell():
                    proc.kill()
                    proc.wait()
                    raise RuntimeError('ICExport motoru başlamadı. Günlük '+str(log))
                for line in stream.read().decode('utf-8','replace').splitlines():
                    if line.startswith(('İçe aktarılıyor','> ','  [','Doğrulandı','OK ','Sabit tutuldu')):
                        stage = line.strip()[:110]
                seconds = int(time.monotonic()-start)
                ctx.progress(f'{stage}   ·   {seconds//60:02d}:{seconds%60:02d}')
                time.sleep(.18)
    if proc.returncode or not (job/'index.json').is_file():
        lines = log.read_text('utf8',errors='replace').splitlines()
        reason = lines[-1][:250] if lines else 'Motor kapandı'
        raise ValueError(f'{reason}\nGünlük   {log}')
    rows = json.loads((job/'index.json').read_text('utf8'))
    for row in rows:
        notes = [row['file']]
        if row.get('flat') is True:notes.append('açınım doğrulandı')
        if row.get('flat') is False:notes.append('açınım doğrulanmadı')
        if row.get('outsideTable'):notes.append('tablo dışında büküm')
        if row.get('fixedSteps'):notes.append(str(len(row['fixedSteps']))+' sabit işlem')
        if row.get('blocking') or row.get('blockedDrivers') or row.get('bindingError'):
            notes.append('ölçü sınırlaması var')
        if row.get('solverCount'):notes.append(str(row['solverCount'])+' kısıt')
        ctx.note(' · '.join(notes))
    ctx.note('Rapor   '+str(job/'Sonuc.txt'))
    primary = next((r for r in rows if r['mode']=='assembly'),rows[0])
    return str(job/primary['model'])


def choose(ctx):
    if not ctx.interactive:raise ValueError('Paket için open_document kullanın.')
    from PySide6.QtWidgets import QFileDialog
    path,_ = QFileDialog.getOpenFileName(ctx.window,'Import ICExport','',
                                         'Inventor dışa aktarım paketi (*.icexport)')
    if path:ctx.window.open_path(path)


def setup(api):
    api.add_format(FileFormat(id='icexport_package',title='Inventor ICExport',
                               extensions=['.icexport'],open=open_package))
    api.add_command(Command(id='import_icexport',title='Import ICExport', icon='import_icexport.svg',run=choose,
                            description='Inventor paketini okuyup parça veya montaj oluşturur.'))
