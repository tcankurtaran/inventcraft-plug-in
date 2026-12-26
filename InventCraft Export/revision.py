"""Edit only a private Inventor copy and create an independent export."""
import math
import json
import sys
import shutil
import traceback
from pathlib import Path

from export import run, sha, session, shutdown, _typed, write
from ipt_read import cast


def generate(source, dest, values):
    source = source.resolve(strict=True)
    if source.suffix.lower()!='.ipt' or not values:
        raise ValueError('Kaydedilmiş sac parça ve ölçü gerekli')
    folder = dest/'Revizyon'
    folder.mkdir()
    before = sha(source)
    copied = folder/source.name
    shutil.copyfile(source,copied)
    with session() as (app,owned):
        raw = app.Documents.Open(str(source),False)
        owned.append(raw)
        for ref in raw.File.ReferencedFileDescriptors:
            path = Path(ref.FullFileName).resolve(strict=True)
            if path.suffix.lower() not in {'.dwg','.dxf','.xls','.xlsx'} or path.parent!=source.parent:
                raise ValueError('Desteklenmeyen dış bağımlılık '+path.name)
            shutil.copyfile(path,folder/path.name)
    changes = {}
    with session() as (app,owned):
        raw = app.Documents.Open(str(copied),False)
        owned.append(raw)
        doc = _typed(raw)
        if Path(doc.FullFileName).resolve()!=copied or not copied.is_relative_to(folder):
            raise ValueError('Revizyon kopyası ayrı açılamadı')
        cd = doc.ComponentDefinition
        available = {}
        for f in cd.Features:
            if f.Type!=151001344 or f.Suppressed:
                continue
            df = cast(f,'FlangeFeature').Definition
            for item in [df.BendRadius,df.FlangeAngle,cast(df.HeightExtent,'DistanceHeightExtent').Distance]:
                available[item.Name] = (f.Name,item)
        for key,number in values.items():
            value = float(number)
            name,p = available[key]
            if not math.isfinite(value) or value<=0 or p.Units not in ('deg','mm'):
                raise ValueError('Geçersiz ölçü '+key)
            changes[key] = dict(feature=name,was=p.Expression,target=value,unit=p.Units)
            p.Value = math.radians(value) if p.Units=='deg' else value/10
        if not doc.Update2(False):
            raise ValueError('Inventor bu ölçüyle parçayı oluşturamadı')
        for key,c in changes.items():
            v = available[key][1].Value
            actual = math.degrees(v) if c['unit']=='deg' else v*10
            if abs(actual-c['target'])>1e-6:
                raise ValueError('Ölçü uygulanamadı '+key)
        doc.Save2(False)
    if sha(source)!=before:
        raise ValueError('Kaynak dışarıdan değişti')
    write(dest/'Revision.json',dict(source=source.name,sourceSha=before,changes=changes,copySha=sha(copied)))
    (dest/'sources.txt').write_text(str(copied.resolve())+'\n','utf-8-sig')
    if run(dest):
        raise ValueError('Revizyon dışa aktarımı başarısız')
    result=json.loads((dest/'index.json').read_text('utf8'))[0]
    if result.get('bindingError'):
        raise ValueError(result['bindingError'])
    return result


if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve(strict=True)
    with (dest/'revision.log').open('x',encoding='utf8') as log:
        sys.stdout=sys.stderr=log
        try:
            path,key,value=(dest/'Bend.txt').read_text('utf-8-sig').splitlines()
            generate(Path(path),dest,{key:value})
        except Exception:
            traceback.print_exc()
            (dest/'Durum.txt').write_text('Başarısız. revision.log dosyasına bakın.','utf-8-sig')
            raise SystemExit(1)
        finally:
            shutdown()
