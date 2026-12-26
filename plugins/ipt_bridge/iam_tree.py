"""Present nested native references, with Inventor history explicitly read-only."""
from pathlib import Path
import json
from .iam_build import TAG


def install():
    import sys
    if 'inventcraft.ui.assembly_browser' not in sys.modules:
        return
    from inventcraft.ui.assembly_browser import AssemblyBrowser as Tree, ROLE_KIND, icons
    from inventcraft.core.assembly import AssemblyDocument
    from inventcraft.core import fileformat
    from PySide6.QtWidgets import QTreeWidgetItem
    from PySide6.QtCore import Qt
    PATH=Qt.UserRole+78
    if not hasattr(Tree,'_iam_original'):
        Tree._iam_original=(Tree._refresh,Tree._double_clicked)
    before,double=Tree._iam_original

    def add(parent,name,kind,icon,path=None):
        item=QTreeWidgetItem(parent,[name])
        item.setData(0,ROLE_KIND,kind)
        item.setIcon(0,icons.icon(icon,16))
        if path:
            item.setData(0,PATH,str(path))
            item.setToolTip(0,'Çift tıklayarak aç · '+path.name)
        return item

    def info(parent,meta):
        for field,title in [('constraints','Inventor ilişkileri'),('features','Inventor unsurları')]:
            entries=meta.get(field,[])
            if not entries:
                continue
            group=add(parent,f'{title} · {len(entries)} (referans)','iam_group','folder')
            for item in entries:
                text=item['name']+(' (bastırılmış)' if item.get('suppressed') else '')
                row=add(group,text,'iam_reference','constraint' if field=='constraints' else 'doc_part')
                tip=[str(item[k]) for k in ('OccurrenceOne','OccurrenceTwo','Offset','Distance','Angle') if k in item]
                row.setToolTip(0,'Kaynak kaydı · salt okunur\n'+' · '.join(tip))

    def refresh(tree):
        before(tree)
        doc=tree._doc
        if not doc or not doc.path or TAG not in doc.properties:
            return
        folder=Path(doc.path).resolve().parent
        docs={}
        def descend(parent,model,trail):
            for occ in model.occurrences:
                if model is doc:
                    if occ.id not in tree._rows:
                        continue
                    item=tree._rows[occ.id][0]
                else:
                    tags=[s for test,s in [(occ.suppressed,'bastırılmış'),(not occ.visible,'gizli')] if test]
                    item=add(parent,occ.label+(' ('+', '.join(tags)+')' if tags else ''),
                             'iam_member',occ.icon)
                filename=model.component_path(occ)
                if not filename:
                    continue
                path=Path(filename).resolve()
                if (not path.is_relative_to(folder) or path in trail or len(trail)>40
                        or path.suffix.lower() not in ('.icpart','.icasm')):
                    continue
                if model is not doc:
                    item.setData(0,PATH,str(path))
                    item.setToolTip(0,'Çift tıklayarak aç · '+path.name)
                if path not in docs:
                    if path.suffix.lower()=='.icasm':
                        sub=AssemblyDocument.load(str(path))
                        docs[path]=(sub,json.loads(sub.properties.get(TAG,'{}')))
                    else:
                        data=fileformat.read(str(path)).geometry
                        docs[path]=(None,json.loads(data.get('properties',{}).get(TAG,'{}')))
                sub,meta=docs[path]
                if sub:
                    descend(item,sub,trail|{path})
                info(item,meta)
        try:
            root=tree.topLevelItem(0)
            descend(root,doc,{Path(doc.path).resolve()})
            info(root,json.loads(doc.properties[TAG]))
        except Exception as exc:
            add(tree.topLevelItem(0),'IAM ağacı yüklenemedi · '+str(exc),'iam_error','doc_assembly')

    def _double_clicked(tree,item,col):
        if item.data(0,ROLE_KIND)=='iam_member':
            filename=item.data(0,PATH)
            if filename and hasattr(tree.window(),'open_path'):
                tree.window().open_path(filename)
            return
        return double(tree,item,col)

    Tree._refresh=refresh
    Tree._double_clicked=_double_clicked
