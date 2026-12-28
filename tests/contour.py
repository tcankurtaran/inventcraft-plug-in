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
    print('OK: contour controls, nine offsets, edit, rollback, reload, loop, extensions and solids')
