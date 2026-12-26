"""An explicit oriented support for a face sketch on a sheet body.

The two skins of a thin part may have identical planar fingerprints in the
host. Re-resolve on the original body and require the original outward normal.
The sketch itself remains an ordinary, editable InventCraft sketch.
"""
import json,math
from inventcraft.core import kernel as k, features as F
from inventcraft.core.document import Document
from . import anchors,engine as E,geometry as g


def key(item):
    return 'SacYuzu_'+str(item.id)


def other_wall(shape,face,t):
    n=k.face_normal(face)
    z=g.dot(k.shape_centre(face),n)
    return [b for b in k.faces(shape) if g.plane(b) and g.dot(k.face_normal(b),n)<-.9999999
            and abs(z-g.dot(k.shape_centre(b),n)-t)<1.e-6]


def resolve(ctx,item):
    mark=item.anchors['skin']
    owner=next((b for b in ctx.bodies if b.name==mark['body']),None)
    if owner is None or owner.shape is None:
        raise ValueError('Eskizin bağlı olduğu sac gövdesi bulunamadı.')
    normal=mark['axis']
    def oriented(face):
        return g.plane(face) and g.dot(normal,k.face_normal(face))>.9999999
    pool=[f for f in k.faces(owner.shape) if oriented(f)]
    gauge=E.evaluate(item.thickness,ctx.parameter_scope()) if isinstance(ctx,Document) else ctx.evaluate(item.thickness,item.name)
    if mark.get('paired'):
        pool=[f for f in pool if other_wall(owner.shape,f,gauge)]
    if len(pool)==1:
        return pool[0]
    ideal=mark['points'][0]
    exact=[f for f in pool if math.dist(anchors.signature(owner,f,False)['points'][0],ideal)<1.e-6]
    if len(exact)==1:
        return exact[0]
    # Only accept an explicitly identified role or a unique planar support.
    # A nearest-centre match could quietly move an operation to a different wall.
    ref=item.limits.refs[0]
    first=ref.resolve(ctx.shape)
    if first is not None and ref.resolved and ref.via=='role' and any(f.IsSame(first) for f in pool):
        return first
    raise ValueError('Sac yüzü kayıp veya birden fazla aday var. Yüz bağını denetleyin.')


def build(ctx,item):
    ctx.require_shape(item.name)
    face=resolve(ctx,item)
    p=item.settings
    real=F.plane_from_face(face)
    # Follow the face coordinate origin including translation along the plane.
    # Preserve the sketch's handedness (which is independent of solid orientation).
    if not real or abs(g.dot(real.normal,p['normal']))<.9999999 or g.dot(real.xdir,p['basis'])<.9999999:
        raise ValueError('Sac yüzü eksenleri değişti. Eskizi yeniden bağlayın.')
    origin=g.add(real.origin,p['delta'])
    token=key(item)
    if token in ctx.planes:
        raise ValueError('Yüz bağı adı başka bir çalışma düzlemi ile çakıştı.')
    ctx.planes[token]=F.SketchPlane(origin,tuple(p['normal']),tuple(p['xdir']),token)


def prefix(doc,sid):
    part=Document()
    part.stored=dict(doc.stored)
    part.load_dict(json.loads(doc.snapshot()))
    part.features=part.features[:doc.index_of(sid)]
    report=part.rebuild()
    if not report.ok or part.shape is None:
        raise ValueError('Eskiz öncesinde etkin bir sac gövde olmalı.')
    return part


def find(doc,sid):
    return next((f for f in doc.features if getattr(f,'kind',None)=='skin' and
                 f.settings.get('sketch')==sid and f.type_name==E.PlusFeature.type_name),None)


def flange(f):
    return (isinstance(f,F.FlangeFeature) and not f.suppressed and len(f.edges)==1
            and f.position in ('inside','adjacent'))


def protect(doc,f):
    pre=prefix(doc,f.id)
    edges=E.resolve(f.edges,pre.shape)
    item=E.make(pre,'flange_span',edges,span='Tam kenar',place='İçeride' if f.position=='inside' else 'Bitişik',
                height=f.height,angle=f.angle,radius=f.bend_radius,flip=f.flipped,datum='Dış')
    item.thickness=f.thickness
    item.id,item.name=f.id,f.name
    doc.features[doc.index_of(f.id)]=item
    doc.modified=True


def change(doc,sid,opposite=False):
    if doc.rollback_index is not None or doc.sheet_metal is None:
        raise ValueError('Parça sonu işaretini aşağıya alın ve sac parçada çalışın.')
    sk=doc.feature(sid)
    if flange(sk):
        return protect(doc,sk)
    if not isinstance(sk,F.SketchFeature) or sk.suppressed:
        raise ValueError('Model ağacından etkin bir yüz eskizi seçin.')
    link=find(doc,sid)
    part=prefix(doc,sid)
    model=part.shape
    plane=sk.sketch.plane
    if link:
        if sk.plane_ref!=key(link) or any(getattr(f,'plane_ref','')==key(link) and f.id!=sid for f in doc.features):
            raise ValueError('Bağ birden fazla işlemde kullanılıyor veya başka bir düzleme taşınmış.')
        for f in doc.features:
            if f.id!=sid and getattr(f,'base','')==key(link):
                raise ValueError('Bu yüz bağı başka bir düzlemde de kullanılıyor.')
        face=resolve(part,link)
        sk.face_ref=E.refs(model,'face',[face]).refs[0]
        sk.plane_ref=''
        sk.reverse_plane=False
        sk.reverse_face=g.dot(plane.normal,F.plane_from_face(face).normal)<0
        doc.remove_feature(link.id)
        return
    if not sk.face_ref:
        raise ValueError('Bir gövdenin düz yüzünde açılmış eskiz seçin.')
    face=sk.face_ref.resolve(model)
    if face is None or not sk.face_ref.resolved or not g.plane(face):
        raise ValueError('Bağlanacak düz sac yüzü çözülemedi.')
    n=k.face_normal(face)
    origin=plane.origin
    if abs(g.dot(n,plane.normal))<.999999 or abs(g.dot(g.sub(origin,k.shape_centre(face)),n))>1.e-5:
        raise ValueError('Eskiz düzlemi ile sac yüzü çakışmıyor.')
    if opposite:
        t=E.evaluate(doc.sheet_metal.thickness,doc.parameter_scope())
        sample=k.point_on_face(face)
        if sample is None:
            raise ValueError('Yüzün bir iç noktası bulunamadı.')
        hit=g.sub(sample,g.mul(n,t))
        body=next(b for b in part.bodies if b.shape is not None and any(f.IsSame(face) for f in k.faces(b.shape)))
        matches=[f for f in k.faces(body.shape) if g.plane(f) and g.dot(k.face_normal(f),n)<-.999999
                 and k.distance_to_point(f,hit)<1.e-6]
        if len(matches)!=1 or not k.point_inside(body.shape,g.sub(sample,g.mul(n,t*.5))):
            raise ValueError('Bir kalınlık ötedeki karşı yüz tekil olarak bulunamadı.')
        face=matches[0]
        origin=g.sub(origin,g.mul(n,t))
    actual=F.plane_from_face(face)
    mark=anchors.capture(part.bodies,[face],False)[0]
    owner=next(b for b in part.bodies if b.name==mark['body'])
    mark['paired']=bool(other_wall(owner.shape,face,E.evaluate(doc.sheet_metal.thickness,doc.parameter_scope())))
    settings=dict(sketch=sid,delta=g.sub(origin,actual.origin),basis=actual.xdir,
                  xdir=plane.xdir,normal=plane.normal,opposite=opposite)
    feature=E.PlusFeature(kind='skin',name='Face Link',settings=settings,
                            thickness=doc.sheet_metal.thickness,icon=E.TASKS['skin'].icon)
    feature.anchors={'skin':mark}
    feature.limits=E.refs(model,'face',[face])
    doc.add_feature(feature,doc.index_of(sid))
    sk.plane_ref=key(feature)
    sk.reverse_plane=False
    sk.face_ref=None
    sk.reverse_face=False


def frame(sketch):
    plane=sketch.sketch.plane
    return tuple(plane.origin)+tuple(plane.normal)+tuple(plane.xdir)


def apply(doc,sid,opposite=False):
    from .migration import equivalent
    before=doc.snapshot()
    trial=Document()
    trial.stored=dict(doc.stored)
    trial.load_dict(json.loads(before))
    report=trial.rebuild()
    if not report.ok:
        raise ValueError(report.message)
    change(trial,sid,opposite)
    report=trial.rebuild()
    if not report.ok:
        raise ValueError(report.message)
    is_flange=flange(doc.feature(sid))
    if not is_flange and not opposite and math.dist(frame(doc.feature(sid)),frame(trial.feature(sid)))>1.e-6:
        raise ValueError('Eskiz çerçevesi değişiyor. İşlem uygulanmadı.')
    if not equivalent(doc.shape,trial.shape,.001):
        raise ValueError('Bağ değişikliği katıyı değiştiriyor. Parça korunuyor.')
    changed=doc.modified
    undo,redo,settled=list(doc._undo),list(doc._redo),getattr(doc,'_settled',None)
    doc.push_undo()
    try:
        change(doc,sid,opposite)
        report=doc.rebuild()
        if not report.ok or (not is_flange and math.dist(frame(doc.feature(sid)),frame(trial.feature(sid)))>1.e-6):
            raise ValueError(report.message or 'Eskiz yerine oturmadı.')
        doc.note_change()
    except Exception:
        doc.load_dict(json.loads(before))
        doc.rebuild()
        doc._undo[:],doc._redo[:],doc._settled=undo,redo,settled
        doc.modified=changed
        raise


def dialog(window,old=None):
    from .ui import layout
    from PySide6 import QtWidgets as W
    doc=window.document
    if doc.sheet_metal is None or doc.shape is None:
        raise ValueError('Önce bir sac yüzü ve onun üzerinde eskiz oluşturun.')
    d,form=layout(window,'Face Link',
        'Kalınlık değişirken eskizin hangi yüzde kalacağını belirleyin. '
        'İşlem önce geçici kopyada doğrulanır. Katı değişirse bağ uygulanmaz.')
    selected=window.browser.selected_feature_ids()
    selector=W.QComboBox()
    selector.setObjectName('sketch')
    for f in doc.features:
        if flange(f):
            selector.addItem('Flanş · '+f.name+'  ·  #'+str(f.id),f.id)
        if isinstance(f,F.SketchFeature) and not f.suppressed and (f.face_ref or find(doc,f.id)):
            selector.addItem(f.name+'  ·  #'+str(f.id),f.id)
    if not selector.count():
        d.deleteLater()
        raise ValueError('Düz bir sac yüzüne çizilmiş etkin eskiz bulunamadı.')
    if not old and len(selected)==1 and getattr(doc.feature(selected[0]),'kind',None)=='skin':
        old=doc.feature(selected[0])
    preferred=old.settings['sketch'] if old else selected[0] if selected else None
    i=selector.findData(preferred)
    selector.setCurrentIndex(i if i>=0 else selector.count()-1)
    form.addRow('Feature',selector)
    opposite=W.QCheckBox('Move to Opposite Face')
    opposite.setObjectName('opposite')
    form.addRow(opposite)
    hint=W.QLabel()
    hint.setWordWrap(True)
    hint.setMinimumHeight(50)
    form.addRow(hint)
    def refresh():
        sid=selector.currentData()
        linked=find(doc,sid)
        opposite.setChecked(False)
        opposite.setVisible(not linked and not flange(doc.feature(sid)))
        if flange(doc.feature(sid)):
            hint.setText('Tek kenarlı yerleşik flanş, aynı ölçülerle Sheet Metal + tam kenar flanşına çevrilir. '
                         'Yeniden yerleşik kopya almak için Native Copy kullanın.')
            d.findChild(W.QDialogButtonBox).button(W.QDialogButtonBox.Ok).setText('Preserve Edge Direction')
            return
        origin=', '.join(f'{c:.3f}' for c in doc.feature(sid).sketch.plane.origin)
        hint.setText(f'Eskiz başlangıcı (mm) · {origin}\n'+(
            'Bağ kaldırılırsa eskiz mevcut yüzün yerleşik referansını kullanır.' if linked else
            'Eskiz zaten doğru yüzdeyse karşı yüzü işaretlemeyin.'))
        d.findChild(W.QDialogButtonBox).button(W.QDialogButtonBox.Ok).setText('Unlink' if linked else 'Link')
    selector.currentIndexChanged.connect(refresh)
    refresh()
    if d.exec()!=W.QDialog.Accepted:
        return
    if window.document is not doc:
        raise ValueError('Etkin parça değişti.')
    sid=selector.currentData()
    is_flange=flange(doc.feature(sid))
    try:
        apply(doc,sid,opposite.isChecked())
    finally:
        window.rebuild()
    window.status_message.setText('Flanş kenarı bağlandı.' if is_flange else 'Eskiz yüzü bağlandı.' if find(doc,sid) else 'Yerleşik eskiz yüzüne dönüldü.')
