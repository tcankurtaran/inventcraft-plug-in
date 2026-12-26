"""Check the actual document table and punch definitions before reconstruction."""
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from ic_archive import load,digest


def check_table(base,plan):
    from inventcraft_plugin_ipt_bridge.ipt_table import read_table
    h=plan['history']
    if h['unfold']['type']!=28674:return dict(source='linear',k=h['k'])
    style=h['unfold']['name']
    table=plan['bend_table']
    path=base/'Plan'/Path(h['source']).stem/'table.txt'
    sheets=read_table(path)
    if table['name']!=style or table['sheets']!=sheets:raise ValueError('Belgenin büküm tablosu farklı')
    xml=base/'sheetmetalunfold.xml'
    info=dict(source='document',style=style,tableSha=digest(path),k=h['k'],
              cells=sum(len(v) for s in sheets for _,v in s['rows']),designData='missing')
    if not xml.is_file():return info
    candidates=[s for s in ET.parse(xml).findall('Style')
                if any((n.text or '').strip()==style for n in s.findall('Name'))]
    if len(candidates)!=1:return info
    data=candidates[0]
    library=[]
    for item in data.iter('BendTableSheet'):
        angles,radii,values=[[float(v) for v in item.get(k).split()] for k in ('AngleValues','RadiusValues','CellValues')]
        n=len(radii)
        if not n or len(values)!=len(angles)*n:raise ValueError('Design Data tablosu eksik')
        library.append(dict(t=float(item.get('Thickness')),r=radii,
                            rows=[[a,values[i*n:(i+1)*n]] for i,a in enumerate(angles)]))
    def rows(values):
        return sorted((round(s['t'],7),round(r,7),round(a,7),round(v,7))
                      for s in values for a,vs in s['rows'] for r,v in zip(s['r'],vs))
    info.update(designData='identical' if rows(sheets)==rows(library) else 'document_override',
                xmlSha=digest(xml),libraryK=data.get('KFactorBackup'))
    return info


def check(base,plan,used):
    history=plan['history']
    used['bendAudit']=check_table(base,plan)
    used['bendAudit']['measurements']=verify_allowances(base,plan)
    # Evidence from older packages is kept alongside the reader. A new
    # export can include the same coupon measurements with the part.
    proof=Path(__file__).with_name('punch-coupons.json')
    records=load(proof) if proof.exists() else []
    if (base/'PunchTests.json').exists():records=records+load(base/'PunchTests.json')
    rows={r['name']:r for r in history['features'] if r.get('ide')}
    if set(rows)!={p['feature'] for p in used['punches']}:raise ValueError('Zımba listesi farklı')
    for punch in used['punches']:
        row=rows[punch['feature']]
        template=punch['template']
        if row.get('template',{})!=template or row.get('catalog',[])!=punch['files']:
            raise ValueError('Geçmişteki IDE kaydı farklı')
        sig=template.get('sha256')
        if not sig or len(punch['files'])!=1:continue
        if len(sig)!=64 or any(c not in '0123456789abcdef' for c in sig) or digest(base/(sig+'.ide'))!=sig:
            raise ValueError('Zımba özeti farklı')
        if not template.get('compatible_names') or not all(v and v[2]=='mm' for v in row['inputs'].values()):continue
        values={k.rsplit(':',1)[-1].casefold():round(v[1]*10,8) for k,v in row['inputs'].items()}
        if sorted(values)!=sorted(template['input_names']):raise ValueError('IDE girişleri farklı')
        evidence=next((c for c in records if c['sha256']==sig and c['file']==row['ide']
                       and c['sourceIdentity']==row['identity'] and c['inputs']==values
                       and abs(c['thickness']-history['thickness'])<1e-7),None)
        if evidence is None:continue
        exact=evidence['identity']==row['identity']
        count=evidence['faces']*len(row['centres'])
        punch.update(method='identity' if exact else 'tested_compatible_inputs',
                     catalogId=evidence['identity'],sourceId=row['identity'],sameIdentity=exact,
                     inputMM=values,expectedFaces=count,sourceFaces=len(row['surfaces']),
                     geometry='embedded_document',coupon=True)
    return used


def tangent_pairs(history,lines):
    result=[]
    for b in history['flat']['bends']:
        a,z=b['line']
        axis=max((0,1),key=lambda i:abs(z[i]-a[i]))
        mid=(a[axis]+z[axis])/2
        side=1-axis
        offsets=sorted(p[side]-a[side] for p,q in lines if abs(p[side]-q[side])<1e-5 and min(p[axis],q[axis])<mid<max(p[axis],q[axis]))
        below=max(t for t in offsets if t<0)
        above=min(t for t in offsets if t>0)
        if abs(above+below)>1e-4: raise ValueError('Merkez ve teğetler uyuşmuyor')
        result.append(dict(angle=round(b['angle'],8),r=round(b['radius'],8),allowance=round(above-below,9)))
    return result


def verify_allowances(base,plan):
    from inventcraft_plugin_ipt_bridge.ipt_table import allowance
    h=plan['history']
    if not plan.get('bend_table'):return []
    path=base/'Tangents.json'
    fallback=Path(__file__).with_name('bend-samples.json')
    if path.exists():measurements=tangent_pairs(h,load(path))
    elif fallback.exists():measurements=load(fallback).get(h['sha256'],[])
    else:return []
    if measurements and len(measurements)!=len(h['flat']['bends']):raise ValueError('Eksik teğet ölçümü')
    checked=[]
    for row in measurements:
        angle=math.radians(row['angle'])
        try:
            actual=allowance(plan['bend_table']['sheets'],h['thickness'],row['r'],angle)
            rule='table'
        except ValueError:
            actual=angle*(row['r']+h['k']*h['thickness'])
            rule='outside_table_linear'
        if abs(actual-row['allowance'])>1e-5:raise ValueError(('Büküm boyu uyuşmuyor',row,actual))
        checked.append(dict(row,method=rule,errorMM=abs(actual-row['allowance'])))
    return checked
