"""Explicit sheet defaults. Keep existing geometry and the document's undo stack safe."""
import json, math, os, re
from pathlib import Path
import xml.etree.ElementTree as ET
from inventcraft.core import sheetmetal as sm
from inventcraft.core.params import evaluate
from . import tables

PROPERTY='Sac + · Inventor 2017'


def expression(raw):
    value=raw.replace('#Thickness#','Thickness').replace('#BendRadius#','BendRadius').strip()
    if not re.fullmatch(r'(?:[0-9.]+|Thickness|BendRadius)(?:\s*\*\s*[0-9.]+)?(?:\s*(?:mm|in|ul))?',value):
        raise ValueError('Bilinmeyen sac kuralı ölçüsü.')
    if value.endswith('in'):
        return f'{25.4*float(value[:-2]):.10g}'
    return re.sub(r'\s*(?:mm|ul)$','',value)


def styles():
    path=Path(os.environ.get('PUBLIC',r'C:\Users\Public'))/'Documents/Autodesk/Inventor 2017/Design Data/sheetmetalrules.xml'
    if not path.is_file():
        return {}
    methods=tables.library(methods=True)
    out={}
    for rule in ET.parse(path).findall('Style'):
        name=rule.findtext("Name[@Language='1033']",'').strip()
        method=methods.get(rule.findtext("SubStyle[@Type='UnfoldStyle']",'').strip())
        if not name or not method:
            continue
        try:
            vals={k:expression(rule.get(k,'')) for k in ('Thickness','BendRadius','GapSize',
                'MinimumRemnant','ReliefWidth','ReliefDepth','TransitionRadius',
                'TwoBendIntersectionSize','ThreeBendIntersectionSize')}
        except ValueError:
            continue
        # These enum encodings are verified against the 2017 template.
        if all(rule.get(k)==v for k,v in [('BendReliefType','2'),('BendTransitionType','1'),
                ('TwoBendIntersectionType','4'),('ThreeBendIntersectionType','4')]):
            vals['ShapeDefaults']='2017'
        out[name]=dict(style=name,table=None if method.get('method')=='k' else method,
                       factor=str(method.get('factor',.44)),**vals)
    return out


def read(doc):
    raw=doc.properties.get(PROPERTY)
    if raw is None:
        return {}
    try:
        value=json.loads(raw)
        if not isinstance(value,dict) or not isinstance(value['style'],str):
            raise ValueError()
        if value.get('table') is not None and not isinstance(value['table'],dict):
            raise ValueError()
        return value
    except (ValueError,KeyError,TypeError):
        raise ValueError('Sac + belge kuralı okunamadı. Belge özelliklerindeki kuralı denetleyin.')


def initial(doc):
    rule=read(doc)
    if not doc.sheet_metal:
        return styles().get('Default_mm',dict(style='Özel',Thickness='1',BendRadius='Thickness',
                                               GapSize='Thickness',factor='0.44',table=None))
    sheet=doc.sheet_metal
    for key,expr in [('Thickness',sheet.thickness),('BendRadius',sheet.bend_radius)]:
        rule[key]=doc.params[key].expression if key in doc.params and expr==key else str(expr)
    rule.setdefault('style','Özel')
    rule.setdefault('table',None)
    rule.update(GapSize=sheet.gap,factor=sheet.k_factor)
    return rule


def seed(doc,key,p):
    rule=read(doc)
    if not rule:
        return
    source={'relief':'ReliefWidth','relief_depth':'ReliefDepth','remnant':'MinimumRemnant',
            'arc_radius':'TransitionRadius','round':'ThreeBendIntersectionSize','size':'TwoBendIntersectionSize'}
    if key in ('pair','triple','overlap','rip_corner','contour_edge'):
        source['gap']='GapSize'
        source['seam']='GapSize'
    for target,field in source.items():
        if target in p and field in rule:
            p[target]=rule[field]
    if rule.get('ShapeDefaults')=='2017':
        if key=='pair':
            p['style']='Büküme kadar'
        if key=='triple':
            p['mode']='Yarıçap'
        if key=='join_face':
            p['transition']='Yok (eğri)'
    if key in ('pair','triple'):
        p['table']=rule.get('table')


def numbers(doc,rule):
    scope=dict(doc.parameter_scope())
    for key in ('Thickness','BendRadius','GapSize','factor'):
        value=evaluate(rule[key],scope)
        if not math.isfinite(value) or value<=0 or (key=='factor' and value>=1):
            raise ValueError('Pozitif ölçü ve 0 ile 1 arasında bir K katsayısı girin.')
        scope[key]=value
    t,r=scope['Thickness'],scope['BendRadius']
    table=rule.get('table')
    k=tables.factor_for(table,t,r,90.) if table else scope['factor']
    return t,r,scope['GapSize'],math.pi/2*(r+k*t)


def change(doc,rule):
    if doc.rollback_index is not None:
        raise ValueError('Parça sonu işaretini en alta taşıyın.')
    if doc.units!='mm':
        raise ValueError('Sac kuralı için milimetre birimli bir parça açın.')
    if getattr(doc.sheet_metal,'bend_table',None):
        raise ValueError('IPT Bridge kuralı korunuyor. Kaynak tablolu parçayı kendi ayarlarıyla açın.')
    if doc.sheet_metal is None and doc.shape is not None:
        raise ValueError('Katı parçayı önce InventCraft ile saca dönüştürün.')
    numbers(doc,rule)
    original=read(doc).get('table')
    table=rule.get('table')
    if doc.sheet_metal is None:
        if any(key in doc.params for key in ('Thickness','BendRadius')):
            raise ValueError('Aynı adlı parametreler mevcut. Önce sac varsayılanlarını tanımlayın.')
        sm.convert(doc,thickness=rule['Thickness'],bend_radius=rule['BendRadius'],k_factor=rule['factor'])
    else:
        for key,attr in [('Thickness','thickness'),('BendRadius','bend_radius')]:
            if getattr(doc.sheet_metal,attr)==key and key in doc.params:
                doc.params.set_expression(key,rule[key])
            else:
                setattr(doc.sheet_metal,attr,rule[key])
        doc.sheet_metal.k_factor=rule['factor']
    doc.sheet_metal.gap=rule['GapSize']
    doc.properties[PROPERTY]=json.dumps(rule,ensure_ascii=False,separators=(',',':'))
    # Rebind previous defaults while preserving independent operation overrides.
    for f in doc.features:
        if getattr(f,'type_name','')!='sheet_metal_plus.v1':
            continue
        if f.kind in ('pair','triple','unfold','across') or f.kind=='ide' and f.settings.get('across_bends'):
            if f.settings.get('table')==original and (f.kind in ('pair','triple') or not tables.owner(doc)):
                f.settings['table']=table
    doc.modified=True
    state=doc.rebuild()
    if not state.ok:
        raise ValueError(state.message)
    if doc.shape is not None:
        from .geometry import validate
        validate(doc.shape,None)


def apply(doc,rule):
    from inventcraft.core.document import Document
    old=doc.snapshot()
    trial=Document()
    trial.stored=dict(doc.stored)
    trial.load_dict(json.loads(old))
    if doc.shape is not None:
        report=trial.rebuild()
        if not report.ok:
            raise ValueError(report.message)
    change(trial,rule)
    if trial.shape is not None and rule.get('table'):
        from .develop import drawing
        drawing(trial,layout='Inventor 2017')
    changed=doc.modified
    undo,redo,settled=list(doc._undo),list(doc._redo),getattr(doc,'_settled',None)
    doc.push_undo()
    try:
        change(doc,rule)
        doc.note_change()
    except Exception:
        doc.load_dict(json.loads(old))
        doc.rebuild()
        doc._undo[:],doc._redo[:],doc._settled=undo,redo,settled
        doc.modified=changed
        raise


def dialog(window):
    from .ui import layout
    from PySide6 import QtWidgets as W,QtCore as C
    doc=window.document
    current=initial(doc)
    options=styles()
    methods=tables.library(methods=True)
    d,form=layout(window,'Sheet Metal Defaults',
        'Inventor 2017 · Design Data. Kalınlık, iç yarıçap, boşluk ve K katsayısı parçaya uygulanır. '
        'Export Flat DXF ve yeni büküm işlemleri seçtiğiniz açınım yöntemini kullanır.')
    d.resize(min(555,window.screen().availableGeometry().width()-30),430)
    source=W.QComboBox()
    source.setObjectName('rule')
    source.addItem('Part · '+current['style'] if doc.sheet_metal else 'New Sheet · '+current['style'],current)
    for name,rule in options.items():
        source.addItem(name+'  ·  '+rule['Thickness']+' mm',rule)
    form.addRow('Source',source)
    fields={}
    for key,title in (('Thickness','Thickness (mm)'),('BendRadius','Bend Radius (mm)'),
                      ('GapSize','Gap (mm)'),('factor','K Factor')):
        field=W.QLineEdit()
        field.setObjectName(key)
        fields[key]=field
        form.addRow(title,field)
    combo=W.QComboBox()
    combo.setObjectName('table')
    combo.addItem('Part K Factor',None)
    for name,method in sorted(methods.items()):
        combo.addItem(name,method)
    form.addRow('Unfold Method',combo)
    hint=W.QLabel()
    hint.setObjectName('rule_summary')
    hint.setTextFormat(C.Qt.PlainText)
    hint.setWordWrap(True)
    hint.setMinimumHeight(62)
    form.addRow(hint)
    ok=d.findChild(W.QDialogButtonBox).button(W.QDialogButtonBox.Ok)
    def values():
        val=source.currentData().copy()
        val.update({k:c.text().strip().replace(',','.') for k,c in fields.items()})
        val['table']=combo.currentData()
        return val
    def refresh(*_):
        try:
            val=values()
            t,r,g,ba=numbers(doc,val)
            note=f'90° büküm payı {ba:.4f} mm  ·  Kalınlık {t:g} mm  ·  R {r:g} mm'
            if not r<ba*2/math.pi<r+t:
                note+='\nUyarı · Nötr eksen sac dışında. Tabloyu ve kalıbı üretim öncesi doğrulayın.'
            if val.get('table'):
                note+='\nYerleşik Flat Pattern kendi K değerini kullanır. Kesim için Export Flat DXF seçin.'
            elif val.get('ShapeDefaults'):
                note+='\nYeni işlemlerde düz rahatlatma ve en küçük artık için 2 × kalınlık kullanılır.'
            ok.setEnabled(True)
        except Exception as exc:
            note=str(exc)[:195]
            ok.setEnabled(False)
        hint.setText(note)
    def load(*_):
        data=source.currentData()
        for key,field in fields.items():
            field.setText(data[key])
        table=data.get('table')
        i=next((i for i in range(combo.count()) if combo.itemData(i)==table),None)
        if i is None:
            combo.addItem('Kayıtlı · '+table['name'],table)
            i=combo.count()-1
        combo.setCurrentIndex(i)
        refresh()
    source.currentIndexChanged.connect(load)
    combo.currentIndexChanged.connect(refresh)
    for field in fields.values():
        field.textChanged.connect(refresh)
    load()
    if d.exec()!=W.QDialog.Accepted:
        return
    if window.document is not doc:
        raise ValueError('Etkin parça değişti.')
    try:
        apply(doc,values())
    finally:
        window.rebuild()
    window.status_message.setText('Sac kuralı uygulandı. Ctrl+Z ile geri alabilirsiniz.')
