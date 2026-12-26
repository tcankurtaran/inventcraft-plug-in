"""Generate a separate STEP/DXF pair for a saved standalone or linked sheet."""
from datetime import datetime
from pathlib import Path
import sys
import json
from export import Document, write, sha, kernel, ipt_engine
from inventcraft.core import sheetmetal as sm, paramlink
from developments import save, develop


def refresh(path):
    path=path.resolve(strict=True)
    if path.suffix.lower()!='.icpart':
        raise ValueError('Bir .icpart seçin')
    job=path.parents[3]
    matches=[job/row['model'] for row in json.loads((job/'index.json').read_text('utf8'))
             if row['status']=='ready' and Path(row['model']).stem==path.stem]
    model,=matches
    if model.resolve()!=path:
        if path.parent.name!='Components' or not model.resolve().is_relative_to(job):
            raise ValueError('İş klasörü bulunamadı')
    src=model.parents[2]/'Plan'/path.stem
    if not (src/'plan.json').exists():
        raise ValueError('Bu modelde sac açınımı bulunmuyor')
    h=ipt_engine.checked_plan(src)['history']
    before=sha(path)
    doc=Document.load(str(path))
    if (not doc.last_report.ok or doc.last_report.warnings or not kernel.is_valid(doc.shape)
            or any(p.link_error or p.error for p in doc.params)):
        raise ValueError(('Ölçü ve model bağlantılarını kontrol edin',doc.last_report.errors))
    if doc.properties.get('Inventor.Bends'):
        flat=develop(doc,src,h)
    else:
        flat=sm.flat_pattern(doc)
    if flat.left_out or sha(path)!=before or paramlink.stale(doc):
        raise ValueError(('Eksik veya değişmiş model',flat.left_out))
    target=path.parent/'Acinimlar'/path.stem/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    stage=target.with_suffix('.hazirlaniyor')
    stage.mkdir(parents=True)
    save(flat,stage/'Acinim')
    write(stage/'Olculer.json',dict(model=path.name,sha256=before,mm=flat.extents(),bends=len(flat.bends),
          values={p.name:p.value for p in doc.params},inventorRebuilt=bool(getattr(flat,"live_reference",False)),
          packageReference=bool(getattr(flat,"package_reference",False)),independentReferenceChecked=False))
    stage.rename(target)
    return target


if __name__=='__main__':
    if len(sys.argv)>1:
        paths=sys.argv[1:]
    else:
        from tkinter import Tk,filedialog
        root=Tk()
        root.withdraw()
        paths=filedialog.askopenfilenames(title='Kaydedilmiş sac modelini seçin',filetypes=[('InventCraft','*.icpart')])
        root.destroy()
    for path in paths:
        print(refresh(Path(path)),flush=True)
