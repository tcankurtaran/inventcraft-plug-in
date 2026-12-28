"""Feature creation and transactions. Never replace native type entries."""
from dataclasses import dataclass, field
from math import isfinite
import json

from inventcraft.core import features as F, kernel as k, sheetmetal as sm
from inventcraft.core.naming import RefSet
from inventcraft.core.params import evaluate
from . import geometry as g
from .catalog import TASKS


def refs(shape, kind, items):
    out = RefSet()
    out.capture_from(shape, kind, items)
    if len(out) != len(items):
        raise ValueError('Aynı seçim birden çok kez kullanılamaz.')
    return out


def resolve(refset, shape):
    found,lost = refset.resolve_all(shape)
    if lost or len(found) != len(refset):
        raise F.FeatureError('Kayıp veya belirsiz sac referansı. Seçimi yenileyin.')
    return found


def positive(v, label):
    if not isfinite(v) or v <= 1e-7:
        raise ValueError(label + ' sıfırdan büyük olmalı.')
    return v


@dataclass
class PlusFeature(F.Feature):
    type_name: str = 'sheet_metal_plus.v1'
    name: str = 'Sac'
    icon: str = 'sm_face'
    kind: str = ''
    settings: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)
    refs: RefSet = field(default_factory=RefSet)
    anchors: dict = field(default_factory=dict)
    limits: RefSet = field(default_factory=RefSet)
    thickness: str = 'Thickness'

    def depends_on(self):
        return list(self.sources)

    def field_dict(self):
        return dict(kind=self.kind,settings=dict(self.settings),sources=list(self.sources),
                    refs=self.refs.to_list(),limits=self.limits.to_list(),anchors=self.anchors,thickness=self.thickness)

    def load_fields(self, data):
        self.kind = data['kind']
        self.settings = {**(defaults(self.kind) if self.kind in TASKS else {}),**data['settings']}
        if self.kind in ('flange_span','hem_span','contour_edge') and 'remnant' not in data['settings']:
            self.settings['remnant']='0'
        if self.kind=='contour_edge' and 'skin' not in data['settings']:
            self.settings['skin']='Önceki sürüm'
        self.sources = [int(i) for i in data['sources']]
        self.anchors = data.get('anchors',{})
        self.limits = RefSet.from_list(data.get('limits'))
        self.refs = RefSet.from_list(data.get('refs'))
        self.thickness = str(data.get('thickness','Thickness'))
        if self.kind in TASKS:
            self.icon = TASKS[self.kind].icon

    def summary(self):
        if self.kind=='contour_edge' and self.settings.get('operation','edge')!='edge':
            p=self.settings
            return f"{self.name} · {p['width']} · R {p['radius']} · {p['direction']}"
        if self.kind=='skin':
            return self.name+' · '+self.anchors['skin']['body']+' · #'+str(self.settings['sketch'])
        if self.kind=="round":
            return self.name+" · "+", ".join(f"{n} × R{r}" for n,r in self.settings["groups"])
        if self.kind=='ide':
            from .stamps import label
            p=self.settings
            if p.get('custom'):
                from .tools import dimensions
                return p['recipe']['file']+' · '+' × '.join([p['wide'],p['long']][:len(dimensions(p['recipe']))])+' mm · '+p['angle']+'°'
            if p.get('adapt') and p.get('variants'):
                return p['recipe']['file']+' · Sac kalınlığına bağlı · '+p['angle']+'°'
            return label(p['recipe'])+' · '+p['angle']+'°'
        label=self.name + ' · ' + ' / '.join(str(self.settings.get(key,'')) for key,_,_ in TASKS[self.kind].fields)
        table=self.settings.get('table')
        return label+' · '+table['name'] if table else label

    def build(self, ctx):
        t = positive(ctx.evaluate(self.thickness,self.name),'Kalınlık')
        def size(key, signed=False):
            v = ctx.evaluate(self.settings[key],self.name)
            if not isfinite(v):
                raise ValueError('Sonlu değer girin.')
            return v if signed else positive(v,key)
        if self.kind=='skin':
            from . import skin
            return skin.build(ctx,self)
        if self.kind in ('round','chamfer'):
            from . import corner_sets
            return corner_sets.apply(ctx,self,t,size)
        if self.kind=='join_face':
            from . import faces
            return faces.apply(ctx,self,t,size)
        if self.kind=='triple':
            from . import triple,anchors
            edges=anchors.resolve(ctx,self.refs,self.anchors.get('edges'),True)
            return triple.apply(ctx,self,t,edges,size)
        if self.kind=='pair':
            from . import corners
            from . import anchors
            return corners.apply(ctx,self,t,anchors.resolve(ctx,self.refs,self.anchors.get('edges'),True),size)
        if self.kind in ('rip_point','rip_face','normal_cut'):
            from . import cuts
            return cuts.apply(ctx,self,t,resolve(self.refs,ctx.shape),size)
        if self.kind=='ide':
            from . import stamps
            return stamps.apply(ctx,self,t,size)
        if self.kind in ('transition','roll','roll_rip','roll_flat'):
            from . import rolled
            return rolled.apply(ctx,self,t,size)
        if self.kind in ('bend','overlap','rip_corner'):
            from . import bridge
            return bridge.apply(ctx,self,t,resolve(self.refs,ctx.require_shape(self.name)),size)
        if self.kind=='contour_edge' and self.settings.get('operation','edge')!='edge':
            from .contour_shape import build
            return build(ctx,self,t,size)
        if self.kind in ('flange_span','hem_span','contour_edge','located_fold'):
            from . import edges,anchors
            chosen=anchors.resolve(ctx,self.refs,self.anchors.get('edges'),True) if len(self.refs) else []
            limits=anchors.resolve(ctx,self.limits,self.anchors.get('faces'),False) if len(self.limits) else []
            return edges.apply(ctx,self,t,chosen,size,limits)
        if self.kind in ('unfold','refold','across'):
            from . import forming
            return forming.apply(ctx,self,t,resolve(self.refs,ctx.shape) if len(self.refs) else [],size)
        if self.kind=='rip':
            body = ctx.require_shape(self.name)
            sketch = ctx.sketches.get(self.sources[0])
            if sketch is None:
                raise F.FeatureError('Yarık eskizi devre dışı.')
            tool = g.rip_tool(body,sketch,size('gap'),t,self.settings['side'],self.settings['extent'])
            before = k.volume(body)
            ctx.apply(tool,F.CUT,self.id,targets=self.solids)
            if k.volume(ctx.shape) >= before-1e-7:
                raise F.FeatureError('Yarık malzemeye değmiyor.')
            g.validate(ctx.shape,None)
            return
        raise F.FeatureError('Bilinmeyen sac işlemi ' + self.kind)


def defaults(task):
    return {key:(v[0] if isinstance(v,tuple) else v) for key,_,v in TASKS[task].fields}


def open_source(doc, optional=False):
    """Find the innermost remaining unfold, even after closing a nested one."""
    curves=doc._curves
    consumed=set()
    for entry in reversed(doc.features):
        if entry.suppressed or entry.type_name!=PlusFeature.type_name:
            continue
        if entry.kind=='refold':
            consumed.update(entry.sources)
        if entry.id in consumed or entry.kind not in ('unfold','refold','roll_flat'):
            continue
        if entry.kind=='refold':
            if not entry.settings.get('ids','').strip():
                continue
            if curves is None:
                # A worker sends the solids but not the remaining hinge IDs.
                from inventcraft.core import paramlink,modelparams
                from inventcraft.core.document import Document
                trial=Document()
                trial.stored=dict(doc.stored)
                trial.load_dict(json.loads(doc.snapshot()))
                paramlink.refresh(trial)
                modelparams.assign_names(trial)
                report=trial._rebuild_here()
                if not report.ok:
                    raise ValueError(report.message)
                curves=trial._curves
            if not curves.get(entry.id):
                continue
        return entry
    if not optional:
        raise ValueError('Önce Unfold veya Unroll kullanın.')


def make(doc, key, picks=(), sources=(), limits=(), **settings):
    task = TASKS[key]
    if doc.sheet_metal is None:
        raise ValueError('Önce Sheet Metal Defaults ile sac tanımlayın.')
    p = defaults(key)
    if key=='contour_edge':
        p.update(operation='edge' if picks else 'new',direction='positive',extension='perpendicular',
                 body='',table=None)
        if not picks:
            p.update(width='25 mm',span='Tam kenar',skin='İç')
    if key in ('unfold','across'):
        p['webs']=any(not f.suppressed and getattr(f,'kind',None)=='transition' and
                      f.settings.get('output')=='Abkant' for f in doc.features)
        p['work_shape']=True  # Older documents used the manufacturing blank for both.
    if key in ('pair','triple'):
        p['table']=None
    from .rules import seed
    seed(doc,key,p)
    if key in ('unfold','across','ide'):
        from .tables import document_table,owner
        parent=owner(doc)
        p['table']=None if parent else document_table(doc)
    if key=='ide':
        if 'variants' in settings:
            p['variants']=[]
        p['recipe']=settings.get('recipe')
        if not p['recipe']:
            raise ValueError('Doğrulanmış bir IDE aracı seçin.')
        from .tools import PARAMETERS,dimensions
        for code,(_,value) in zip(PARAMETERS,dimensions(p['recipe'])):
            p[code]=f'{value:.12g}'
    if key=='round' and 'groups' in settings:
        p['groups']=[]
    if set(settings)-set(p):
        raise ValueError('Geçersiz ayar.')
    p.update(settings)
    if key in ('unfold','across','ide') and parent and p.get('table'):
        if p['table']!=document_table(doc):
            raise ValueError('Tabloyu değiştirmek için önce köşe unsurunu düzenleyin.')
        p['table']=None  # inherit on every rebuild, including upstream edits
    for item,_,value in task.fields:
        if isinstance(value,tuple) and p[item] not in value:
            raise ValueError('Geçersiz seçenek.')
    t = doc.sheet_metal.thickness
    scope = doc.parameter_scope()
    if task.pick in ('sketch','face_profile','edge_sketch','face_sketch','faces_sketch') and (len(sources)!=1 or not isinstance(doc.feature(sources[0]),F.SketchFeature)):
        raise ValueError('Tek bir eskiz seçin.')
    if key=='transition' and (len(set(sources))!=2 or len(sources)!=2 or
            not all(isinstance(doc.feature(i),F.SketchFeature) for i in sources)):
        raise ValueError('İki farklı profil seçin.')
    if key=='contour_edge':
        from .contour_shape import verify
        verify(doc,p,picks,limits)
    if key=='new_sheet':
        if not k.sketch_faces(doc.feature(sources[0]).sketch):
            raise ValueError('Kapalı profil seçin.')
        return F.ExtrudeFeature(name=task.title,sketch_id=sources[0],operation=F.NEW_BODY,
                                distance=t,reversed=p['reverse'])
    if key=='cut':
        if doc.shape is None:
            raise ValueError('Kesilecek katı yok.')
        sketch = doc.feature(sources[0]).sketch
        if not k.sketch_faces(sketch):
            raise ValueError('Kapalı profil seçin.')
        extent={'Kalınlık':'distance','Mesafe':'distance','Tümünden':'through_all',
                'Sonrakine':'to_next','Yüze kadar':'to_plane','İki yüz arası':'from_to',
                'Simetrik':'symmetric','İki yön':'asymmetric'}[p['mode']]
        cut=F.ExtrudeFeature(name=task.title,sketch_id=sources[0],operation=F.CUT,
                             distance=t if p['mode']=='Kalınlık' else p['distance'],
                             distance2=p['second'],extent=extent,reversed=p['reverse'])
        if extent in ('from_to','to_plane'):
            count=2 if extent=='from_to' else 1
            if len(picks)!=count:
                raise ValueError('Seçmeniz gereken sınır yüzü sayısı '+str(count))
            if count==2:
                if not g.plane(picks[0]) or picks[0].IsSame(picks[1]):
                    raise ValueError('İlk yüz düz olmalı. İki farklı yüz seçin.')
                cut.from_ref=refs(doc.shape,'face',[picks[0]])
            cut.to_ref=refs(doc.shape,'face',[picks[-1]])
            cut.extend_face=p['extend']
        return cut
    if key in ('round','chamfer'):
        g.corner(doc.shape,picks,positive(evaluate(t,scope),'Kalınlık'))
        if (key=='round' and 'groups' in p) or (key=='chamfer' and limits):
            from . import corner_sets
            return corner_sets.make(doc,key,picks,p,limits)
        captured = refs(doc.shape,'edge',picks)
        if key=='round':
            return F.FilletFeature(name=task.title,radius=p['radius'],refs=captured)
        if p['mode']=='Uzaklık ve açı' and not 0<evaluate(p['angle'],scope)<90:
            raise ValueError('Pah açısı 0 ile 90 derece arasında olmalı.')
        return F.ChamferFeature(name=task.title,refs=captured,distance=p['distance'],flip=p['flip'],
                                distance2=p['second'] if p['mode']=='İki uzaklık' else '',
                                angle=p['angle'] if p['mode']=='Uzaklık ve açı' else '')
    if key=='aside':
        if len(picks)!=1 or not g.plane(picks[0]):
            raise ValueError('Tek düz sac yüzü seçin.')
        return refs(doc.shape,'face',picks)
    item = PlusFeature(kind=key,name=task.title,settings=p,sources=list(sources),thickness=t,icon=task.icon)
    if key=='contour_edge' and p['operation']!='edge':
        return item
    if key=='ide':
        from .stamps import bind
        bind(item,doc.feature(sources[0]))
    if key=='join_face':
        from . import faces,anchors
        sketch=doc.feature(sources[0]).sketch
        solid=faces.profile(sketch,evaluate(t,scope),p['reverse'])
        edge,key_id=faces.select(doc.shape,sketch,solid,picks,evaluate(t,scope))
        item.anchors=dict(edges=anchors.capture(doc.bodies,[edge],True),line=key_id)
        item.refs=refs(doc.shape,'edge',[edge])
    if key in ('flange_span','hem_span','contour_edge','triple','pair'):
        from . import anchors
        item.anchors=dict(edges=anchors.capture(doc.bodies,picks,True),
                          faces=anchors.capture(doc.bodies,limits,False))
        item.limits=refs(doc.shape,'face',limits)
    if key=='across':
        sketch=doc.feature(sources[0]).sketch
        origin,normal=sketch.plane.origin,sketch.plane.normal
        matches=[f for f in k.faces(doc.shape) if g.plane(f)
                 and abs(g.dot(k.face_normal(f),normal))>0.999999
                 and abs(g.dot(g.sub(k.shape_centre(f),origin),normal))<1e-5]
        if not matches:
            raise ValueError('Eskiz mevcut bir düz sac yüzünde olmalı.')
        item.refs=refs(doc.shape,'face',[max(matches,key=k.face_area)])
    if key in ('roll_rip','roll_flat'):
        source=next((x for x in reversed(doc.features) if not x.suppressed and x.type_name!='sketch'),None)
        if not source or source.type_name!=item.type_name or source.kind not in ('roll','transition','roll_rip'):
            raise ValueError('İşlemi açık veya kapalı rulo unsurunun hemen ardından uygulayın.')
        item.sources=[source.id]
    if key=='refold':
        item.sources=[open_source(doc).id]
    if key=='unfold' and doc.sheet_metal.base and not any(g.plane(p) for p in picks):
        picks=resolve(RefSet.from_list(doc.sheet_metal.base),doc.shape)+list(picks)
    if task.pick in ('edges','edge_sketch','face','faces','optional_faces','face_sketch','faces_sketch'):
        item.refs=refs(doc.shape,'edge' if task.pick.startswith('edge') else 'face',picks)
    return item


def commit(doc, item, editing=0):
    if doc.rollback_index is not None:
        raise ValueError('Önce parça sonu işaretini en alta taşıyın.')
    before = doc.snapshot()
    changed = doc.modified
    undo,redo,settled = list(doc._undo),list(doc._redo),getattr(doc,"_settled",None)
    original_volume = k.volume(doc.shape) if doc.shape is not None else 0
    doc.push_undo()
    try:
        if isinstance(item,RefSet):
            doc.sheet_metal.base=item.to_list()
            doc.modified=True
        elif editing:
            old = doc.feature(editing)
            if not old or old.type_name != item.type_name or old.suppressed:
                raise ValueError('Düzenlenecek etkin bir sac işlemi seçin.')
            item.id,item.name=old.id,old.name
            doc.features[doc.features.index(old)]=item
            doc.modified=True
        else:
            doc.add_feature(item)
        report = doc.rebuild()
        if not report.ok:
            raise ValueError(report.message)
        g.validate(doc.shape,None)
        if (not editing and getattr(item,'kind',None)=='transition' and
                not doc.sheet_metal.base and len(doc.bodies)==1 and
                len(k.faces(doc.shape))==6 and all(g.plane(f) for f in k.faces(doc.shape))):
            # A narrow single-facet blank can have an end wall larger than the
            # actual sheet skin. Identify the two skins by the thickness.
            t=evaluate(item.thickness,doc.parameter_scope())
            volume=g.precise_volume(doc.shape)
            skins=[f for f in k.faces(doc.shape) if abs(k.face_area(f)*t-volume)<1e-5]
            if len(skins)==2 and not any(f.IsSame(sm.base_face(doc.shape)) for f in skins):
                doc.sheet_metal.base=refs(doc.shape,'face',[skins[0]]).to_list()
                sm.flat_pattern(doc)
        if isinstance(item,RefSet):
            flat=sm.flat_pattern(doc)
            if flat.left_out:
                raise ValueError(', '.join(flat.left_out))
        if not editing and isinstance(item,F.ExtrudeFeature) and item.operation==F.CUT:
            if k.volume(doc.shape)>=original_volume-1e-7:
                raise ValueError('Kesim malzemeye değmedi. Yönü değiştirin.')
        doc.note_change()
        return item
    except Exception:
        doc.load_dict(json.loads(before))
        doc.rebuild()
        doc._undo[:],doc._redo[:],doc._settled=undo,redo,settled
        doc.modified=changed
        raise
