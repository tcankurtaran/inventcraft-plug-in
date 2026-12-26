"""Optional local measurements of circular profiles driven by a flange height."""
import json
import math


def sample(path, driver, mm):
    from ipt_com import session, _typed
    from ipt_read import cast, profile
    with session() as (app, opened):
        doc = _typed(app.Documents.Open(str(path), False))
        opened.append(doc)
        cd = cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
        fs = cast(cd.Features,'SheetMetalFeatures')
        health = {f.Name:f.HealthStatus for f in fs}
        target, = [f for f in fs if f.Name == driver]
        extent = cast(target, 'FlangeFeature').Definition.HeightExtent
        value = cast(extent, 'DistanceHeightExtent').Distance
        value.Value = mm/10
        if not doc.Update2(False) or abs(value.Value*10-mm) > 1e-6:
            raise ValueError('Inventor rejected height')
        if any(f.HealthStatus not in (11778,health[f.Name]) for f in fs):
            raise ValueError('New Inventor feature failure')
        profiles = {}
        for raw in reversed(list(fs)):
            if raw.Type == 150998016 and not raw.Suppressed:
                cut = cast(raw, 'CutFeature')
                cut.SetEndOfPart(True)
                profiles[raw.Name] = profile(cut, False)
        return profiles


def enrich(data, driver, measure):
    """Record two independent probes. The validation height is not used here."""
    idx, = [i for i,f in enumerate(data['features']) if f['kind']=='flange' and f['name']==driver]
    item = data['features'][idx]
    value = item['height'].replace(',','.').strip()
    if not value.endswith('mm'):
        raise ValueError('Expected a scalar flange height in mm')
    h = float(value[:-2])
    low, high = (measure(x) for x in (h-1,h+1))
    name = 'IPT_H'+str(idx)
    if name in data['params'] or name in data.get('parameters',{}):
        raise ValueError('Driver name conflict')
    data['params'][name] = value
    item['height'] = name
    data['motion'] = dict(parameter=name, feature=driver, nominal=h, probe_mm=[h-1,h+1])
    for row in data['features'][idx+1:]:
        curves = row.get('curves', [])
        if row['kind']!='cut' or not curves or not all(c['type']=='circle' for c in curves):
            continue
        samples = [s[row['name']]['curves'] for s in (low,high)]
        if not all(len(cs)==len(curves) for cs in samples):
            raise ValueError('Profile topology changed')
        for i,c in enumerate(curves):
            pair = [cs[i] for cs in samples]
            if not all(p['type']=='circle' and abs(p['r']-c['r'])<1e-6 for p in pair):
                raise ValueError('Circle identity ambiguous')
            if any(math.dist(p['c'],c['c'])>1e-5 for p in pair):
                c['samples'] = [p['c'] for p in pair]


def expressions(centre, samples, driver):
    """Recognise unit translation or circular motion in sketch coordinates."""
    minus, plus = [[a-b for a,b in zip(pt,centre)] for pt in samples]
    linear = [(b-a)/2 for a,b in zip(minus,plus)]
    sag = [(a+b)/2 for a,b in zip(minus,plus)]
    delta = "("+driver['parameter']+" - "+str(driver['nominal'])+")"
    if max(map(abs,linear+sag)) < 1e-5:
        return {}
    axes = [i for i,v in enumerate(linear) if abs(abs(v)-1)<1e-5]
    if len(axes)!=1:
        raise ValueError('Unrecognised movement')
    axis = axes[0]
    other = 1-axis
    if abs(linear[other])>1e-5 or abs(sag[axis])>1e-5:
        raise ValueError('Unconfirmed circular motion')
    changes = {axis: ('+' if linear[axis]>0 else '-')+delta}
    s = sag[other]
    if abs(s)>1e-5:
        r = (1+s*s)/(2*abs(s))
        if abs(r-round(r,3))>5e-5 or r<=1:
            raise ValueError('Unconfirmed arc radius')
        r = round(r,3)
        changes[other] = ('+' if s>0 else '-')+f'({r}-sqrt({r*r}-{delta}*{delta}))'
    return {i:str(centre[i])+expr for i,expr in changes.items()}


def measure_ipt(path, folder, driver):
    file = folder/'history.json'
    record = json.loads(file.read_text(encoding='utf8'))
    enrich(record, driver, lambda mm:sample(path,driver,mm))
    file.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')
