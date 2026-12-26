"""InventCraft plugin API v1. The source reader runs in a separate process."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
from datetime import datetime

from inventcraft.plugin_api import Command, Field, TEXT
from inventcraft.core import fileformat, sheetmetal, kernel, fileio
from inventcraft.core.document import Document
from inventcraft.core.features import FEATURE_TYPES
from .progress067 import progress, report, reader_process
from .features import IptSolidTool, CenteredFlangeFeature, DirectionalCut
from . import ipt_engine, ipt_history, ipt_flat, ipt_build

TYPES = (IptSolidTool, CenteredFlangeFeature, DirectionalCut)


def preflight(path):
    geometry = fileformat.read(str(path), expected_type=fileformat.PART).geometry
    missing = {f['type'] for f in geometry['features']} - set(FEATURE_TYPES)
    if missing:
        raise ValueError('Eksik unsur türü ' + ', '.join(sorted(missing)))
    table = (geometry.get('sheet_metal') or {}).get('bend_table')
    if table and (not hasattr(sheetmetal.SheetMetalDefaults(), 'bend_table') or
                  FEATURE_TYPES.get('ipt_solid_tool') is not IptSolidTool):
        raise ValueError('Büküm tablosu desteği eksik')
    return table


def validate(path, source, plan):
    if (preflight(path) or {}) != plan['bend_table']:
        raise ValueError('Tablo bilgisi kayboldu')
    doc = Document.load(str(path))
    check = doc.rebuild()
    if not check.ok or check.warnings or not kernel.is_valid(doc.shape):
        raise ValueError((check.errors, check.warnings))
    if doc.sheet_metal.bend_table != plan['bend_table']:
        raise ValueError('Tablo yüklenemedi')
    ref = fileio.read_shape(str(source/'folded.step'))
    delta = ipt_history.compare(doc.shape, ref)
    gap = abs(ipt_history.volume(ref) - ipt_history.volume(doc.shape))
    if sum(delta) > 1e-4 or gap > max(.002, ipt_history.volume(ref)*1e-7):
        raise ValueError('Katı karşılaştırması başarısız')
    return doc, delta


def convert(source, output):
    report('İşlem planı ve referanslar denetleniyor')
    data = ipt_engine.checked_plan(source)
    record = data['history']
    if source.name != Path(record['source']).stem:
        raise ValueError('Plan klasörü ile belge adı farklı')
    if not hasattr(sheetmetal.SheetMetalDefaults(), 'bend_table'):
        raise RuntimeError('Sac desteği bulunamadı. IPT Bridge kurulumunu kontrol edin.')
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Never expose a half-built part in the destination.
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        model = Path(scratch)/'model'
        path = model/(source.name+'.icpart')
        if record.get('route') == 'linked':
            model.mkdir()
            report('Bağlı model oluşturuluyor')
            ipt_build.convert(record, path)
            result = dict(source=record['source'], status='linked', sha256=record['sha256'],
                          unfold=record['unfold'], flat_verified=False, outside_table=None)
        else:
            report('InventCraft unsur ağacı oluşturuluyor')
            opened=[]
            result = ipt_history.run(source, model, plan=data, opened=opened)
            if result['status'] == 'rejected':
                raise ValueError(result.get('reason', 'Katı oluşturulamadı'))
            report('Açınım ve büküm çizgileri karşılaştırılıyor')
            doc,=opened
            ipt_flat.check(source, model, doc)
            flat = json.loads((model/'flat.json').read_text(encoding='utf8'))
            result.update(flat_verified=flat['flat_verified'], contour=flat.get('contour', False),
                          bend_lines=flat.get('bend_lines', False),
                          outside_table=sum(b.get('method')=='outside_table_linear'
                                            for b in flat.get('bends', [])))
        report('Katı geometri ve büküm tablosu doğrulanıyor')
        if record.get('route') == 'linked':
            doc, delta = validate(path, source, data)
        else:
            if (preflight(path) or {}) != data['bend_table'] or doc.sheet_metal.bend_table != data['bend_table']:
                raise ValueError('Büküm tablosu yeniden açılışta değişti')
            delta=result['delta']
            result.update({k:flat.get(k) for k in ('size','bends','left_out')})
            if not result['flat_verified'] and (source/'flat.step').exists():
                import shutil
                shutil.copyfile(source/'flat.step',model/'Inventor-flat.step')
                (model/'Inventor-bends.json').write_text(json.dumps(record.get('flat',{})),encoding='utf8')
                result['reference_only']='Inventor-flat.step'
        result.update(delta=delta, features=len(doc.features), engine=data['engine'],
                      required_types=sorted({f.type_name for f in doc.features} &
                                            {c.type_name for c in TYPES}),
                      motion=record.get('motion'), table_required=bool(data['bend_table']))
        (model/'report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
        report('Model ve rapor kaydediliyor')
        model.rename(output)
    return output/path.name, result


def run(ctx, follow=False, assembly=False):
    if ctx.interactive:
        from .owners06 import install
        install()
    driver = ''
    if ctx.interactive:
        from PySide6.QtWidgets import QFileDialog
        selection, _ = QFileDialog.getOpenFileName(ctx.window, 'Import IAM' if assembly else 'Import by Flange' if follow else 'Import IPT, IAM or Plan', '',
                                                    'Inventor (*.iam)' if assembly else
                                                    ('Inventor (*.ipt)' if follow else 'Inventor (*.ipt *.iam plan.json)'))
        if not selection:
            return
        if follow:
            from PySide6.QtWidgets import QInputDialog
            driver, ok = QInputDialog.getText(ctx.window, 'Import by Flange', 'Inventor unsur adı')
            if not ok or not driver.strip():
                return
        dest = QFileDialog.getExistingDirectory(ctx.window, 'Select Output Folder')
        if not dest:
            return
    else:
        values = ctx.ask('IPT', [Field('source','IPT / IAM / plan.json',TEXT,''),
                                 Field('output','Çıktı dizini',TEXT,'')])
        if not values or not values['source'] or not values['output']:
            raise ValueError('Kaynak ve çıktı klasörü gerekli')
        if follow:
            driver = ctx.ask('Flanş', [Field('driver','Unsur adı',TEXT,'')])['driver']
            if not driver:
                raise ValueError('Unsur adı gerekli')
        selection, dest = values['source'], values['output']
    path = Path(selection).resolve(strict=True)
    if assembly or (not follow and path.suffix.lower()=='.iam'):
        from .iam_command import convert as assembly_convert
        return assembly_convert(ctx,path,Path(dest).resolve())
    with progress(ctx, path):
        parent = Path(dest).resolve()
        parent.mkdir(exist_ok=True, parents=True)
        stem = path.parent.name if path.name == "plan.json" else path.stem
        if (parent/stem).exists():
            parent = parent / datetime.now().strftime("IPT-%Y%m%d-%H%M%S-%f")
            parent.mkdir()
        from . import cache06
        if path.suffix.lower()=='.ipt' and not follow and not (ctx.interactive and cache06.bypass()):
            report('Kaynak ve önceki sonuç denetleniyor')
            hit=cache06.reuse(path,parent/path.stem,preflight)
            if hit:
                model,result=hit
                report('Doğrulanmış kayıt açılıyor')
                label='Açınım doğrulandı' if result['flat_verified'] else 'Açınım doğrulanmadı. Üretimde kullanmayın'
                if result['status']!='native':
                    label+=' · Sabit işlemler var'
                if result['outside_table']:
                    label+=' · Tablo dışında K kullanılan bükümler var'
                ctx.say(str(model)+'\nHızlı açılış · '+label)
                if ctx.interactive:
                    ctx.window.open_path(str(model))
                return
        if path.suffix.lower() == '.ipt':
            folder = Path(tempfile.mkdtemp(prefix='ipt-', dir=parent))/path.stem
            from .runtime067 import reader
            python = reader()
            from .session06 import read
            with (folder.parent/'reader.log').open('w',encoding='utf8') as log:
                code=read(python,path,folder,driver.strip() if follow else None,log)
            if code:
                trace = folder.parent/'reader.log'
                lines = trace.read_text(encoding='utf8', errors='replace').strip().splitlines()
                detail = lines[-1][:300] if lines else f'Okuyucu çıkış kodu {code}'
                if '0x80080005' in detail:
                    detail = 'Inventor ayrı bir oturum başlatamadı. Açık Inventor pencerelerinde bekleyen ileti varsa yanıtlayıp tekrar deneyin.'
                elif 'Expected one cylindrical wall per punch' in detail:
                    detail = 'Bağlı parçadaki zımba tek bir dairesel delik olarak okunamadı.'
                raise RuntimeError(f'{path.name} okunamadı. {detail}\nGünlük dosyası\n{trace}')
        elif path.name == 'plan.json' and not follow:
            folder = path.parent
        else:
            raise ValueError('IPT veya plan.json gerekli')
        model, result = convert(folder, parent/folder.name)
        if path.suffix.lower()=='.ipt' and not follow:
            cache06.remember(path,folder,model,result)
        status = 'Açınım doğrulandı' if result['flat_verified'] else 'Açınım doğrulanmadı. Üretimde kullanmayın'
        if result['outside_table']:
            status += ' · K katsayısı kullanılan büküm sayısı ' + str(result['outside_table'])
        if result['status'] in ('hybrid', 'frozen_base'):
            status += ' · Sabit işlemler var. Ölçü değişince yeniden kontrol edin'
        if result.get('motion'):
            status += ' · Deneysel yükseklik parametresi ' + result['motion']['parameter']
        if result.get('reference_only'):
            status+=' · Kaynak açınımı ayrıca Inventor-flat.step olarak saklandı'
        ctx.say(str(model) + '\n' + status)
        if ctx.interactive:
            report('Model InventCraft’ta açılıyor')
            ctx.window.open_path(str(model))


def setup(api):
    from .runtime067 import install
    install()
    if any(cls.type_name in FEATURE_TYPES for cls in TYPES):
        raise RuntimeError('Eski çekirdek ile özel unsur çakışması')
    from .iam_tree import install as install_tree
    install_tree()
    api.add_command(Command(id='import_iam', title='Import IAM', icon='import_iam.svg', run=lambda ctx:run(ctx,assembly=True),
                            description='Alt montajları ve parça yerleşimlerini doğrulayarak içe aktar'))
    api.add_command(Command(id='import_ipt', title='Import IPT', icon='import_ipt.svg', run=run,
                            description='Katı ve açınım kontrolüyle içe aktar'))
    api.add_command(Command(id='follow_flange', title='Import by Flange', icon='follow_flange.svg',
                            run=lambda ctx: run(ctx, True)))
    for cls in TYPES:
        api.register_feature(cls)
