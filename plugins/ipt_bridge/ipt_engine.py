"""Target-independent IPT to millimetre-based operation plans."""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path

if __package__:
    from .ipt_table import read_table
else:
    from ipt_table import read_table

VERSION = '0.6.0'


def literal(expr):
    # Decimal commas on scalar lengths and angles from localized Inventor.
    return re.sub(r'^([+-]?\d+),(\d+)(\s*(?:mm|deg|cm|in)?)$', r'\1.\2\3', expr)


def straight_runs(loop):
    # A sketch can have several consecutive line entities along one solid edge.
    # Keep changes of direction and reversals, discard only interior points.
    result = []
    for i, b in enumerate(loop):
        a, c = loop[i-1], loop[(i+1) % len(loop)]
        ab = [v-u for u,v in zip(a,b)]
        ac = [v-u for u,v in zip(a,c)]
        length2 = sum(v*v for v in ac)
        if length2:
            u = sum(x*y for x,y in zip(ab,ac))/length2
            if 0 < u < 1 and math.dist(ab,[u*y for y in ac]) < 1e-7:
                continue
        result.append(b)
    return result


def parameters(part):
    ordered = []
    added=set()
    def parameter(name, chain=()):
        if name in added:
            return
        if name in chain:
            raise ValueError('Cyclic parameter: '+name)
        parameters=part.get('parameters',{})
        param=parameters.get(name,{})
        expr=literal(part['params'].get(name,param.get('expression','')))
        for ref in re.findall(r'\b[A-Za-z_]\w*\b',expr):
            if ref in parameters and ref not in ('Thickness','BendRadius'):
                parameter(ref,chain+(name,))
        expr=re.sub(r'(?<=\d)\s+ul\b','',expr)
        ordered.append([name,expr,param.get('units','mm')])
        added.add(name)
    for name in part['params']:
        parameter(name)
    return ordered


def materialize(record):
    if record.get('schema') != 1 or not record.get('features'):
        raise ValueError("Unknown or empty history")
    if not math.isfinite(record['thickness']) or record['thickness'] <= 0:
        raise ValueError("Invalid sheet thickness")
    if not re.fullmatch('[a-f0-9]{64}', record['sha256']):
        raise ValueError('Missing source fingerprint')
    data = dict(record, ordered_parameters=parameters(record))
    if 'base' in record:
        data['base'] = materialize(record['base'])
    for row in record['features']:
        if row['kind'] == 'derived' and row['sha256'] != data['base']['sha256']:
            raise ValueError('Inconsistent derived part')
    return data


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def plan(source):
    data = materialize(json.loads((source/'history.json').read_text(encoding='utf8')))
    method = data['unfold']
    table = {}
    files = {'folded.step', 'history.json'}
    if data.get('route') != 'linked':
        if method['type'] == 28674:
            table = dict(name=method['name'], sheets=read_table(source/'table.txt'))
            files.add('table.txt')
        elif method['type'] != 28673:
            raise ValueError('Unsupported unfold equation')
        for i, f in enumerate(data['features']):
            if f['kind'] != 'suppressed':
                files.add(f'{i}.step')
    for pattern in ('*.step', '*.operands', 'bends.json'):
        files.update(p.name for p in source.glob(pattern))
    return dict(engine=VERSION, schema=1, units='mm', history=data, bend_table=table,
                artifacts={name: sha(source/name) for name in sorted(files)})


def write_plan(source):
    result = plan(source)
    with (source/'plan.json').open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, ensure_ascii=False, allow_nan=False)
    return result


def checked_plan(folder):
    saved = json.loads((folder/'plan.json').read_text(encoding='utf8'))
    expected = plan(folder)
    if saved.get('engine') in ('0.5.0', '0.5.1', '0.5.2'):
        expected['engine'] = saved['engine']
    if saved != expected:
        raise ValueError('Stale or modified plan, history or reference geometry')
    return saved


def read_ipt(path, folder, catalog, follow=None, *, batch=None):
    from ipt_com import session, shutdown, _typed, _translate, STEP_ID
    from ipt_capture import capture, supplement, catalog_index
    from ipt_read import extract
    if path.suffix.lower() != '.ipt' or not path.is_file():
        raise ValueError('Expected an IPT file')
    before = sha(path)
    try:
        with session() as (app, parts):
            doc = _typed(app.Documents.Open(str(path), False))
            parts.append(doc)
            print('Belge açıldı. Unsur ağacı inceleniyor.', flush=True)
            # A feature mirror is local. Only derived parts require the
            # dependency reader, whose punch support is deliberately narrow.
            linked = any(f.Type == 83921152 for f in doc.ComponentDefinition.Features)
            if not linked:
                capture(path,folder,(app,parts,doc))
        if linked and follow:
            raise ValueError('Linked motion not supported')
        if linked:
            folder.mkdir(parents=True, exist_ok=False)
            history = extract(path)
            with session() as (app, parts):
                doc = _typed(app.Documents.Open(str(path), False))
                parts.append(doc)
                _translate(app, doc, str(folder/'folded.step'), STEP_ID)
            history['route'] = 'linked'
            (folder/'history.json').write_text(json.dumps(history, ensure_ascii=False), encoding='utf8')
        else:
            print('Sac geometrisi alınıyor', flush=True)
            rows=json.loads((folder/'record.json').read_text(encoding='utf8'))['features']
            print('Eskiz bağlantıları ve katalog bilgileri okunuyor', flush=True)
            library=[]
            if any(f.get('ide') for f in rows) and catalog.is_dir():
                if batch is None:
                    library=catalog_index(catalog)
                else:
                    if 'catalog' not in batch:
                        batch['catalog']=catalog_index(catalog)
                    library=batch['catalog']
            supplement(path,folder,library,catalog)
            if follow:
                from ipt_motion import measure_ipt
                print('Flanş ölçüleri inceleniyor', flush=True)
                measure_ipt(path, folder, follow)
        if before != sha(path):
            raise ValueError('Source changed')
        print('İşlem planı yazılıyor', flush=True)
        return write_plan(folder)
    finally:
        if batch is None:
            shutdown()


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path)
    cli.add_argument('--output', type=Path, help='New folder for a raw IPT')
    cli.add_argument('--catalog', type=Path,
                     default=Path(r'C:\Users\Public\Documents\Autodesk\Inventor 2017\Catalog'))
    cli.add_argument('--follow', help='Probe one named flange height')
    args = cli.parse_args()
    src = args.source.resolve(strict=True)
    if args.output:
        result = read_ipt(src, args.output.resolve(), args.catalog.resolve(),args.follow)
    else:
        result = write_plan(src)
    print(result['history']['sha256'], len(result['history']['features']))
