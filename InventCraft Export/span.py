"""Transfer symmetric spans, end stations and measured punch pitches."""
from fractions import Fraction
import math
from inventcraft.core.features import MoveFeature
from editable import bind

from inventor_data import sample

def translate(sk, point, delta, factor):
    if abs(factor)<1e-8:
        return
    ratio = Fraction(factor).limit_denominator(10000)
    if abs(float(ratio)-factor)>1e-8:
        raise ValueError('Belirsiz delik aralığı')
    change = f' + ({delta})*({ratio})'
    for c in sk.constraints.values():
        if c.kind=='distance_x' and c.points[-1]==point.id:
            c.expression = '('+c.expression+')'+change
            return
    sk.add_constraint('distance_x',points=[sk.ensure_origin_point(),point.id],
                      expression=str(point.x)+change)


def connect(path,d,h,m,series=None):
    if len(d.features)<3: return
    base=d.features[1]
    if base.type_name!='contour_flange' or base.direction!='symmetric': return
    key=m['Features'][0]['widthParameter']
    params={p['Name']:(p['Expression'],float(p['Value'])*10)
            for p in m['Parameters'] if p['Units']=='mm'}
    width=float(base.width)
    base.width=bind(d,params,key)
    delta=f'({base.width} - {width})'
    half=delta+'/2'
    chain=list(d.features)
    lookup={f.name:f for f in chain}
    series=series if series is not None else sample(path,key)
    first=next(f for f in h['features'] if f['kind']=='punch')
    stop=chain.index(lookup[first['sketch']])
    middle=chain[2:stop]
    far=[f for f in middle if ' kesişim -1' in f.name or ' (ayna)' in f.name
         or (f.type_name=='mirror' and any(lookup[r['name']+' kesim'].id in f.parents
             for r in h['features'] if r['kind']=='flange' and r['name']+' kesim' in lookup))]
    # A mirrored clearance is cut before the bends. Both tools stay at the
    # original positive station while the stock moves between end operations.
    early=[f for f in middle if f.type_name=='mirror' and f not in far]
    d.features=chain[:2]
    def move(label,expr):
        d.add_feature(MoveFeature(name='Boy · '+label,dz=expr))
    move('ilk uç','-'+half)
    for f in middle:
        if f in far: continue
        if f in early:
            move('kesim aynası',delta)
            d.features.append(f)
            move('büküm başlangıcı','-'+delta)
        else:
            if f.type_name=='sketch' and f.face_ref and f.sketch.plane.xdir[2]>.999:
                for pt in list(f.sketch.points.values()):
                    translate(f.sketch,pt,delta,1.)
            d.features.append(f)
    move('ikinci uç',delta)
    d.features.extend(far)
    move('merkez','-'+half)
    tail=chain[stop:]
    formed=next((f for f in tail if f.type_name=='ipt_solid_tool' and f.source_kind=='tool'),None)
    group=set()
    if formed:
        mirror=next(f for f in tail if f.type_name=='mirror' and formed.id in f.parents)
        group={f.sketch_id for f in tail if f.id in mirror.parents and f.type_name=='extrude'}
        if len(group)!=1 or tail[-1]!=mirror: raise ValueError('Kabartma grubu')
    for row in h['features']:
        if row['name'] not in series or row['sketch'] not in lookup: continue
        f=lookup[row['sketch']]
        sk=f.sketch
        if abs(sk.plane.xdir[2]-1)>1e-7: raise ValueError('Zımba yönü')
        first,plus,minus=series[row['name']]
        for pt in list(sk.points.values()):
            if pt.fixed: continue
            z=sk.plane.to_3d(*pt.as_tuple())[2]
            i=min(range(len(first)),key=lambda j:abs(z-first[j][2]))
            slope=(plus[i][2]-first[i][2])/2
            if math.dist(first[i][:2],plus[i][:2])>1e-6:
                raise ValueError('Doğrusal olmayan zımba hareketi')
            follows=not any(c.kind=='distance_x' and c.points[-1]==pt.id and 'tan(' in c.expression
                            for c in sk.constraints.values())
            reverse=(first[i][2]-minus[i][2])/2
            if follows:
                f.pitch=getattr(f,'pitch',{})
                f.pitch[pt.id]=(slope,reverse)
            if abs(reverse-slope)>1e-7:
                translate(sk,pt,'max(0,'+delta+')',slope+.5)
                translate(sk,pt,'min(0,'+delta+')',reverse+.5)
            else:
                translate(sk,pt,delta,slope+.5)
    for f in tail:
        if f.id in group: move('kabartma','-'+half)
        if formed and f==mirror: move('kabartma aynası',delta)
        d.features.append(f)
    if formed: move('kapanış','-'+half)
    return key
