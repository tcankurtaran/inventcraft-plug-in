"""Synthetic Contour Flange checks for the disposable ribbon test window."""
import math
from PySide6 import QtWidgets as W
from inventcraft.core import features as F, kernel as k, sheetmetal as sm
from inventcraft.core.document import Document
from inventcraft.core.sketch import Sketch, SketchPlane


def sketch(doc,points,plane=None):
    feature=F.SketchFeature()
    feature.sketch=Sketch(plane or SketchPlane(),'Profile')
    for a,b in zip(points,points[1:]):
        feature.sketch.add_line(a,b)
    doc.add_feature(feature)
    assert doc.rebuild().ok
    return feature.id


def plate(taper=0):
    doc=Document()
    sm.convert(doc,thickness='2',bend_radius='3')
    sid=sketch(doc,[(0,0),(100,0),(100-taper,60),(taper,60),(0,0)])
    doc.add_feature(F.SheetFaceFeature(sketch_id=sid))
    assert doc.rebuild().ok
    return doc


def near(actual,expected):
    assert len(actual)==len(expected)
    assert all(abs(a-b)<1.e-5 for a,b in zip(actual,expected)),(actual,expected)


def check_contour(win,rows,settle):
    from inventcraft_plugin_sheet_metal_plus import engine as E, tables
    from inventcraft_plugin_sheet_metal_plus.contour_shape import outer_edges
    button=next(row.button for row in rows if row.option=='contour_edge')
    assert button.current=='contour_edge'
    assert any(a.data()=='@Contour Flange' for a in button.menu().actions())
    doc=win.document
    doc.params.set_expression('Thickness','2')
    doc.params.set_expression('BendRadius','3')
    sketch(doc,[(0,0),(40,0),(40,30)])
    win.rebuild()
    settle()
    original=doc.snapshot()

    def launch():
        button.click()
        settle()
        return win.findChild(W.QDialog,'smp_contour')

    d=launch()
    assert [d.tabs.tabText(i) for i in range(4)]==['Shape','Unfold Options','Bend','Corner']
    assert d.offset.buttons()[1].isChecked() and d.width_dir.buttons()[0].isChecked()
    assert d.fields['width'].text()=='25 mm' and d.count.text()=='0 Selected'
    for group in (d.offset,d.width_dir):
        a,b,c=group.buttons()
        assert a.x()+a.width()<=b.x() and b.x()+b.width()<=c.x()
        assert all(not t.icon().isNull() for t in group.buttons())
    d.more.click()
    assert d.height()==313 and d.panel.isHidden()
    d.more.click()
    assert d.height()==474 and d.panel.isVisible()
    d.preview()
    if win.viewport._ready:
        assert d.ghost is not None
    d.reject()
    settle()
    assert original==doc.snapshot()
    d=launch()
    d.rule.setCurrentIndex(1)
    d.factor.setText('1.5')
    d.apply.click()
    assert d.message.isVisible() and original==doc.snapshot()
    d.factor.setText('0.38')
    for i,(y,x) in enumerate([(0,40),(-2,42),(-1,41)]):
        d.offset.buttons()[i].click()
        for j,(lo,hi) in enumerate([(0,25),(-25,0),(-12.5,12.5)]):
            d.width_dir.buttons()[j].click()
            d.apply.click()
            assert d.message.isHidden(),d.message.text()
            assert len(doc.features)==2
            near(k.exact_bounding_box(doc.shape),(0,y,lo,x,30,hi))
    assert tables.document_table(doc)['factor']==.38
    assert len(sm.flat_pattern(doc).bends)==1
    d.fields['width'].setText('-1')
    d.apply.click()
    assert d.message.isVisible()
    near(k.exact_bounding_box(doc.shape),(0,-1,-12.5,41,30,12.5))
    d.fields['width'].setText('Thickness * 12')
    d.ok.click()
    assert not d.isVisible(),d.message.text()
    settle()
    reloaded=Document()
    reloaded.load_dict(doc.to_dict())
    assert reloaded.rebuild().ok
    near(k.exact_bounding_box(reloaded.shape),(0,-1,-12,41,30,12))
    reloaded.params.set_expression('Thickness','3')
    assert reloaded.rebuild().ok
    near(k.exact_bounding_box(reloaded.shape),(0,-1.5,-18,41.5,30,18))

    for mode in ('loop','aligned','perpendicular','join','new'):
        part=plate(20 if mode in ('aligned','perpendicular') else 0)
        if mode in ('join','new'):
            sid=sketch(part,[(100,0),(140,0)],SketchPlane((0,10,0),(0,1,0),(1,0,0)))
            item=E.make(part,'contour_edge',sources=[sid],operation=mode,body=part.bodies[0].name)
        else:
            sid=sketch(part,[(0,0),(0,30),(15,30)],SketchPlane((0,0,2),(1,0,0),(0,1,0)))
            face=max((f for f in k.faces(part.shape) if k.face_normal(f)==(0,0,1)),key=k.face_area)
            edges=outer_edges(face)
            assert len(edges)==4
            if mode!='loop':
                edges=[min(edges,key=lambda e:math.dist(k.edge_middle(e),(50,0,2)))]
            item=E.make(part,'contour_edge',edges,[sid],span='Tam kenar',skin='İç',
                        extension='aligned' if mode=='aligned' else 'perpendicular')
        E.commit(part,item)
        assert len(k.solids(part.shape))==(2 if mode=='new' else 1)
        if mode=='loop':
            assert len(sm.flat_pattern(part).bends)==8
        elif mode in ('aligned','perpendicular'):
            delta=2/3 if mode=='aligned' else 0
            near(k.exact_bounding_box(part.shape),(-delta,-2,0,100+delta,60,34))
        else:
            near(k.exact_bounding_box(part.shape),(0,0,0,140,60,2))
    check_flat_views()
    check_selection(win,rows,settle)
    print('OK: contour controls, nine offsets, edit, rollback, reload, loop, extensions and solids')


def check_flat_views():
    """Use a synthetic Z, one saved revision and a different open revision."""
    import tempfile
    from types import SimpleNamespace
    from pathlib import Path
    from inventcraft.core import drawing, views
    from inventcraft_plugin_sheet_metal_plus import rules, develop

    def zpart(length):
        part=Document()
        sm.convert(part,thickness='1',bend_radius='1')
        sid=sketch(part,[(0,0),(0,18),(21,18),(21,18+length)],
                   SketchPlane((0,0,0),(0,-1,0),(1,0,0)))
        part.add_feature(F.ContourFlangeFeature(sketch_id=sid,width='48',direction='symmetric'))
        assert part.rebuild().ok
        return part

    with tempfile.TemporaryDirectory() as tmp:
        path=str(Path(tmp)/'sample.icpart')
        saved=zpart(14)
        saved.save(path)
        current=zpart(20)
        rule=rules.initial(current)
        rule['table']=dict(name='Synthetic K',method='k',factor=.31)
        rules.apply(current,rule)
        x,y=sm.flat_pattern(current).extents()
        near([x,y],[48,18+21+20-6+math.pi*1.31])
        near(develop.drawing(current)[0].stock,[x,y,1])
        dr=drawing.DrawingDocument()
        sheet=dr.add_sheet()
        view=dr.add_view(sheet,drawing.View(flat=True,scale=2.,x=120,y=120))
        view.ref.path=path
        gen=views.Generator()
        assert gen.rebuild(dr,base_dir=tmp,force=True).ok
        x0,y0,x1,y1=view.projection.box
        assert abs((y1-y0)/2-y)>3
        full=drawing.Annotation(kind=drawing.LINEAR,axis='y',view=view.id,
                                points=[[x0,y1],[x0,y0]])
        short=drawing.Annotation(kind=drawing.LINEAR,axis='y',view=view.id,
                                 points=[[x0,y1],[x0,0.]])
        sheet.annotations.extend([full,short])

        class Controller:
            host=SimpleNamespace(session=SimpleNamespace(by_path=lambda p:
                     SimpleNamespace(is_part=True,document=current) if Path(p)==Path(path) else None))
            def provider(self,path):
                return current.shape

        gen.library.provider=Controller().provider
        assert gen.rebuild(dr,base_dir=tmp,force=True).ok
        near(view.projection.box,[-x,-y,x,y])
        near([full.measure()/2],[y])
        assert full.follow==['x0,y1','x0,y0'] and not short.follow
        assert gen.rebuild(dr,base_dir=tmp,force=True).ok
        near([full.measure()/2],[y])
    print('OK: saved and live contour, flat drawing at 2x, full dimensions and DXF')


def check_selection(win,rows,settle):
    """Drive the native Open Cascade selection set and pass it through the live dialog."""
    from OCP.StdSelect import StdSelect_BRepOwner
    from inventcraft_plugin_sheet_metal_plus import engine as E, tables, develop
    button=next(row.button for row in rows if row.option=='contour_edge')
    doc=win.document
    view=win.viewport
    def load(d):
        doc.load_dict(d.to_dict())
        win.rebuild()
        win._sync_sheet_tab(show=True)
        settle()
        view.clear_selection()
        button.click()
        settle()
        return win.findChild(W.QDialog,'smp_contour')
    def pick(*shapes):
        view._finish_arming()
        for s in shapes:
            view.context.AddOrRemoveSelected(StdSelect_BRepOwner(s,view._model_ais,0),False)
        view.selection_changed.emit()
        settle()
    def edge():
        return min(k.edges(doc.shape),key=lambda e:math.dist(k.edge_middle(e),(50,0,2)))
    def confirm(d):
        d.ok.click()
        assert not d.isVisible(),d.message.text()
        settle()
        assert doc.rebuild().ok and k.sound(doc.shape)
    def section():
        part=plate()
        sketch(part,[(0,0),(0,30),(15,30)],SketchPlane((0,0,2),(1,0,0),(0,1,0)))
        return part

    for i,start,end in [(0,0,100),(1,7,32),(2,37.5,62.5),(3,7,87),(4,7,87),(5,7,32)]:
        d=load(section())
        d.add.click()
        pick(edge())
        assert d.nedges()==1
        d.span.setCurrentIndex(i)
        for key,expected,val in [('first',i in (1,3,4,5),'7'),('last',i in (3,4),'13'),
                                 ('width',i in (1,2,5),'25')]:
            w=d.fields[key]
            assert w.isEnabled()==expected,(i,key)
            if expected:
                w.setText(val)
        if i in (4,5):
            bounds=sorted([f for f in k.faces(doc.shape) if abs(k.face_normal(f)[0])>.999],
                          key=lambda f:k.shape_centre(f)[0])
            d.pick_limit.click()
            pick(*bounds[:6-i])
            assert len(d.limits)==6-i
        if i==0:
            d.ext.buttons()[0].click()
        d.tabs.setCurrentIndex(2)
        if i:
            d.relief.setCurrentIndex((i-1)%3)
            d.fields['relief'].setText('1.5')
            d.fields['relief_depth'].setText('2')
            d.fields['remnant'].setText('0.2')
        d.tabs.setCurrentIndex(0)
        d.preview()
        assert d.ghost is not None,(i,d.candidate())
        confirm(d)
        flat=sm.flat_pattern(doc)
        assert len(flat.bends)==2
        near([math.dist(*bend[:2]) for bend in flat.bends],[end-start]*2)
        points=[k.vertex_point(v)[0] for v in k.vertices(doc.shape) if k.vertex_point(v)[2]>20]
        near([min(points),max(points)],[start,end])
        print('Width',i,start,end,flush=True)

    d=load(section())
    d.edge.click()
    pick(edge())
    d.count.click()
    assert not d.nedges() and d.message.isHidden()
    d.loop.click()
    pick(max([f for f in k.faces(doc.shape) if k.face_normal(f)==(0,0,1)],key=k.face_area))
    assert d.nedges()==4
    d.tabs.setCurrentIndex(3)
    d.fields['mitre'].click()
    assert not d.fields['seam'].isEnabled()
    d.fields['mitre'].click()
    d.fields['seam'].setText('1.2 mm')
    confirm(d)
    assert len(sm.flat_pattern(doc).bends)==8
    print('Loop and miter passed',flush=True)

    part=plate()
    wanted=sketch(part,[(100,0),(140,0)],SketchPlane((0,10,0),(0,1,0),(1,0,0)))
    sketch(part,[(120,0),(150,0)])
    d=load(part)
    d.findChild(W.QPushButton,'profile').menu().actions()[0].trigger()
    assert d.sid==wanted
    d.ops.buttons()[0].click()
    d.solid.menu().actions()[0].trigger()
    confirm(d)
    assert len(doc.bodies)==1
    near(k.exact_bounding_box(doc.shape),(0,0,0,140,60,2))
    print('Profile and solid menus passed',flush=True)

    d=load(section())
    d.edge.click()
    pick(edge())
    d.span.setCurrentIndex(1)
    d.fields['swap'].click()
    d.fields['flip'].click()
    d.radius.setCurrentText('3 mm')
    confirm(d)
    points=[k.vertex_point(v)[0] for v in k.vertices(doc.shape) if k.vertex_point(v)[2]<-15]
    near([min(points),max(points)],[65,90])
    print('Flip and Reverse Edge passed',flush=True)
    part=Document()
    sm.convert(part,thickness='2',bend_radius='3')
    sketch(part,[(0,0),(40,0),(40,30)])
    d=load(part)
    d.fields['reverse'].click()
    d.rule.setCurrentIndex(1)
    d.factor.setText('0.38')
    confirm(d)
    near(k.exact_bounding_box(doc.shape),(0,-2,0,42,30,25))
    assert tables.last_method(doc)['factor']==.38
    assert develop.drawing(doc)[0].entities
    v0=k.volume(doc.shape)
    E.commit(doc,E.make(doc,'unfold'))
    assert doc.features[-1].settings['table']['factor']==.38
    E.commit(doc,E.make(doc,'refold'))
    near([k.volume(doc.shape)],[v0])
    print('Reverse Profile, K, DXF, Unfold and Refold passed',flush=True)
