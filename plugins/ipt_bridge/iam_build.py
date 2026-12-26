"""Write linked native documents and independently traverse their saved placements."""
from pathlib import Path
from collections import Counter
import json, math, tempfile, shutil
import numpy as np
from inventcraft.core import kernel, fileio, fileformat
from inventcraft.core.assembly import AssemblyDocument
from inventcraft.core.constraints3d import Placement
from inventcraft.core.document import Document
from inventcraft.core.features import StoredBodyFeature, brep_bytes
from .ipt_history import volume, compare
from .progress067 import report, output
from .ipt_engine import sha

TAG='Inventor.IAM'
FLAGS=('grounded','visible','suppressed')


def matrix(values):
    a=np.eye(4)
    a[:3,:]=np.asarray(values).reshape((3,4))
    if not np.isfinite(a).all():
        raise ValueError('Geçersiz konum')
    return a


def place(values):
    from OCP.gp import gp_Trsf
    a=matrix(values)
    t=gp_Trsf()
    t.SetValues(*values)
    v=t.GetRotation()
    axis=np.array([v.X(),v.Y(),v.Z()])
    length=np.linalg.norm(axis)
    rotation=axis*(2*math.atan2(length,v.W())/length) if length>1e-14 else axis*0
    p=Placement(a[:3,3].tolist(),rotation.tolist())
    if np.max(np.abs(p.matrix()-a[:3,:3]))>1e-7:
        raise ValueError('Rijit olmayan veya ters yönlü yerleşim')
    return p


def paths_for(folder,g):
    paths={}
    seen=set()
    for k,n in g['nodes'].items():
        suffix='.icasm' if n['assembly'] else '.icpart'
        stem=Path(n['name']).stem
        for ch in '<>:"/\\|?*':
            stem=stem.replace(ch,'_')
        stem=stem.strip(' .')[:76] or 'Component'
        base=folder if k==g['root'] else folder/'Components'
        p=base/(stem+suffix)
        while str(p).casefold() in seen or p.is_reserved():
            stem='_'+k+'_'+stem
            p=base/(stem+suffix)
        seen.add(str(p).casefold())
        paths[k]=p
    return paths


def stored_part(path,n,shape):
    doc=Document()
    doc.properties[TAG]=json.dumps(dict(features=n['features'],source=n['name']),ensure_ascii=False)
    doc.stored['body0001']=brep_bytes(shape)
    doc.add_feature(StoredBodyFeature(name='Inventor · '+n['name'],key='body0001'))
    if not doc.rebuild().ok:
        raise ValueError(n['name']+' katı oluşturulamadı')
    doc.save(str(path))


def use_history(n,shape,path):
    if n.get('embedded') or not n.get('path'):
        return False
    from .cache06 import reuse
    from .plugin import preflight
    source=Path(n['path'])
    try:
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            hit=reuse(source,Path(tmp)/'match',preflight)
            if hit:
                model,result=hit
                doc=Document.load(str(model))
                if (result['sha256']==n['sha'] and result['status'] in ('native','hybrid')
                        and doc.last_report.ok and len(kernel.solids(doc.shape))==len(kernel.solids(shape))
                        and sum(compare(shape,doc.shape))<=1e-4):
                    shutil.copyfile(model,path)
                    return True
    except Exception as exc:
        output('Katı yedeğine geçiliyor',n['name'],exc)
    return False


def close_shell(shape):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.BRep import BRep_Tool
    from OCP.TopoDS import TopoDS
    from OCP.ShapeFix import ShapeFix_Solid
    from OCP.TopAbs import TopAbs_SHELL
    for tol in (.0001,.001,.01,.025,.05):
        sew=BRepBuilderAPI_Sewing(tol)
        sew.Add(shape)
        sew.Perform()
        sewed=sew.SewedShape()
        shells=kernel.explore(sewed,TopAbs_SHELL)
        if len(shells)!=1 or sew.NbFreeEdges() or not BRep_Tool.IsClosed_s(shells[0]):
            continue
        solid=ShapeFix_Solid().SolidFromShell(TopoDS.Shell_s(shells[0]))
        if kernel.is_valid(solid) and len(kernel.faces(solid))==len(kernel.faces(shape)):
            return solid,tol
    raise ValueError('Açık kabuk')


def merge_split(folder,n):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    for axis in range(3):
        files=[folder/f'{axis}_{i}.step' for i in (0,1)]
        if not all(p.is_file() for p in files):
            continue
        a,b=[fileio.read_step(str(p)) for p in files]
        op=BRepAlgoAPI_Fuse(a,b)
        if op.IsDone():
            result=op.Shape()
            if kernel.is_valid(result) and len(kernel.solids(result))==1:
                return result
    raise ValueError('Yarım katılar birleştirilemedi '+n['name'])


def write_part(source,k,path,n,retry=None):
    from OCP.TopAbs import TopAbs_SHELL
    shape=fileio.read_step(str(source/(k+'.step')))
    repaired=None
    if not kernel.solids(shape) and n['solids']==1:
        shape,repaired=close_shell(shape)
    if not kernel.is_valid(shape) or not kernel.solids(shape):
        raise ValueError(n['name']+' geçersiz geometri')
    count=len(kernel.solids(shape))
    solids=kernel.solids(shape)
    v=sum(volume(s) for s in solids)
    if len(kernel.faces(shape))>sum(len(kernel.faces(s)) for s in solids):
        shape=kernel.compound(solids)
    shells=len(kernel.explore(shape,TopAbs_SHELL))
    gap=abs(v-n['volume'])
    review=False
    if gap>max(.005,abs(n['volume'])*1e-4) and n['solids']==1 and n.get('path'):
        folder=source/('retry'+k)
        if retry:
            retry(Path(n['path']),folder,n['sha'])
        alt=merge_split(folder,n)
        new=volume(alt)
        if abs(new-n['volume'])<gap:
            shape=alt
            count=1
            shells=len(kernel.explore(shape,TopAbs_SHELL))
            v=new
            gap=abs(new-n['volume'])
            review=True
    if (count<n['solids'] or shells<n.get('shells',0)
            or gap>max(.005,abs(n['volume'])*(2e-4 if review else 1e-4))):
        raise ValueError(f"{n['name']} katı {count}/{n['solids']}, kabuk {shells}/{n.get('shells')}, hacim {v}/{n['volume']}")
    history=use_history(n,shape,path)
    if not history:
        stored_part(path,n,shape)
    doc=Document.load(str(path))
    if not doc.last_report.ok or len(kernel.solids(doc.shape))!=count:
        raise ValueError(n['name']+' yeniden yüklenemedi')
    return dict(history=history,solids=count,shells=shells,volume=v,volume_gap=gap,
                split=review,sewing_mm=repaired,review=review or bool(repaired))


def audit(g,paths,parts,geometry=True):
    docs={}
    totals=Counter()
    world={}
    errors=[]
    def walk(k,prefix,parent,active=True,shown=True):
        n=g['nodes'][k]
        if not n['assembly']:
            totals['leaves']+=1
            if active:
                world[prefix]=parent
            if shown and active:
                totals['shown_solids']+=parts[k]['solids']
            return
        if k not in docs:
            docs[k]=AssemblyDocument.load(str(paths[k]))
        doc=docs[k]
        if len(doc.occurrences)!=n['count'] or len(n['occ'])!=n['count']:
            raise ValueError(n['name']+' eksik satır')
        for ref,occ in zip(n['occ'],doc.occurrences):
            child=ref['id']
            if (ref['name']!=occ.name or any(ref[f]!=getattr(occ,f) for f in FLAGS)
                    or not doc.component_path(occ) or Path(doc.component_path(occ)).resolve()!=paths[child].resolve()
                    or Path(occ.ref.path).is_absolute()):
                raise ValueError('Bağlantı veya durum farklı '+ref['name'])
            a=np.eye(4)
            a[:3,:3]=occ.placement.matrix()
            a[:3,3]=occ.placement.position
            if np.max(np.abs(a-matrix(ref['matrix'])))>1e-7:
                raise ValueError('Konum farklı '+ref['name'])
            totals['rows']+=1
            totals['suppressed']+=int(occ.suppressed)
            totals['hidden']+=int(not occ.visible)
            walk(child,prefix+(occ.name,),parent@a,active and not occ.suppressed,shown and occ.visible)
    root=g['root']
    walk(root,(),np.eye(4))
    n=g['nodes'][root]
    if 'world' in n:
        check={tuple(x['path']):matrix(x['matrix']) for x in n['world']}
        if check.keys()!=world.keys() or len(world)!=n['leaves']:
            raise ValueError('Kaynak ve hedef parça yolları farklı '+str(list(check.keys()^world.keys())[:2]))
        for key,t in check.items():
            a=world[key]
            errors.append((float(np.max(np.abs(t[:3,3]-a[:3,3]))),float(np.max(np.abs(t[:3,:3]-a[:3,:3])))))
        if any(mm>1e-4 or rot>1e-7 for mm,rot in errors):
            raise ValueError('Dünya koordinatları değişti '+str(max(errors)))
    totals['active']=len(world)
    if geometry:
        doc=docs[root]
        status=doc.rebuild()
        if not status.ok or status.missing or status.errors or doc.shape is None:
            raise ValueError(str(status.errors or status.message)[:1200])
        final=len(kernel.solids(doc.shape))
        if final!=totals['shown_solids']:
            raise ValueError(f"Katı sayısı {final}/{totals['shown_solids']}")
    return dict(totals,assemblies=len(docs),parts=len(parts),max_mm=max((v[0] for v in errors),default=None),
                max_rotation_error=max((v[1] for v in errors),default=None))


def build(source,folder,retry=None):
    g=json.loads((source/'graph.json').read_text(encoding='utf8'))
    nodes=g['nodes']
    if g['issues']:
        raise ValueError(str(g['issues'][:2]))
    (folder/'Components').mkdir(parents=True)
    paths=paths_for(folder,g)
    parts={}
    count=sum(not n['assembly'] for n in nodes.values())
    fails=[]
    for k,n in nodes.items():
        if not n['assembly']:
            report(f"Parçalar {len(parts)+1}/{count} · {n['name']}")
            try:
                parts[k]=write_part(source,k,paths[k],n,retry)
            except Exception as exc:
                output('FAIL',k,n['name'],exc,flush=True)
                fails.append(n['name']+' '+str(exc))
    if fails:
        raise ValueError(str(fails[:5]))
    report('Montaj ağacı ve yerleşimler yazılıyor')
    for k,n in nodes.items():
        if n['assembly']:
            doc=AssemblyDocument()
            doc.properties[TAG]=json.dumps(dict(source=n['name'],constraints=n['constraints'],features=n['features']),ensure_ascii=False)
            for row in n['occ']:
                occ=doc.place(str(paths[row['id']]),row['name'])
                occ.name=row['name']
                for f in FLAGS:
                    setattr(occ,f,row[f])
                occ.placement=place(row['matrix'])
            doc.save(str(paths[k]))
    report('Kaydedilen montajın bütün bağlantıları ve konumları karşılaştırılıyor')
    summary=audit(g,paths,parts)
    summary.update(review=[nodes[k]['name'] for k,p in parts.items() if p.get('review')],
                   constraints=sum(len(n['constraints']) for n in nodes.values()),
                   history_parts=sum(p['history'] for p in parts.values()),
                   constraint_mode='reference',components=parts,
                   assembly_features=sum(len(n['features']) for n in nodes.values() if n['assembly']))
    for k,n in nodes.items():
        n.pop('path',None)
        n['output']=paths[k].relative_to(folder).as_posix()
    (folder/'assembly.json').write_text(json.dumps(g,ensure_ascii=False,indent=1),encoding='utf8')
    (folder/'report.json').write_text(json.dumps(summary,indent=1),encoding='utf8')
    return paths[g['root']],summary
