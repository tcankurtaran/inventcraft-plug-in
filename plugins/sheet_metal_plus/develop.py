"""Form-aware DXF. Rebuild a transient blank and map marks to its own tangent planes."""
import math,json
from types import SimpleNamespace
from inventcraft.core import sheetmetal as sm,kernel as k,dxf
from inventcraft.core.document import Document
from inventcraft.core.naming import RefSet
from inventcraft.core.sketch import SketchPlane
from inventcraft.core.params import evaluate
from inventcraft.core.printfeatures import _plane_axes,_sketch_points
from .forming import bend_graph,world_frame,transform
from .geometry import add,mul,validate
from .engine import resolve,positive


def open_roll(blank):
    """Use the exact pre-roll profile including cuts. Never drop later machining."""
    current=[x for x in blank.features if not x.suppressed and x.type_name!='sketch']
    if not current:
        return
    def kind(item):
        return item.kind if item and item.type_name=='sheet_metal_plus.v1' else None
    last=current[-1]
    if kind(last) in ('roll','roll_rip') or (kind(last)=='transition' and last.settings['output']!='Abkant'):
        from .engine import make
        blank.add_feature(make(blank,'roll_flat'))
        return
    for item in reversed(current):
        if kind(item)=='roll_flat':
            return
        if kind(item)=='refold' and kind(blank.feature(item.sources[0]))=='roll_flat':
            if item is not last:
                raise ValueError('Sonraki işlemleri Rulo aç ile Geri katla arasına alın. Kesimler DXF dışında kalabilir.')
            item.suppressed=True
            return
        if kind(item) in ('roll','roll_rip') or (kind(item)=='transition' and item.settings['output']!='Abkant'):
            raise ValueError('Ruloyu açın ve işlemleri açınımda uygulayın.')


AUTO=object()


def prep(doc,table=AUTO,tools=False):
    if doc.sheet_metal is None or doc.rollback_index is not None:
        raise ValueError('Tamamlanmış bir sac parça seçin.')
    validate(doc.shape)
    if table is AUTO:
        from .tables import last_method
        table=last_method(doc)
    blank=Document()
    blank.stored=dict(doc.stored)
    blank.load_dict(json.loads(doc.snapshot()))
    open_roll(blank)
    from .tables import owner
    parent=owner(blank)
    formed=[]
    for item in blank.features:
        if item.suppressed or item.type_name!='sheet_metal_plus.v1':
            continue
        if item.kind in ('flange_span','hem_span','contour_edge') and item.settings.get('end_style')=='Yırtma':
            # Inventor drops the microscopic tear notch from manufacturing contours.
            item.settings['_blank_tear']=True
        if item.kind=='ide':
            if item.settings.get('across_bends'):
                if not parent and item.settings.get('table')!=table and not (
                        (item.settings.get('table') or {}).get('ipt') and not table):
                    raise ValueError('Export Flat DXF için zımbayla aynı büküm tablosunu seçin.')
                formed.append(item)
                item.suppressed=True
            elif item.settings['recipe'].get('join'):
                formed.append(item)
                item.suppressed=True
            elif tools:
                formed.append(item)
    pairs=[f for f in blank.features if not f.suppressed and (getattr(f,'kind',None) in ('pair','triple')
           or (getattr(f,'kind',None)=='join_face' and f.settings.get('transition','Standart')!='Standart'))]
    if pairs and table:
        if pairs[0].settings.get('table')!=table:
            raise ValueError('Export Flat DXF için köşe unsurundaki tabloyu kullanın.')
        table=None  # already developed in the feature, never apply twice
    if pairs and (len(pairs)>1 or any(not f.suppressed for f in blank.sheet_metal.flat_features)):
        raise ValueError('Tek özel köşe seçin. Açınım unsurlarını kapatın.')
    # While editing an unfolded part, temporarily close pending bends from
    # inside out. Never re-roll a contour; its open section is the stock.
    pending=any(not f.suppressed and f.type_name=='sheet_metal_plus.v1' and
                f.kind=='unfold' for f in blank.features)
    local=(pairs or pending) and callable(getattr(blank,'_rebuild_here',None))
    if local:
        # 0.6.7 remote rebuilds return solids without curve metadata. Only the
        # transient DXF document needs its feature-local corner data in this process.
        from inventcraft.core import paramlink,modelparams
        paramlink.refresh(blank)
        modelparams.assign_names(blank)
        report=blank._rebuild_here()
    else:
        report=blank.rebuild()
    if not report.ok:
        raise ValueError('Form bastırıldığında açınım alınamadı. '+report.message)
    if pending:
        from .engine import open_source,make
        for _ in range(len(blank.features)):
            source=open_source(blank,optional=True)
            if not source or source.kind=='roll_flat':
                break
            ancestor=source
            while ancestor.kind=='refold':
                ancestor=blank.feature(ancestor.sources[0])
            active=ancestor.settings.get('table')
            if active and not pairs:
                if table!=active:
                    raise ValueError('Açık bükümle aynı tabloyu seçin.')
                table=active
            blank.add_feature(make(blank,'refold'))
            if local:
                paramlink.refresh(blank)
                modelparams.assign_names(blank)
            report=blank._rebuild_here() if local else blank.rebuild()
            if not report.ok:
                raise ValueError('DXF için ara bükümler kapatılamadı. '+report.message)
        else:
            raise ValueError('Açık büküm sırası çözülemedi.')
    validate(blank.shape)
    from . import fan_blank
    fan=fan_blank.select(blank)
    if table and table.get('ipt'):
        table=None  # IPT Bridge supplies its original table in sm.flat_pattern.
    if pairs:
        from . import pairing
        record=pairing.active(blank._curves)
        if not record:
            raise ValueError('Köşe bilgileri bulunamadı.')
        chosen=blank.sheet_metal.base
        side=pairing.side_for(record,resolve(RefSet.from_list(chosen),blank.shape) if chosen else [])
        opened,markers=pairing.develop(record,blank.shape)
        sheet=pairing.seat(opened,record,side)
        frame,_=world_frame(sheet)
        factor=evaluate(blank.sheet_metal.k_factor,blank.parameter_scope())
        flat=sm.unfold(opened,factor,base=sheet,thickness=record['t'])
        if flat.bends or abs(k.volume(flat.solid)-k.volume(opened))>.001:
            raise ValueError('Köşe açınımı düz bir levha oluşturmuyor.')
    elif table:
        from .tables import blank as table_blank
        if pairs or any(not f.suppressed for f in blank.sheet_metal.flat_features):
            raise ValueError('Özel köşe veya açınım işlemleriyle tablo birleştirilemez.')
        shape=k.solids(blank.shape)[0]
        custom=blank.sheet_metal.base
        base=resolve(RefSet.from_list(custom),shape)[0] if custom else sm.base_face(shape)
        scope=blank.parameter_scope()
        t=evaluate(blank.sheet_metal.thickness,scope)
        factor=evaluate(blank.sheet_metal.k_factor,scope)
        flat,_,table_panels=table_blank(shape,base,t,factor,[],table)
    else:
        flat=sm.flat_pattern(blank)
    problems=flat.left_out+[f.error for f in blank.sheet_metal.flat_features if not f.suppressed and f.error]
    if problems:
        raise ValueError('Eksik açınım · '+' / '.join(problems))
    if pairs:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
        flat._guide_spans=[]
        for line in markers:
            a,b=(transform(frame.Inverted(),line[key])[:2] for key in ('a','b'))
            ends=line.get('guide')
            limits=[transform(frame.Inverted(),p)[:2] for p in ends] if ends else [a,b]
            flat._guide_spans.append((*limits,line['info']['allowance']))
            edge=BRepBuilderAPI_MakeEdge(k.pnt((*a,0)),k.pnt((*b,0))).Edge()
            hits=BRepAlgoAPI_Common(edge,flat.outline())
            parts=k.edges(hits.Shape()) if hits.IsDone() else []
            if not parts:
                raise ValueError('Köşe büküm işareti kayboldu.')
            for part in parts:
                start,end=k.edge_ends(part)
                flat.bends.append((start[:2],end[:2],90))
                flat.bend_info.append(dict(line['info'],toward='front' if (side>0)==(line['info']['toward']=='front') else 'back'))
    if fan:
        fan_blank.finish(blank,fan,flat,table)
    if not formed:
        return flat,[]
    shape=k.solids(blank.shape)[0]
    custom=blank.sheet_metal.base
    base=resolve(RefSet.from_list(custom),shape)[0] if custom else sm.base_face(shape)
    if pairs:
        base=pairing.seat(shape,record,side)
        n=k.face_normal(base)
    else:
        frame,n=world_frame(base)
    panels=[]
    t=flat.thickness
    factor=evaluate(blank.sheet_metal.k_factor,blank.parameter_scope())
    if table:
        panels=table_panels
    else:
        from .tables import document_table
        bend_graph(shape,base,n,t,factor,[],panels,document_table(blank))
    from . import layers
    points=[]
    for item in sorted(formed,key=lambda f:bool(f.settings['recipe'].get('join'))):
        sid=item.sources[0]
        ctx=SimpleNamespace(sketches={sid:doc.sketch(sid)})
        _,plane,centres=_sketch_points(ctx,sid,item.name)
        xdir,_,outward=_plane_axes(plane,item.settings['flip'])
        from .stamps import follow
        centres=follow(item,shape,centres,xdir,outward,t)
        recipe=item.settings['recipe']
        across=item.settings.get('across_bends')
        display=item.settings.get('display','Varsayılan')
        if across or (tools and display=='Merkez') or (recipe.get('join') and item.settings.get('adapt')):
            from .tools import resized
            recipe=resized(item.settings,lambda name:evaluate(item.settings[name],doc.parameter_scope()),t)
        if tools and display!='Varsayılan':
            recipe=dict(recipe,display=display)
        cut=not recipe.get('join')
        angle=evaluate(item.settings['angle'],doc.parameter_scope())
        for point in centres:
            x,y,side,turn=layers.pose(panels,frame,point,xdir,outward,t,cut or across)
            if not cut and not across and k.distance_to_point(flat.outline(),(x,y,0))>1e-5:
                raise ValueError('Merkez malzeme dışında kaldı.')
            if across:
                from .cross_stamp import punch_blank,form_blank
                apply_flat=punch_blank if cut else form_blank
                apply_flat(flat,recipe,x,y,side,turn+angle*side)
            if tools or not cut:
                points.append((x,y,side,turn+angle*side,recipe) if tools else (x,y))
    return flat,points


def drawing(doc,mark='1',bends=True,table=AUTO,layout='Standart',tangents=True,centres=True,folder=None,ipt_radius="0",backside=False):
    from . import layers
    iv=layout=='Inventor 2017'
    if layout not in ('Standart','Inventor 2017'):
        raise ValueError('Bilinmeyen DXF düzeni.')
    arm=None if iv else positive(evaluate(mark,doc.parameter_scope()),'İşaret boyu')
    flat,points=prep(doc,table,iv)
    x0,y0,x1,y1=flat.box()
    plane=SketchPlane((x0,y0,0))
    sheet=dxf.DxfDocument('mm')
    sheet.stock=(x1-x0,y1-y0,flat.thickness)
    skipped=set()
    outlines=[]
    from . import drawn
    drawn_holes=drawn.recover(flat) if any(not f.suppressed and f.type_name.startswith("ipt_") for f in doc.features) else []
    pending=list(drawn_holes)
    for edge,layer in layers.profiles(flat):
        first=len(sheet.items)
        count=len(sheet.entities)
        if drawn.write(sheet,edge,layer,pending,(x0,y0),iv):
            continue
        layer=layer if iv else 'OUTER_PROFILE'
        if dxf.BRepAdaptor_Curve(edge).GetType()==dxf.GeomAbs_CurveType.GeomAbs_BezierCurve:
            from OCP.GCPnts import GCPnts_QuasiUniformDeflection
            sample=GCPnts_QuasiUniformDeflection(dxf.BRepAdaptor_Curve(edge),.00025)
            if not sample.IsDone() or sample.NbPoints()<2:
                raise ValueError('Geçiş eğrisi kesim çizgisine çevrilemedi.')
            sheet.polyline([plane.to_2d(sample.Value(i).Coord()) for i in range(1,sample.NbPoints()+1)],layer=layer)
        else:
            dxf._write_edge(sheet,edge,plane,layer)
        if len(sheet.entities)==count:
            raise ValueError('Kesim sınırı tam yazılamadı.')
        if layer=='IV_INTERIOR_PROFILES':
            outlines.append((edge,range(first,len(sheet.items))))
    drawn.require(not pending)
    from . import finish
    radius=evaluate(ipt_radius,doc.parameter_scope()) if iv else 0
    if radius:
        positive(radius,'Gönye yarıçapı')
        if not any(f.type_name.startswith('ipt_') for f in doc.features) or points:
            raise ValueError('Gönye R yalnız ek zımbasız IPT aktarımları içindir.')
        changes,guides=finish.corner(sheet.items,radius,flat)
        sheet=finish.redraw(sheet,changes)
    if iv:
        for x,y,side,angle,recipe in points:
            start=len(sheet.items)
            layers.punch(sheet,(x-x0,y-y0),side,angle,layers.measured(recipe,folder))
            if recipe.get('display')=='Kontur':
                skipped.add(start)
            if recipe.get('display')=='Merkez':
                skipped.update(range(start+1,len(sheet.items)))
                if not recipe.get('join'):
                    skipped.update(layers.profile_indices(outlines,recipe,x,y,side,angle))
    if iv and centres:
        for i,item in enumerate(list(sheet.items)):
            if item[0] in ('circle','arc'):
                if i in skipped:
                    skipped.add(len(sheet.items))
                layers.point(sheet,item[2],'IV_ARC_CENTERS')
    if iv and bends:
        layers.bend_layers(sheet,flat,(x0,y0),tangents)
        if radius:
            sheet=finish.ends(sheet,guides)
    elif bends:
        for a,b,_ in flat.bends:
            sheet.line((a[0]-x0,a[1]-y0),(b[0]-x0,b[1]-y0),'BEND_CENTERLINE')
    for x,y in ([] if iv else points):
        u,v=x-x0,y-y0
        sheet.line((u-arm,v),(u+arm,v),'PUNCH_CENTER')
        sheet.line((u,v-arm),(u,v+arm),'PUNCH_CENTER')
    if skipped:
        sheet.punch_display=skipped
    if iv and backside:
        sheet=finish.redraw(sheet,reverse=True)
    return sheet,len(points)+len(drawn_holes)


def export_dialog(window,doc,review=True,**params):
    from PySide6 import QtWidgets as W,QtCore
    sheet,count=drawing(doc,**params)
    if review:
        from .preview import Preview
        dialog=Preview(window,sheet)
        try:
            if dialog.exec()!=W.QDialog.Accepted:
                return
        finally:
            dialog.deleteLater()
    path,_=W.QFileDialog.getSaveFileName(window,'Save DXF','Sac.dxf','DXF (*.dxf)')
    if not path:
        return
    if not path.lower().endswith('.dxf'):
        raise ValueError('Dosya adının sonuna .dxf ekleyin.')
    data=sheet.render().replace('\n','\r\n').encode('ascii')
    file=QtCore.QSaveFile(path)
    if not file.open(QtCore.QIODevice.WriteOnly) or file.write(data)!=len(data) or not file.commit():
        raise ValueError(file.errorString())
    window.status_message.setText(f'{count} zımba merkezi · {path}')
