"""Expose independent child inputs on the parent while preserving local expressions."""
import os
import re
from inventcraft.core import paramlink, kernel
from inventcraft.core.document import Document
from inventcraft_plugin_ipt_bridge.ipt_history import compare


def connect(model, assembly, paths):
    links = {}
    pending = []
    for path in sorted(paths):
        part = Document.load(str(path))
        if paramlink.mirrored(part):
            continue  # follows its source, never give it a second driver
        for p in part.params:
            if not p.name.startswith('IC_') or p.link_file or re.search(r'\bIC_\w+',p.expression):
                continue
            label = 'P'+re.sub('[^A-Za-z0-9_]', '_',path.stem)+'_'+p.name[3:]
            if p.name in assembly.params.names() and not p.name[3:].startswith(('d','iFeature')):
                shared = assembly.params[p.name]
                if shared.unit==p.unit and abs(shared.value-p.value)<1e-7:
                    label = p.name
            if label!=p.name:
                if label in assembly.params.names():
                    raise ValueError('Parametre adı çakıştı '+label)
                assembly.params.add(label,format(p.value,'.14g'),unit=p.unit,
                                    comment=path.stem+' / '+p.name)
            p.link_file = os.path.relpath(model,path.parent).replace(os.sep,'/')
            p.link_name = label
            links.setdefault(path.name,{})[p.name] = label
        if path.name in links:
            pending.append((path,part))
    assembly.save(str(model))
    for path,part in pending:
        before = part.shape
        paramlink.refresh(part)
        if any(p.link_error for p in paramlink.linked(part)):
            raise ValueError('Montaj bağı okunamadı '+path.name)
        part.save(str(path))
        check = Document.load(str(path))
        if (not check.last_report.ok or check.last_report.warnings or not kernel.is_valid(check.shape)
                or sum(compare(check.shape,before))>1e-4
                or any(p.link_error for p in paramlink.linked(check))):
            raise ValueError('Bağlı bileşen değişti '+path.name)
    return links
