"""Capture per-face authors as the tree grows and rematch them after fast loads."""
from collections import defaultdict
from inventcraft.core import kernel as k, sheetmetal as sm
from inventcraft.core.document import Document
from inventcraft.core.features import FEATURE_TYPES
from .ipt_history import box


def eligible(doc):
    return (getattr(getattr(doc,'sheet_metal',None),'_ipt_model',False)
            and 'ipt_solid_tool' in FEATURE_TYPES)


def signature(face):
    return (int(sm._kind(face)), *(round(v,5) for v in box(face)),round(k.face_area(face),4))


def groups(doc):
    aliases={}
    previous=None
    for f in doc.features:
        if (previous is not None and f.type_name==previous.type_name=='ipt_solid_tool'
                and f.name==previous.name+' +' and f.operation=='join' and previous.operation=='cut'
                and f.source_kind==previous.source_kind):
            aliases[f.id]=previous.id
        previous=f
    return aliases


class Trace:
    def __init__(self):
        self.previous={}

    def step(self, shape, fid):
        if shape is None:
            return
        current={}
        pending=[]
        old=defaultdict(list)
        known={hash(f):(f,i) for f,i in self.previous.items()}
        for face in k.faces(shape):
            match=known.get(hash(face))
            if match and match[0].IsSame(face):
                current[face]=match[1]
                known.pop(hash(face))
            else:
                pending.append(face)
        for face,owner in known.values():
            old[sm._kind(face)].append((face,owner))
        for face in pending:
            # Trimming a sheet shouldn't assign the entire surrounding panel
            # to the new hole. Only inherit an unambiguous supporting surface.
            owner=fid
            candidates=old[sm._kind(face)]
            if candidates:
                p=k.point_on_face(face)
                if p is not None:
                    matches=set()
                    for earlier,prior in candidates:
                        bb=k.bounding_box(earlier)
                        if all(bb[i]-1e-5<=p[i]<=bb[i+3]+1e-5 for i in range(3)) and k.distance_to_point(earlier,p)<1e-6:
                            matches.add(prior)
                    if len(matches)==1:
                        owner=matches.pop()
            current[face]=owner
        self.previous=current

    def save(self, doc):
        if self.previous:
            if doc._built:
                # A later Boolean can merge a cut's end cap with a neighbour.
                # Recover surviving boundaries using the host's actual tools.
                existing=set(self.previous.values())
                missing=[f.id for f in doc.features if f.type_name!='sketch'
                         and not f.suppressed and f.id not in existing]
                if missing:
                    by_hash={hash(f):f for f in self.previous}
                    for fid in missing:
                        for face in Document._ipt_default_lookup[0](doc,fid):
                            held=by_hash.get(hash(face))
                            if held is not None and held.IsSame(face):
                                prior=self.previous[held]
                                if sum(i==prior for i in self.previous.values())>1:
                                    self.previous[held]=fid
            doc.sheet_metal._ipt_faces=[[fid,*signature(face)] for face,fid in self.previous.items()]


def rematch(doc):
    shape=doc.shape
    if shape is None:
        return {},{}
    cached=getattr(doc,'_ipt_lit',None)
    if cached and cached[0] is shape and cached[1] is doc._built:
        return cached[2:]
    aliases=groups(doc)
    allowed={f.id for f in doc.features if not f.suppressed}
    trace=Trace()
    live=[f for f in doc.features if not f.suppressed and f.type_name!='sketch']
    if live and all(doc._built.get(f.id) for f in live):
        for f in live:
            bodies=doc._built[f.id][0][1].bodies
            if len(bodies)==1:
                trace.step(bodies[0][1],f.id)
    if trace.previous:
        trace.save(doc)
    keys=defaultdict(set)
    for row in getattr(doc.sheet_metal,'_ipt_faces',[]):
        if isinstance(row,list) and len(row)==9 and row[0] in allowed:
            keys[tuple(row[1:])].add(row[0])
    found=defaultdict(list)
    reverse={}
    for face in k.faces(shape):
        fid=trace.previous.get(face)
        if fid is None:
            possible=keys.get(signature(face))
            if possible and len(possible)==1:
                fid=next(iter(possible))
        if fid is not None:
            fid=aliases.get(fid,fid)
            found[fid].append(face)
            reverse.setdefault(hash(face),[]).append((face,fid))
    if not found and not keys and not doc._built and live and not getattr(doc,'_ipt_probe',False):
        # Older bridge documents do not contain the index. Replay once on a
        # private document without using any cached final shape.
        from inventcraft.core.features import CodeFeature
        if not any(isinstance(f,CodeFeature) for f in doc.features):
            private=Document()
            private.load_dict(doc.to_dict())
            private._ipt_probe=True
            for f in private.features:
                if f.type_name=='sketch' or f.suppressed:
                    continue
                private.rollback_index=private.index_of(f.id)+1
                if not private.rebuild().ok:
                    break
                trace.step(private.shape,f.id)
            else:
                if trace.previous:
                    trace.save(doc)
                    return rematch(doc)
    doc._ipt_lit=(shape,doc._built,found,reverse)
    return found,reverse


def install():
    if not hasattr(Document,'_ipt_default_lookup'):
        Document._ipt_default_lookup=(Document.feature_faces,Document.feature_owning)
    original,owner=Document._ipt_default_lookup
    def faces(doc,feature_id):
        if not eligible(doc):
            return original(doc,feature_id)
        by_id,_=rematch(doc)
        if not by_id:
            return original(doc,feature_id)
        return list(by_id.get(groups(doc).get(feature_id,feature_id),[]))
    def owning(doc,face):
        if not eligible(doc) or face is None:
            return owner(doc,face)
        _,reverse=rematch(doc)
        if not reverse:
            return owner(doc,face)
        return next((fid for held,fid in reverse.get(hash(face),[]) if held.IsSame(face)),None)
    Document.feature_faces=faces
    Document.feature_owning=owning
    import sys
    if not hasattr(sys.modules.get('inventcraft.ui.main_window'),'MainWindow'):
        return
    from inventcraft.ui.main_window import MainWindow
    from inventcraft.ui.browser import ModelBrowser,ROLE_ID,ROLE_KIND
    if not hasattr(MainWindow,'_ipt_default_draw'):
        MainWindow._ipt_default_draw=MainWindow._draw_tree_item
        ModelBrowser._ipt_default_refresh=ModelBrowser.refresh
    def refresh(tree):
        ret=tree._ipt_default_refresh()
        doc=getattr(tree,'_doc',None)
        if eligible(doc):
            aliases=groups(doc)
            if aliases:
                for item in tree._iter_items():
                    if item.data(0,ROLE_KIND)=='feature' and item.data(0,ROLE_ID) in aliases:
                        item.setHidden(True)
        return ret
    def draw(win,kind,key):
        doc=win.document
        if kind=='feature' and eligible(doc) and str(key).isdigit():
            f=doc.feature(int(key))
            if f and f.type_name not in ('sketch','work_plane'):
                picked=doc.feature_faces(f.id)
                if picked:
                    view=win.viewport
                    with view.collecting() as drawn:
                        tint=view.draw_tint(k.compound(picked),'#ff252e',preview=False)
                        tint.SetInfiniteState(False)
                        tint.SetDisplayMode(1)
                        tint.Attributes().SetFaceBoundaryDraw(True)
                        view.context.SetTransparency(tint,0.12,False)
                        view.context.Redisplay(tint,False)
                        edges=[e for face in picked for e in k.edges(face)]
                        if edges:
                            wire=view.draw_tint(k.compound(edges),'#ff2028',preview=False)
                            wire.SetWidth(2.5)
                            view.context.Redisplay(wire,False)
                    return drawn
                sid=getattr(f,'sketch_id',None)
                if sid is not None and doc.index_of(sid)>=0:
                    sketch=doc.feature(sid)
                    if getattr(sketch,'sketch',None) is not None:
                        with win.viewport.collecting() as drawn:
                            win.editor.draw_reference(sketch.sketch,doc.units or 'mm',colour='#ed8a1a')
                        return drawn
        return win._ipt_default_draw(kind,key)
    ModelBrowser.refresh=refresh
    MainWindow._draw_tree_item=draw
