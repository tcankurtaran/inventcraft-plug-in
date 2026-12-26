"""Optional native copies. Never edit the source or remove a reader on an upgrade."""
import json,math,os,uuid
from pathlib import Path
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from inventcraft.core import features as F,kernel as k
from inventcraft.core.document import Document
from .geometry import precise_volume,validate
from .engine import PlusFeature


def equivalent(a,b,tolerance=.0001):
    validate(a,None)
    validate(b,None)
    if len(k.solids(a))!=len(k.solids(b)) or abs(precise_volume(a)-precise_volume(b))>tolerance:
        return False
    for left,right in ((a,b),(b,a)):
        diff=BRepAlgoAPI_Cut(left,right)
        if not diff.IsDone() or diff.Shape().IsNull():
            return False
        if sum(abs(precise_volume(s)) for s in k.solids(diff.Shape()))>tolerance:
            return False
    return True


def flange_height(item):
    p=item.settings
    h,a,r,t=[f'({v})' for v in (p['height'],p['angle'],p['radius'],item.thickness)]
    # InventCraft evaluates trig functions in degrees. Preserve all references.
    return {'Dış':p['height'],'İç':f'{h}+{t}*tan({a}/2)',
            'Dış dik':f'{h}/sin({a})','İç dik':f'{h}/sin({a})+{t}*tan({a}/2)',
            'Teğet':f'{h}+({r}+{t})*(tan({a}/2)-1)'}[p['datum']]


def candidates(item):
    p=item.settings
    if item.kind=='located_fold' and p['location']=='Orta':
        for flip in (p['fixed'],not p['fixed']):
            yield F.FoldFeature(sketch_id=item.sources[0],thickness=item.thickness,angle=p['angle'],
                                bend_radius=p['radius'],flip_side=flip,flip_direction=p['flip'])
    if p.get('span')=='Tam kenar' and len(item.refs)==1 and not len(item.limits):
        if item.kind=='hem_span':
            kind={'Tek':'single','Çift':'double','Damla':'teardrop','Rulo':'rolled'}[p['style']]
            yield F.HemFeature(edges=item.refs,kind=kind,thickness=item.thickness,flipped=p['flip'],
                               first=p['value1'],second=p['value2'])
        if item.kind=='flange_span' and p['place'] in ('İçeride','Bitişik') and p['datum']!='Yüze kadar':
            yield F.FlangeFeature(edges=item.refs,height=flange_height(item),angle=p['angle'],
                bend_radius=p['radius'],thickness=item.thickness,flipped=p['flip'],
                position='inside' if p['place']=='İçeride' else 'adjacent')
    if item.kind=='ide' and not p.get('across_bends'):
        r=p['recipe']
        if r['file'].lower()=='rnd.ide' and not r.get('join'):
            size=next((float(v['value'])*10 for key,v in r['inputs'].items()
                       if key.split(':')[-1].lower()=='cap' and v['unit']=='mm'),0)
            if size>0 and math.isfinite(size):
                yield F.HoleFeature(sketch_id=item.sources[0],diameter=p['wide'] if p.get('custom') else str(size),
                                    through=False,depth=item.thickness)
    if item.kind=='normal_cut' and len(item.refs)==1:
        for reverse in (True,False):
            yield F.ExtrudeFeature(sketch_id=item.sources[0],reversed=reverse,operation=F.CUT,
                distance=item.thickness if p['mode']=='Kalınlık' else p['depth'])


def clone(doc):
    other=Document()
    other.stored=dict(doc.stored)
    other.images=dict(doc.images)
    other.path=doc.path
    other.load_dict(json.loads(doc.snapshot()))
    return other


def verified(doc):
    report=doc.rebuild()
    if not report.ok:
        raise ValueError(report.message)
    validate(doc.shape,None)
    return doc


def forming_match(before,after):
    from inventcraft.core import sheetmetal as sm
    from inventcraft.core.params import evaluate
    if len(k.solids(before.shape))!=1:
        return False
    for edited in (False,True):
        if edited:
            t=evaluate(before.sheet_metal.thickness,before.parameter_scope())
            for trial in (before,after):
                trial.params.set_expression('Thickness',str(t*1.05))
                verified(trial)
                if abs(evaluate(trial.sheet_metal.thickness,trial.parameter_scope())-t*1.05)>1e-5:
                    return False
            if not equivalent(before.shape,after.shape):
                return False
        a,b=(sm.flat_pattern(trial) for trial in (before,after))
        if a.left_out or b.left_out or len(a.bends)!=len(b.bends) or not equivalent(a.solid,b.solid):
            return False
    return True


def convert(doc):
    if doc.rollback_index is not None:
        raise ValueError('Parça sonu işaretini en alta alın.')
    copy=verified(clone(doc))
    changed=[]
    for i,item in enumerate(copy.features):
        if item.type_name!=PlusFeature.type_name or item.suppressed:
            continue
        if item.kind in ('ide','normal_cut'):
            sketch=copy.feature(item.sources[0])
            # An unbound sketch at today's upper Z can become a blind hole on a thicker sheet.
            if sketch.face_ref is None and (abs(sketch.sketch.plane.origin[2])>1e-7 or
                    abs(sketch.sketch.plane.normal[2])<.999999):
                continue
        for candidate in candidates(item):
            candidate.id,candidate.name=item.id,item.name
            candidate.solids=list(item.solids)
            trial=clone(copy)
            trial.features[i]=candidate
            # Compare the feature boundary as well as the final result. A later cut
            # must not be allowed to hide a failed or incorrectly located hole.
            before,after=clone(copy),clone(trial)
            before.features=before.features[:i+1]
            after.features=after.features[:i+1]
            try:
                if equivalent(verified(before).shape,verified(after).shape) and equivalent(
                        copy.shape,verified(trial).shape):
                    if item.kind in ('located_fold','flange_span','hem_span') and not forming_match(before,after):
                        continue
                    changed.append((item.id,item.name,candidate.type_name))
                    copy=trial
                    break
            except Exception:
                continue
    if not changed:
        raise ValueError('Birebir eşleşen yerleşik dönüşüm yok. Kaynak korundu.')
    if not equivalent(doc.shape,copy.shape):
        raise ValueError('Son geometri farklı.')
    return copy,changed,[f.name for f in copy.features if f.type_name==PlusFeature.type_name]


def write(copy,path):
    target=Path(path).resolve()
    if target.suffix.lower()!='.icpart' or target.exists():
        raise ValueError('Mevcut bir dosyaya yazılamaz. Yeni bir .icpart adı seçin.')
    temp=target.with_name('.sac-'+uuid.uuid4().hex+'.icpart')
    try:
        copy.save(str(temp),mirror=False)
        reopened=verified(Document.load(str(temp),build=False))
        if not equivalent(reopened.shape,copy.shape):
            raise ValueError('Tekrar açılan kopya farklı geometri içeriyor.')
        # Files on the same volume. Fail atomically if someone took the name.
        if os.name=='nt':
            os.rename(temp,target)
        else:
            os.link(temp,target)
        copy.path=str(target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def dialog(window):
    from PySide6 import QtWidgets as W
    copy,changed,kept=convert(window.document)
    info='\n'.join(f'{name} → {kind}' for _,name,kind in changed)
    if kept:
        info+='\n\nSheet Metal + gerektiren unsurlar\n'+', '.join(kept)
    else:
        info+='\n\nKopyada Sheet Metal + unsuru kalmadı.'
    if W.QMessageBox.question(window,'Native Copy',info+'\n\nYeni dosya oluşturulsun mu?')!=W.QMessageBox.Yes:
        return
    path,_=W.QFileDialog.getSaveFileName(window,'Save Native Copy','Yerli.icpart','InventCraft (*.icpart)')
    if path:
        window.status_message.setText('Yeni kopya · '+str(write(copy,path)))
