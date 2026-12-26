"""Publish native, movable derived parts. Never edit the IPT parent."""
from pathlib import Path
import os
from inventor_data import ordered
from ipt_engine import sha
from inventcraft.core import kernel, paramlink
from inventcraft.core.document import Document
from inventcraft.core.features import ImportFeature, MoveFeature
from inventcraft_plugin_ipt_bridge.ipt_history import compare


def follow(target, parent, original):
    # ImportFeature reflects in YZ. A half turn round Y changes that into an XY reflection.
    parent = parent.resolve(strict=True)
    d = Document()
    d.path = str(target.resolve())
    d.properties.update(original.properties)
    d.material = original.material
    relative = os.path.relpath(parent,target.parent).replace(os.sep,'/')
    if parent==target.resolve() or target.resolve() in map(Path,paramlink.chain(str(parent))):
        raise ValueError('Döngülü parça bağı')
    names = [k for k in original.params.names() if k.startswith('IC_')]
    paramlink.link(d,str(parent),names)
    # In 0.6.7 an import's saved result is keyed by its direct file stat
    # and the parameter names read in its fields. An assembly can change
    # a linked dimension without touching that file. Reference each driver
    # in the NaN guard so different parent states never share a cached body.
    guard=' or '.join(f'{key}!={key}' for key in names)
    if len(guard)>200:
        # A named expression still exposes its evaluated value to the host.
        # Use the original path for large sets without assembly dependencies.
        guard=''
    d.add_feature(ImportFeature(name=parent.stem+' · kaynak ayna',mirror_of=relative,
                                suppress_if=guard,path=relative))
    d.add_feature(MoveFeature(name='XY aynası',ry='180'))
    report = d.rebuild()
    if not report.ok or report.warnings or sum(compare(d.shape,original.shape))>1e-4:
        raise ValueError(('Ayna kaynağı doğrulanamadı',report.errors,report.warnings))
    d.save(str(target))
    check = Document.load(str(target))
    if (not check.last_report.ok or not kernel.is_valid(check.shape) or
            sum(compare(check.shape,original.shape))>1e-4 or
            Path(paramlink.resolved(check,check.features[0].mirror_of)).resolve()!=parent):
        raise ValueError('Ayna yeniden açılamadı')
    return relative


def publish(model, plan, verified, offline=False):
    import editable
    ref = plan['parent']
    path = Path(ref['path'])
    if not offline and sha(path)!=ref['sha']:
        raise ValueError('Ayna kaynağı değişti')
    if ref['sha'] in verified:
        parent, signature = verified[ref['sha']]
        if sha(parent)!=signature:
            raise ValueError('Yayımlanmış ana parça değişti')
    else:
        parent = model.parent/'Kaynak'/(path.stem+'.icpart')
        parent.parent.mkdir()
        editable.build(dict(plan,parent=None)).save(str(parent))
    return follow(model,parent,Document.load(str(model)))
