"""Parametric cutters. Positive Z points out of the sheet."""
import math
from inventcraft.core import kernel as k
from . import punch_profiles
from .geometry import validate,panel,plane,precise_volume


OVAL_WIDTH=(12.70,15.748,19.05,25.4)
OVAL_LENGTH=(19.05,25.4,31.75,38.1)
PARAMETERS=('wide','long')+tuple('tool_dim_'+str(i) for i in range(3,12))
SCHEMAS={
    **punch_profiles.SCHEMA,
    'RND.ide':(('Diameter','Cap'),),
    '11 SOMUN PERCIN.ide':(('Across Flats','d3'),),
    '8 SOMUN PERCIN.ide':(('Across Flats','d3'),),
    'REC.ide':(('X Length','Boy'),('Y Length','En')),
    'SQR.ide':(('Side','UZUNLUK'),),
    'SQRWR.ide':(('Side','d6'),),
    'OBR.ide':(('Width','d1'),('Overall Length','d2')),
    'OBR&RND.ide':(('Width','d3'),('Overall Length','d4')),
    'obround.ide':(('Width','width'),('Overall Length','length')),
}


def dimensions(row):
    values={key.rsplit(':',1)[-1]:(math.degrees(v['value']) if v['unit']=='deg' else v['value']*10) for key,v in row['inputs'].items()}
    fields=SCHEMAS.get(row['file'],())
    if row.get('join') or not all(k in values for title,k in fields):
        return []
    return [(title,values[k]) for title,k in fields]


def make(name,w,h,t):
    def circle(d,x=0,y=0):
        return k.cylinder(d/2,t,(x,y,-t))
    def box(x,y):
        return k.box(x,y,t,(-x/2,-y/2,-t))
    if name=='RND.ide':
        return circle(w)
    if name in ('11 SOMUN PERCIN.ide','8 SOMUN PERCIN.ide'):
        r=w/math.sqrt(3)
        face=panel([(r*math.cos(j*math.pi/3),r*math.sin(j*math.pi/3),0) for j in range(6)])
        return k.extrude(face,(0,0,-1),t)
    if name in ('SQR.ide','REC.ide'):
        return box(w,w if name=='SQR.ide' else h)
    if name=='SQRWR.ide':
        if w*(math.sqrt(2)-1)<=.5:
            raise ValueError('Kare kenarı merkez deliğine göre çok küçük.')
        return k.unify_h(k.fuse_all([box(w,w),circle(w+.5)]))[0]
    if name not in ('OBR.ide','OBR&RND.ide','obround.ide'):
        raise ValueError('Takım için ölçü değişimi desteklenmiyor.')
    if name=='obround.ide' and (min(abs(w-v) for v in OVAL_WIDTH)>1.e-5 or
            min(abs(h-v) for v in OVAL_LENGTH)>1.e-5):
        raise ValueError('Oval ölçüleri katalogda izin verilen listeden seçin.')
    if h<=w+1.e-5:
        raise ValueError('Oval boyu genişlikten fazla olmalı.')
    pieces=[box(w,h-w),circle(w,0,(h-w)/2),circle(w,0,-(h-w)/2)]
    if name=='OBR&RND.ide':
        if h<=w+.5:
            raise ValueError('Merkez deliği oval boyunu aşıyor.')
        pieces.append(circle(w+.5))
    tool=k.unify_h(k.fuse_all(pieces))[0]
    return k.rotate(tool,(0,0,0),(0,0,1),90) if name=='obround.ide' else tool


def prismatic(shape,old,t):
    from .migration import equivalent
    items=[]
    for part in k.solids(shape):
        cap=[f for f in k.faces(part) if plane(f) and k.face_normal(f)[2]>.999999
             and abs(k.shape_centre(f)[2])<1e-5]
        if len(cap)!=1 or not equivalent(part,k.extrude(cap[0],(0,0,-1),old)):
            raise ValueError('Takım tekdüze bir kesici değil. Özgün kalınlığı kullanın.')
        items.append(k.extrude(cap[0],(0,0,-1),t))
    return validate(items[0] if len(items)==1 else k.compound(items),None)


def same_family(a,b):
    # Inventor assigns a different template descriptor across sessions.
    # Bind by the actual source digest, table row and non-gauge parameters.
    def invariant(r):
        return sorted((key.split(':')[-1],v['unit'],round(v['value'],9)) for key,v in r['inputs'].items()
                      if key.split(':')[-1].casefold()!='sackalınlığı')
    return (a.get('join') and b.get('join') and a.get('sha256') and
            all(a.get(key)==b.get(key) for key in ('file','sha256','table_row')) and
            invariant(a)==invariant(b))


def variants(row,rows):
    if not row.get('join') or not row.get('flat'):
        return []
    candidates={}
    for alt in rows:
        if alt.get('flat') and abs(row['t']-alt['t'])>1.e-6 and same_family(row,alt):
            candidates.setdefault(round(alt['t'],6),alt)
    return [candidates[t] for t in sorted(candidates)]


def resized(p,size,t):
    from .stamps import encode,decode
    row=p['recipe']
    if not p.get('custom') and (not p.get('adapt') or abs(row['t']-t)<1.e-7):
        return row
    if row.get('join') and p.get('adapt') and not p.get('custom'):
        valid=variants(row,p.get('variants',[]))
        for alt in valid:
            if abs(alt['t']-t)<1.e-7:
                return alt
        gauges=', '.join(f'{x:g}' for x in sorted([r['t'] for r in valid]+[row['t']]))
        raise ValueError(f"{row['file']} için {t:g} mm form yok. Dosyadaki kalınlıklar (mm) · {gauges}")
    if row.get('join') or not row.get('cut'):
        raise ValueError('Formlu zımbalar yalnız doğrulanmış kalınlıkta kullanılabilir.')
    if p.get('custom'):
        params=dimensions(row)
        if not params:
            raise ValueError('Takımın boyut şeması desteklenmiyor.')
        if row['file'] in punch_profiles.SCHEMA:
            values=[size(code) for code in PARAMETERS[:len(params)]]
            tool=validate(punch_profiles.make(row['file'],values,t),None)
        else:
            tool=validate(make(row['file'],size('wide'),size('long') if len(params)>1 else 0,t))
    else:
        tool=prismatic(decode(row['cut']),row['t'],t)
    return dict(row,t=t,cut=encode(tool),volume=40000*t-precise_volume(tool))
