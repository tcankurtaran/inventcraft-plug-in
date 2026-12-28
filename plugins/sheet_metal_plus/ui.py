"""Qt adapter. All modeling operations also run without a window via engine."""
import json
from pathlib import Path
from PySide6 import QtCore, QtWidgets as W
from inventcraft import __version__
from inventcraft.core import features as F
from .catalog import TASKS,match_native
from . import engine as E
from .labels import FIELDS, ModelChoice


def layout(window, title, note, long=False):
    dialog=W.QDialog(window)
    dialog.setWindowTitle('Sheet Metal +   •   '+title)
    dialog.setMinimumWidth(465)
    dialog.finished.connect(dialog.deleteLater)
    box=W.QVBoxLayout(dialog)
    box.setContentsMargins(20,18,20,18)
    box.setSpacing(14)
    header=W.QLabel(title)
    font=header.font()
    font.setBold(True)
    font.setPointSize(13)
    header.setFont(font)
    box.addWidget(header)
    text=W.QLabel(note)
    text.setWordWrap(True)
    box.addWidget(text)
    form=W.QFormLayout()
    form.setSpacing(10)
    if long:
        scroll=W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(W.QFrame.NoFrame)
        pane=W.QWidget()
        pane.setLayout(form)
        scroll.setWidget(pane)
        box.addWidget(scroll,1)
        dheight=window.screen().availableGeometry().height()
        dialog.resize(545,min(760,int(dheight*.8)))
    else:
        box.addLayout(form)
    buttons=W.QDialogButtonBox(W.QDialogButtonBox.Ok|W.QDialogButtonBox.Cancel)
    buttons.button(W.QDialogButtonBox.Ok).setText('Apply')
    buttons.button(W.QDialogButtonBox.Cancel).setText('Cancel')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    box.addWidget(buttons)
    return dialog,form


def preferences(window, mode, folder):
    d,form=layout(window,'Command Sources   •   InventCraft '+__version__,
        'Değişiklikler Manage Plugins → Reload sonrasında geçerlidir. Önceki dosyaların '
        'okuyucuları korunur. Eski unsurlar otomatik dönüştürülmez.',long=True)
    path=Path(folder)/'providers.json'
    try:
        values=json.loads(path.read_text('utf-8-sig')) if path.is_file() else {}
        if not isinstance(values,dict) or any(v not in ('auto','plugin','native','off') for v in values.values()):
            raise ValueError('Ayar biçimi geçersiz.')
    except (ValueError,OSError) as exc:
        raise ValueError(f'Sürüm ayarı okunamadı. Eski modeller korunuyor. {path} · {exc}')
    choices={'auto':'Automatic','plugin':'Sheet Metal +','off':'Hide','native':'Native'}
    controls={}
    for key,item in TASKS.items():
        match=match_native(item,F.FEATURE_TYPES)
        combo=W.QComboBox()
        combo.setObjectName(key)
        for code,label in choices.items():
            if code=='native' and not match and values.get(key)!='native':
                continue
            combo.addItem(label,code)
        combo.setCurrentIndex(combo.findData(values.get(key,'auto')))
        label={'plugin':'Sheet Metal +','off':'Hidden'}.get(mode[key],mode[key])
        if not match and values.get(key)=='native':
            label='Sheet Metal + (fallback)'
        form.addRow(item.title+'  ·  '+label,combo)
        controls[key]=combo
    if d.exec()==W.QDialog.Accepted:
        values.update({k:c.currentData() for k,c in controls.items()})
        tmp=path.with_suffix('.new')
        tmp.write_text(json.dumps(values,ensure_ascii=False,indent=2),encoding='utf8')
        tmp.replace(path)
        window.status_message.setText('Sheet Metal + ayarları kaydedildi. Manage Plugins → Reload ile yenileyin.')


def settings(window,key,old=None,folder=None):
    item=TASKS[key]
    values=E.defaults(key)
    if not old:
        from .rules import seed
        seed(window.document,key,values)
    if old:
        values.update(old.settings)
        if key=='roll' and 'middle_bends' not in old.settings:
            values['middle_bends']=False
    d,form=layout(window,item.title,item.help,long=len(item.fields)>=9 or key=='ide')
    controls={}
    sketches=[]
    doc=window.document
    selected=window.browser.selected_feature_ids()
    count={'sketch':1,'face_profile':1,'sketch_pair':2,'edge_sketch':1,'face_sketch':1,'faces_sketch':1}.get(item.pick,0)
    for index in range(count):
        selector=W.QComboBox()
        for entry in doc.features:
            if old and entry.id==old.id:
                break
            if isinstance(entry,F.SketchFeature) and not entry.suppressed:
                selector.addItem(entry.name,entry.id)
        if selector.count()<count:
            raise ValueError('Yeterli sayıda tamamlanmış eskiz yok.')
        source=old.sources[index] if old else selected[index] if index<len(selected) else 0
        match=selector.findData(source)
        selector.setCurrentIndex(match if match>=0 else selector.count()-count+index)
        form.addRow('Sketch' if count==1 else f'Profile {index+1}',selector)
        sketches.append(selector)
    if key=='ide':
        from .stamps import library,label
        from inventcraft.core.params import evaluate
        t=evaluate(doc.sheet_metal.thickness,doc.parameter_scope())
        from .tools import dimensions,OVAL_WIDTH,OVAL_LENGTH,PARAMETERS,variants
        all_rows=library(folder)
        current=old.settings['recipe'] if old else None
        if old and current.get('join') and old.settings.get('adapt'):
            all_rows=[current]+old.settings.get('variants',[])+all_rows
            current=next((r for r in variants(current,all_rows) if abs(r['t']-t)<1.e-6),current)
        rows=[r for r in all_rows if abs(r['t']-t)<1e-6]
        unique=[]
        for r in rows:
            if r not in unique:
                unique.append(r)
        rows=unique
        have={r['file'] for r in rows}
        for r in all_rows:
            if r['file'] not in have and not r.get('join'):
                rows.append(r)
                have.add(r['file'])
        if old and current not in rows:
            rows.append(current)
        if not rows:
            raise ValueError(f'{t:g} mm için doğrulanmış zımba bulunamadı.')
        tool=W.QComboBox()
        tool.setObjectName('recipe')
        tool.setMinimumWidth(315)
        tool.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        tool.addItems([label(row) for row in rows])
        if old:
            tool.setCurrentIndex(rows.index(current))
        form.addRow('Punch Tool',tool)
        hint=W.QLabel()
        hint.setWordWrap(True)
        def describe():
            row=rows[tool.currentIndex()]
            hint.setText(('Katalog ölçüsü · '+label(row))+(' · Formlu zımba. Açınımı ayrıca doğrulayın.' if row.get('join')
                        else f' · Parça {t:g} mm. Yalnız kesicinin izi kullanılır.' if abs(row['t']-t)>1.e-6 else ''))
            if row['file']=='obround.ide':
                hint.setText('Katalog ölçüleri (mm) · Genişlik '+', '.join(map(str,OVAL_WIDTH))+
                             ' · Boy '+', '.join(map(str,OVAL_LENGTH)))
        tool.currentIndexChanged.connect(describe)
        describe()
        form.addRow(hint)
    if key in ('unfold','across','flat_dxf','ide','pair','triple'):
        from . import tables
        method=W.QComboBox()
        method.setObjectName('table')
        original=tables.document_table(doc) if key not in ('pair','triple') else values.get('table')
        linked=key not in ('pair','triple') and tables.owner(doc) is not None
        recent=tables.last_method(doc) if key=='flat_dxf' else None
        if recent and recent!=original:
            method.addItem('Last feature · '+recent['name'],recent)
        if original:
            method.addItem(('IPT · ' if original.get('ipt') else 'Corner · ' if linked else 'Part · ')+original['name'],original)
        else:
            method.addItem('Part K Factor',None)
        previous=values.get('table')
        if previous and previous!=original and not linked:
            method.addItem('Saved · '+previous['name'],previous)
            method.setCurrentIndex(method.count()-1)
        try:
            library=tables.library(methods=True)
        except Exception as exc:
            library={}
            form.addRow('Tablo yüklenemedi',W.QLabel(str(exc)))
        for table_name,table_row in sorted(library.items()):
            method.addItem(table_name,table_row)
        if linked:
            method.setEnabled(False)
            method.setToolTip('Tabloyu değiştirmek için köşe unsurunu düzenleyin.')
        form.addRow('Unfold Method',method)
    for name,title,default in item.fields:
        if isinstance(default,tuple):
            field=ModelChoice(default)
            field.setCurrentText(values[name])
        elif isinstance(default,bool):
            field=W.QCheckBox()
            field.setChecked(values[name])
        else:
            field=W.QLineEdit(str(values[name]))
            field.setPlaceholderText('All' if name=='ids' else 'Value or expression')
            field.setClearButtonEnabled(True)
        field.setObjectName(name)
        form.addRow(FIELDS[title],field)
        controls[name]=field
    if key=='ide':
        measured=dimensions(rows[tool.currentIndex()])
        controls['display'].setToolTip('Export Flat DXF → Inventor 2017 önizlemesi. Kesim dosyası daima tam konturu içerir.')
        for i,code in enumerate(PARAMETERS):
            if code not in controls:
                field=W.QLineEdit()
                field.setObjectName(code)
                field.setClearButtonEnabled(True)
                field.setPlaceholderText('Value or expression')
                controls[code]=field
                form.addRow('Dimension',field)
            if i<len(measured):
                initial=f'{measured[i][1]:.12g}'
                if old and old.settings.get('custom'):
                    initial=values.get(code,initial)
                controls[code].setText(initial)
    if key=='transition':
        from . import duct,facets,rolled
        from inventcraft.core.params import evaluate
        summary=W.QLabel()
        summary.setObjectName('transition_summary')
        summary.setTextFormat(QtCore.Qt.PlainText)
        summary.setWordWrap(True)
        form.addRow(summary)

        def suggest():
            a,b=[doc.feature(w.currentData()).sketch for w in sketches]
            press=controls['output'].currentIndex()==1
            kind=controls['control'].currentData()
            def count(s):
                return [e.kind for e in s.entities.values() if not e.construction]
            profiles=(count(a),count(b))
            fan=['line']*5 in profiles and ['arc'] in profiles
            arc=profiles==(['arc'],['arc'])
            round_pair=profiles==(['circle'],['circle'])
            rounded=['line']*4 in profiles and ['circle'] in profiles
            lines=all(row and all(k=='line' for k in row) for row in profiles)
            for name,ok in [('converge',fan),('corner',rounded),('radius',True),
                            ('control',not lines),('limit',not lines and kind!='Sayı'),
                            ('count',not lines and kind=='Sayı')]:
                controls[name].setEnabled(press and ok)
            try:
                if sketches[0].currentData()==sketches[1].currentData():
                    raise ValueError('İki farklı eskiz seçin.')
                is_open=lines and facets.open_points(a) and facets.open_points(b)
                gap=controls['gap']
                gap.setEnabled(not (is_open or arc or fan))
                if not press:
                    if arc or round_pair:
                        return 'Düzgün geçiş · Eş merkezli kesitlerde Rulo aç kullanın.'
                    return 'Açınım ve büküm çizgileri için Abkant seçin.'
                scope=doc.parameter_scope()
                def size(key):
                    return E.positive(evaluate(controls[key].text().replace(',','.'),scope),key)
                if fan:
                    nodes,z=duct.profiles(a,b,dict(control=kind,converge=True),size,0.)
                    return f'Açık dikdörtgen ve yay · {len(nodes)-2} büküm · Kesim hattı için Export Flat DXF kullanın.'
                if is_open:
                    if len(profiles[0])!=len(profiles[1]):
                        raise ValueError('İki açık profilde aynı sayıda kenar gerekli.')
                    return f'Açık profiller · {len(profiles[0])-1} büküm · Aralık eskiz uçlarından alınır.'
                if arc:
                    params,sweep=facets.aligned(a,b,True)
                    n=facets.divisions(kind,size,max(params[-2:]),sweep)
                    return f'İki yay · {n} panel · {n-1} büküm'
                if round_pair and kind=='Sayı' and rolled.coaxial(a,b):
                    return f"İki daire · {size('count'):g} büküm · Açmak için yarık bırakın."
                if lines:
                    return 'İki dikdörtgen · 4 büküm · Açmak için yarık bırakın.'
                if rounded:
                    import math
                    n=facets.divisions(kind,size,(rolled.circle(a) or rolled.circle(b))[1],math.tau)
                    return f'Dikdörtgen ve daire · {max(8,4*math.ceil(n/4))} büküm'
                return 'Dilimleri iki paralel düzlemde tanımlayın.'
            except Exception as exc:
                return str(exc)[:150]

    def update():
        if key=='join_face':
            controls['arc_radius'].setEnabled(controls['transition'].currentData()=='Yay')
        if key=='contour_edge':
            joint=(len(old.refs) if old else len(window.viewport.selected_edges()))>1 and controls['span'].currentData()=='Tam kenar'
            controls['mitre'].setEnabled(joint)
            controls['seam'].setEnabled(joint and controls['mitre'].isChecked())
        if key=='flat_dxf':
            iv=controls['layout'].currentIndex()==1
            controls['centres'].setEnabled(iv)
            controls['backside'].setEnabled(iv)
            controls['ipt_radius'].setEnabled(iv and any(f.type_name.startswith('ipt_') for f in doc.features))
            controls['tangents'].setEnabled(iv and controls['bends'].isChecked())
            controls['mark'].setEnabled(not iv)
        if key=='ide':
            row=rows[tool.currentIndex()]
            dims=dimensions(row)
            method.setEnabled(not linked and controls['across_bends'].isChecked())
            choices=variants(row,all_rows)
            controls['adapt'].setEnabled(not row.get('join') or bool(choices))
            form.labelForField(controls['adapt']).setText('Link Form to Thickness' if row.get('join') else 'Adapt Tool to Thickness')
            if choices:
                gauges=', '.join(f'{v:g}' for v in sorted([row['t']]+[a['t'] for a in choices]))
                hint.setText(f"{row['file']} · Sac {t:g} mm · Doğrulanmış kalınlıklar (mm) · {gauges}")
                controls['adapt'].setToolTip('Diğer kalınlıklar parçaya gömülür. Sonradan katalog gerekmez.')
            else:
                controls['adapt'].setToolTip('')
            controls['custom'].setEnabled(bool(dims))
            active=bool(dims) and controls['custom'].isChecked()
            if active and row['file']!='obround.ide':
                hint.setText(f"{row['file']} · {len(dims)} düzenlenebilir ölçü · Sac {t:g} mm")
            elif not choices:
                describe()
            for code in ('wide','long'):
                field=controls[code]
                field.setCompleter(field._oval if row['file']=='obround.ide' else None)
            for i,code in enumerate(PARAMETERS):
                field=controls[code]
                form.setRowVisible(field,i<len(dims))
                field.setEnabled(active)
                if i<len(dims):
                    title=dims[i][0]
                    if '°' not in title:
                        title+=' (mm)'
                    label=form.labelForField(field)
                    label.setText(title)
                    label.setMinimumWidth(label.fontMetrics().horizontalAdvance(title)+6)
        if key=='triple':
            controls['round'].setEnabled(controls['mode'].currentData()=='Yarıçap')
        if key=='pair':
            i=controls['style'].currentIndex()
            controls['size'].setEnabled(i<=2)
            controls['location'].setEnabled(i<=1)
            controls['offset'].setEnabled(i<=1 and controls['location'].currentData()=='Özel')
        if key=='join_face':
            for name in ('relief','relief_depth'):
                controls[name].setEnabled(controls['relief_rule'].currentData()=='Özel')
        if key in ('bend','join_face'):
            choice=controls['choice'].currentData()
            controls['anchor'].setEnabled(choice!='İki kenar sabit')
            controls['radius'].setEnabled(choice!='Tam yarıçap')
            controls['angle'].setEnabled(choice=='Açı')
        if key=='overlap':
            open_seam=controls['mode'].currentIndex()==1
            controls['basis'].setEnabled(open_seam)
            controls['percent'].setEnabled(not open_seam)
            controls['flip'].setEnabled(not open_seam)
        if key=='normal_cut':
            controls['depth'].setEnabled(controls['mode'].currentIndex()==1)
        if key=='cut':
            extent=controls['mode'].currentData()
            controls['distance'].setEnabled(extent in ('Mesafe','Simetrik','İki yön'))
            controls['second'].setEnabled(extent=='İki yön')
            controls['extend'].setEnabled(extent in ('Yüze kadar','İki yüz arası'))
            controls['reverse'].setEnabled(extent in ('Kalınlık','Mesafe','Sonrakine','İki yön'))
        if key=='across':
            controls['depth'].setEnabled(controls['extent'].currentIndex()!=0)
        if key=='flange_span':
            limited=controls['datum'].currentData()=='Yüze kadar'
            controls['clearance'].setEnabled(limited)
            controls['height'].setEnabled(not limited)
        if key=='chamfer':
            controls['second'].setEnabled(controls['mode'].currentIndex()==1)
            controls['angle'].setEnabled(controls['mode'].currentIndex()==2)
            controls['flip'].setEnabled(controls['mode'].currentIndex()!=0)
        if key=='transition':
            summary.setText(suggest())
        if key=='roll':
            controls['custom'].setEnabled(controls['method'].currentIndex() in (2,3))
            controls['middle_bends'].setEnabled(controls['side'].currentData()=='Orta')
        if 'span' in controls:
            i=controls['span'].currentIndex()
            controls['first'].setEnabled(i in (0,2,4,5))
            controls['last'].setEnabled(i in (0,4))
            controls['width'].setEnabled(i in (1,2,5))
            for name in ('swap','end_style','remnant'):
                controls[name].setEnabled(i!=3)
            for name in ('relief','relief_depth'):
                controls[name].setEnabled(i!=3 and controls['end_style'].currentData()!='Yırtma')
    if key=='transition':
        for selector in sketches:
            selector.currentIndexChanged.connect(update)
        for field in ('limit','count'):
            controls[field].textChanged.connect(update)
    if key=='refold':
        from .picker import choose
        pick=W.QPushButton('Select Bends…')
        pick.setObjectName('pick_bends')
        pick.clicked.connect(lambda:choose(d,doc,old,controls['ids']))
        form.addRow(pick)
    if key=='contour_edge':
        controls['mitre'].toggled.connect(update)
    if key=='ide':
        for code,opts in [('wide',OVAL_WIDTH),('long',OVAL_LENGTH)]:
            completer=W.QCompleter([str(v) for v in opts],d)
            controls[code].setCompleter(completer)
            controls[code]._oval=completer
        def choose():
            row=rows[tool.currentIndex()]
            controls['adapt'].setChecked(not row.get('join') and abs(row['t']-t)>1.e-6)
            controls['custom'].setChecked(False)
            for code,(_,val) in zip(PARAMETERS,dimensions(row)):
                controls[code].setText(f'{val:.12g}')
            update()
        controls['across_bends'].toggled.connect(update)
        controls['custom'].toggled.connect(update)
        tool.currentIndexChanged.connect(choose)
        if not old:
            choose()
    def change_style():
        if 'style' in controls:
            kind=controls['style'].currentIndex()
            if kind>=2:
                controls['value1'].setText('Thickness')
                controls['value2'].setText('270' if kind==2 else '180')
            else:
                controls['value1'].setText('Thickness / 2')
                controls['value2'].setText('Thickness * 5')
    for name in ('mode','span','output','method','extent','control','datum','choice','end_style','relief_rule','transition'):
        if name in controls:
            controls[name].currentIndexChanged.connect(update)
    update()
    if key=='roll':
        from .rolled import section_info
        from inventcraft.core.params import evaluate
        hint=W.QLabel()
        hint.setObjectName('development')
        hint.setTextFormat(QtCore.Qt.PlainText)
        hint.setWordWrap(True)
        form.addRow(hint)
        def measure():
            try:
                q={key:(field.currentData() if isinstance(field,W.QComboBox) else
                        field.isChecked() if isinstance(field,W.QCheckBox) else field.text().replace(',','.'))
                   for key,field in controls.items()}
                scope=doc.parameter_scope()
                t=evaluate(doc.sheet_metal.thickness,scope)
                kf=evaluate(doc.sheet_metal.k_factor,scope)
                sk=doc.feature(sketches[0].currentData()).sketch
                def size(key):
                    return E.positive(evaluate(q[key],scope),key)
                _,info=section_info(sk,q,t,size,kf)
                text=f"Nötr R {info['neutral']:.3f} mm · Boy {info['developed']:.3f} mm"
                if info['closed']:
                    text+=' · Yarık öncesi'
                if info.get('section') and q['method']=='K faktörü':
                    text+=' · Çoklu kesitte merkez kullanılır.'
                hint.setText(text)
            except Exception as exc:
                hint.setText(str(exc)[:140])
        timer=QtCore.QTimer(d)
        timer.setSingleShot(True)
        timer.timeout.connect(measure)
        def refresh():
            timer.start(180)
        for field in [*controls.values(),sketches[0]]:
            if isinstance(field,W.QComboBox):
                field.currentIndexChanged.connect(refresh)
            elif isinstance(field,W.QCheckBox):
                field.toggled.connect(refresh)
            else:
                field.textChanged.connect(refresh)
        controls['side'].currentIndexChanged.connect(update)
        d.finished.connect(lambda *_: timer.stop())
        measure()
    if key=='ide':
        from .punch_preview import attach
        attach(d,controls,tool,rows,t,doc)
    if key=='flat_dxf':
        controls['bends'].toggled.connect(update)
        controls['layout'].currentIndexChanged.connect(update)
    if key=='hem_span':
        controls['style'].currentIndexChanged.connect(change_style)
    if key=='pair':
        controls['style'].currentIndexChanged.connect(update)
        controls['location'].currentIndexChanged.connect(update)
    if d.exec()!=W.QDialog.Accepted:
        return None
    for name,c in controls.items():
        if isinstance(c,W.QComboBox):
            values[name]=c.currentData()
        elif isinstance(c,W.QCheckBox):
            values[name]=c.isChecked()
        else:
            values[name]=c.text().strip() if name=='ids' else c.text().strip().replace(',','.')
    if key=='ide':
        values['recipe']=rows[tool.currentIndex()]
        values.pop('variants',None)
        if values['recipe'].get('join') and values['adapt']:
            values['variants']=variants(values['recipe'],all_rows)
        for code in PARAMETERS[max(2,len(dimensions(values['recipe']))):]:
            values.pop(code,None)
    if key in ('unfold','across','flat_dxf','ide','pair','triple'):
        values['table']=None if linked and key!='flat_dxf' else method.currentData()
    return values,[s.currentData() for s in sketches]


def run(ctx,key,mode,folder):
    window=ctx.window
    try:
        if key=='providers':
            return preferences(window,mode,folder)
        if ctx.kind!='part' or window.editor.active or window.flat_mode or window._active_dialog:
            raise ValueError('Katlı parça görünümüne dönün. Açık eskizi veya komutu önce bitirin.')
        doc=window.document
        if key=='rule':
            from .rules import dialog
            return dialog(window)
        if key=='migrate':
            from .migration import dialog
            return dialog(window)
        old=None
        if key=='edit':
            ids=window.browser.selected_feature_ids()
            if len(ids)!=1:
                raise ValueError('Model ağacından bir unsur seçin.')
            old=doc.feature(ids[0])
            if getattr(old,'type_name','')!=E.PlusFeature.type_name:
                return window.edit_feature(ids[0])
            key=old.kind
        if key=='contour_edge':
            from .contour_dialog import show
            return show(window,old)
        if key=='skin':
            from .skin import dialog
            return dialog(window,old)
        if not old and key in ('round','chamfer'):
            from .corner_palette import open_palette
            open_palette(window,key)
            return
        pick=TASKS[key].pick
        picks=[]
        if not old and pick in ('edges','edge_sketch','face','faces','optional_faces','face_sketch','faces_sketch'):
            picks=window.viewport.selected_edges() if pick.startswith('edge') else window.viewport.selected_faces()
            if not picks and pick!='optional_faces':
                raise ValueError(TASKS[key].help)
        if key=='join_face':
            picks=window.viewport.selected_edges()
        if key=='cut':
            picks=window.viewport.selected_faces()
        if old and key=='round' and old.settings.get('groups'):
            from .corner_palette import edit_groups
            answer=edit_groups(window,old)
        else:
            answer=settings(window,key,old,folder)
        if answer is None:
            return
        if window.document is not doc:
            raise ValueError('Etkin parça değişti. İşlem iptal edildi.')
        values,sources=answer
        if key=='flat_dxf':
            from .develop import export_dialog
            return export_dialog(window,doc,folder=folder,**values)
        if old:
            item=F.Feature.from_dict(old.to_dict())
            item.settings=values
            if sources:
                item.sources=sources
            if key=='ide' and (item.sources!=old.sources or values['flip']!=old.settings['flip']
                               or not old.anchors.get('skin') or not values.get('adapt') or not values['recipe'].get('join')):
                from .stamps import bind
                bind(item,doc.feature(item.sources[0]))
        else:
            limits=window.viewport.selected_faces() if key in ('flange_span','hem_span','contour_edge') else ()
            item=E.make(doc,key,picks,sources,limits=limits,**values)
        try:
            E.commit(doc,item,old.id if old else 0)
        finally:
            window.rebuild()
        window.viewport.fit_all()
        ctx.say(TASKS[key].title+' uygulandı. Ctrl+Z ile geri alabilirsiniz.')
    except Exception as exc:
        W.QMessageBox.warning(window,'Sheet Metal +',str(exc))
