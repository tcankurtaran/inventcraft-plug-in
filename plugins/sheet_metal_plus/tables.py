"""Read Inventor 2017 millimetre deduction tables on explicit selection.
Only numerical data is persisted. Document rebuild never resolves a file path.
"""
import math,os
from pathlib import Path
import xml.etree.ElementTree as ET
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from inventcraft.core import sheetmetal as sm,kernel as k
from .geometry import validate,precise_volume


def library(methods=False):
    path=Path(os.environ.get('PUBLIC',r'C:\Users\Public'))/'Documents/Autodesk/Inventor 2017/Design Data/sheetmetalunfold.xml'
    if not path.is_file():
        return {}
    data={}
    for style in ET.parse(path).findall('Style'):
        if methods and style.get('Type') in ('1','4'):
            # Do not evaluate XML as executable code. A modified equation
            # must be qualified independently before a solver is selected.
            name=style.findtext("Name[@Language='1033']",'').strip()
            if style.get('Type')=='1' and name=='Default_KFactor':
                value=float(style.get('KFactor').split()[0])
                if 0.<value<1.:
                    data[name]=dict(name=name,method='k',factor=value)
            elif style.get('Type')=='4' and name=='BendCompensation':
                import hashlib
                rule=style.find('CustomEquation')
                if rule is None or rule.get('EquationIsOuterAngle')!='0' or rule.get('EquationType')!='1':
                    continue
                text='|'.join(''.join(e.get(k,'').split()) for e in rule.findall('Equation')
                              for k in ('EquationBound','EquationString'))
                if hashlib.sha256(text.encode()).hexdigest()=='eeaa76679832c19eed36fdafb1f0fb002726ea6a1bbb0947ea557de57db78ebc':
                    data[name]=dict(name=name,method='compensation-2017')
            continue
        table=style.find('BendTable')
        if style.get('Type')!='2' or table is None or table.get('InputUnit')!='3' or table.get('IsOuterAngle')!='0':
            continue
        name=style.findtext('Name','').strip()
        sheets=[]
        for item in table.findall('BendTableSheet'):
            r,a,v=([float(n) for n in item.get(key,'').split()] for key in
                   ('RadiusValues','AngleValues','CellValues'))
            if not r or not a or len(r)*len(a)!=len(v):
                raise ValueError(f'{name} tablosunda veri eksik.')
            sheets.append(dict(t=float(item.get('Thickness')),r=r,a=a,v=v))
        if name and sheets:
            if name in data:
                raise ValueError('Birden fazla büküm tablosu aynı adı kullanıyor.')
            data[name]=dict(name=name,sheets=sheets)
    return data


def lookup(keys,values,x,tol,label):
    points=sorted(zip(keys,values))
    for a,v in points:
        if abs(a-x)<=tol:
            return v
    for (a,v),(b,w) in zip(points,points[1:]):
        if a<x<b:
            return v+(x-a)*(w-v)/(b-a)
    raise ValueError(f'Büküm tablosu {label} değerini kapsamıyor ({x:g}).')


def factor_for(table,t,r,degrees):
    if table.get('method')=='k':
        factor=float(table['factor'])
        if not 0.<factor<1.:
            raise ValueError('Geçersiz K katsayısı.')
        return factor
    if table.get('method')=='compensation-2017':
        if not (0.<degrees<180. and t>0. and r>0.):
            raise ValueError('Büküm telafisi için geçerli açı, yarıçap ve kalınlık gerekli.')
        # The installed equation uses the opening angle beta. Below a 15°
        # bend the compensation is zero, so preserve the two outside lengths.
        angle=math.radians(degrees)
        if degrees<15.-1.e-7:
            return (2*(r+t)*math.tan(angle/2)/angle-r)/t
        return .325+.25*math.log10(r/t)
    rows=[s for s in table['sheets'] if abs(s['t']-t)<1.e-5]
    if len(rows)!=1:
        raise ValueError(f"{table['name']} için {t:g} mm kalınlık tekil olarak bulunamadı.")
    row=rows[0]
    radii,values,angles=row['r'],row['v'],row['a']
    n=len(radii)
    if n==0 or n*len(angles)!=len(values):
        raise ValueError('Eksik tablo hücresi.')
    cuts=[lookup(radii,values[i:i+n],r,.004,'yarıçap') for i in range(0,len(values),n)]
    deduction=lookup(angles,cuts,180-degrees,.0004,'açıklık açısı')
    angle=math.radians(degrees)
    allowance=2*(r+t)*math.tan(min(math.pi/2,angle)/2)-deduction
    if not math.isfinite(allowance) or allowance<1.e-5:
        raise ValueError('Geçersiz büküm payı.')
    return (allowance/angle-r)/t


def blank(body,base,t,factor,selected,table):
    from inventcraft.core.sheet import through_face
    from .forming import bend_graph,world_frame,transform
    # Check the unmodified geometric graph before changing allowance. A large
    # shop deduction may intentionally exceed the host's volume heuristic.
    test=sm.unfold(body,factor,base=base,thickness=t)
    if test.left_out or test.solid is None:
        raise ValueError('Temel açınım eksik. '+', '.join(test.left_out))
    frame,n=world_frame(base)
    panels,patches=[],[]
    moves=bend_graph(body,base,n,t,factor,selected,panels,table,patches)
    if len(moves)!=len(test.bends):
        raise ValueError('Tüm bükümler tabloda çözülemedi.')
    for face,tr in panels:
        panel,pockets=through_face(body,face)
        if pockets:
            raise ValueError('Kör cep içeren açınım üretime verilmedi.')
        patches.append(BRepBuilderAPI_Transform(panel,tr,True).Shape())
    inv=frame.Inverted()
    projected=[BRepBuilderAPI_Transform(face,inv,True).Shape() for face in patches]
    merged=sm._merge_flat(projected)
    flat=sm.FlatPattern(faces=k.faces(merged),thickness=t)
    for m in moves:
        a,b=(transform(inv,m[key])[:2] for key in ('a','b'))
        flat.bends.append((a,b,math.degrees(m['radians'])))
        flat.bend_info.append(m['info'])
    flat.solid=validate(k.extrude(flat.outline(),(0,0,-1),t))
    expected=sum(k.face_area(f) for patch in projected for f in k.faces(patch))*t
    if abs(precise_volume(flat.solid)-expected)>max(.001,expected*1.e-6):
        raise ValueError('Tablodaki değerlerle açınım panelleri üst üste geliyor.')
    return flat,moves,panels

def corner_factor(p,t,r,fallback):
    table=p.get('table')
    if not table:
        return fallback
    factor=factor_for(table,t,r,90.)
    if not 0.<factor<1.:
        raise ValueError('Köşe için tablodaki nötr eksen sacın dışında kalıyor.')
    return factor


def owner(doc):
    for item in reversed(doc.features):
        if (not item.suppressed and item.type_name=='sheet_metal_plus.v1'
                and (item.kind in ('pair','triple') or
                     item.kind=='join_face' and item.settings.get('transition','Standart')!='Standart')):
            return item


def document_table(doc):
    parent=owner(doc)
    if parent:
        return parent.settings.get('table')
    for feature in reversed(doc.features):
        if (not feature.suppressed and getattr(feature,'kind',None)=='contour_edge'
                and feature.settings.get('table')):
            return feature.settings['table']
    native=getattr(doc.sheet_metal,'bend_table',None)
    if not native:
        from .rules import read
        return read(doc).get('table')
    return {'name':native['name'],'sheets':native['sheets'],'ipt':True,
            'preserve_form':any(getattr(f,'source_kind',None)=='tool' and not f.suppressed for f in doc.features)}


def last_method(doc):
    """Manufacturing default: corner rule, last recorded bend operation, or native rule."""
    native=document_table(doc)
    if owner(doc):
        return native
    for item in reversed(doc.features):
        if item.suppressed or item.type_name!='sheet_metal_plus.v1':
            continue
        if item.kind in ('across','unfold') or item.kind=='ide' and item.settings.get('across_bends'):
            if 'table' in item.settings:
                return item.settings['table'] or native
    return native


def provider():
    import sys
    from inventcraft.core.features import FEATURE_TYPES
    adapter=sys.modules.get('inventcraft_plugin_ipt_bridge.sheet067')
    if adapter is None or 'ipt_solid_tool' not in FEATURE_TYPES:
        raise ValueError('IPT belgesinin özgün tablosu için IPT Bridge 0.7.0 gerekli.')
    return adapter


def install_contour_flat():
    """Route an explicit contour rule to the host blank, including drawing views.

    The host and IPT Bridge each supply a flat_pattern implementation. Keep the
    existing provider for all unrelated parts, imported IPTs and disabled plug-ins.
    """
    from inventcraft import __version__
    from .contour_views import active, contour
    from .engine import resolve, RefSet, evaluate
    if __version__!='0.6.7':
        return
    previous=getattr(sm.flat_pattern,'_smp_previous',sm.flat_pattern)

    def flat_pattern(doc):
        sheet=getattr(doc,'sheet_metal',None)
        if not active() or not contour(doc) or doc.shape is None or owner(doc):
            return previous(doc)
        table=last_method(doc)
        if not table or table.get('ipt'):
            return previous(doc)
        bodies=k.solids(doc.shape)
        if len(bodies)!=1:
            raise ValueError('Select a single sheet body before developing a contour with a rule.')
        body=bodies[0]
        base=resolve(RefSet.from_list(sheet.base),body)[0] if sheet.base else sm.base_face(body)
        scope=doc.parameter_scope()
        t=evaluate(sheet.thickness,scope)
        factor=evaluate(sheet.k_factor,scope)
        flat=blank(body,base,t,factor,[],table)[0]
        for feature in sheet.flat_features:
            if not feature.suppressed:
                feature.error=''
                try:
                    flat=feature.apply(flat,scope)
                except Exception as exc:
                    feature.error=str(exc)
                    raise
        return flat

    flat_pattern._smp_previous=previous
    sm.flat_pattern=flat_pattern
