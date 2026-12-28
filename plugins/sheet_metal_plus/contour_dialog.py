"""Contour Flange palette. Selection is live, geometry changes only on OK/Apply."""
from PySide6 import QtCore as C, QtWidgets as W
from inventcraft.core import features as F
from . import engine as E, rules, tables
from .contours import path
from .contour_shape import outer_edges, verify
from .contour_icons import icon

STYLE="""
QDialog#smp_contour, QWidget#extent { background: #efefef; }
QWidget { color: #001333; font: 12px "Segoe UI"; }
QWidget:disabled { color: #999; }
QTabWidget::pane { background:#f9f9f9; border:1px solid #ddd; top:-1px; }
QTabBar::tab { background:#f3f3f3; border:1px solid #ddd; padding:1px 5px; min-height:16px; }
QTabBar::tab:selected { background:#f9f9f9; border-bottom-color:#f9f9f9; }
QWidget#page { background:#f9f9f9; }
QGroupBox { background:transparent; border-radius:0; border:1px solid #dcdcdc; margin-top:6px; }
QGroupBox::title { subcontrol-origin:margin; left:6px; padding:0 2px; }
QLabel { border:none; background:transparent; padding:0; }
QPushButton { min-width:0; min-height:0; background:#fdfdfd; border:1px solid #c4c4c4; border-radius:4px; padding:0; }
QPushButton[art="true"] { border-radius:3px; border-color:#bcbcbc; }
QPushButton:default { border-color:#0067c0; }
QPushButton:hover { border-color:#1387d6; background:#e5f3ff; }
QPushButton:checked, QPushButton:pressed { border-color:#0078d7; background:#c4e4ff; }
QPushButton:disabled { background:#f3f3f3; border-color:#e4e4e4; }
QPushButton::menu-indicator { image:none; width:0; }
QPushButton[link="true"]:disabled { color:#487eaa; }
QPushButton[link="true"] { border:none; background:white; color:#006bd6; }
QLineEdit, QComboBox { border-radius:0; background:white; border:1px solid #ddd; padding:0 2px; min-height:0; }
QComboBox:editable { padding:0; }
QComboBox::drop-down { width:15px; background:#eee; border:0; }
QComboBox QLineEdit { border:none; }
QComboBox:disabled, QLineEdit:disabled { background:#fafafa; color:#737373; }
QFrame#edges { background:white; border:1px solid #89909b; }
QCheckBox { background:transparent; }
"""
SPANS=[('Full Edge','Tam kenar'),('Distance','Başlangıç ve genişlik'),
       ('Centered','Ortala'),('Offset','İki uçtan'),
       ('Between Faces','Yüzler arasında'),('From Face','Yüzden genişlik')]
SIDES=('Dış','İç','Orta')
DIRS=('positive','negative','symmetric')


def place(widget,x,y,w,h):
    widget.setGeometry(x,y,w,h)
    return widget


def label(parent,text,x,y,w=100,h=18):
    return place(W.QLabel(text,parent),x,y,w,h)


def button(parent,text,x,y,w,h,fn=None,art=None,tip=''):
    b=place(W.QPushButton(text,parent),x,y,w,h)
    b.setFixedSize(w,h)
    b.setAutoDefault(False)
    if art:
        b.setProperty('art',True)
        b.setObjectName(art)
        b.setIcon(icon(art))
        b.setIconSize(C.QSize(w-4,h-4))
    if fn:
        b.clicked.connect(fn)
    b.setToolTip(tip)
    b.setAccessibleName(tip or text)
    return b


def choices(parent,rows,selected):
    group=W.QButtonGroup(parent)
    for key,art,x,y,size,tip in rows:
        b=button(parent,'',x,y,size,size,art=art,tip=tip)
        b.setCheckable(True)
        b.setProperty('key',key)
        group.addButton(b)
        b.setChecked(key==selected)
    return group


def value(group):
    return group.checkedButton().property('key')


class Contour(W.QDialog):
    def __init__(self,win,old):
        super().__init__(win)
        self.win,self.doc,self.old=win,win.document,old
        self.setObjectName('smp_contour')
        self.setWindowTitle('Contour Flange')
        self.setWindowFlag(C.Qt.WindowContextHelpButtonHint,False)
        self.setAttribute(C.Qt.WA_DeleteOnClose)
        self.setStyleSheet(STYLE)
        self.mode=None
        self.expanded=True
        self.edges=[] if old else list(win.viewport.selected_edges())
        self.limits=[]
        self.bodies=[b.name for b in self.doc.bodies if b.valid]
        p=E.defaults('contour_edge')
        rules.seed(self.doc,'contour_edge',p)
        p.update(width='25 mm',span='Tam kenar',skin='İç',direction='positive',
                 extension='perpendicular',operation='edge' if self.edges else 'new',
                 table=None,body=self.bodies[0] if len(self.bodies)==1 else '')
        if old:
            p.update(operation='edge')
            p.update(old.settings)
        self.p=p
        self.fields={}
        self.tabs=place(W.QTabWidget(self),10,8,341,260)
        self.tabs.setUsesScrollButtons(False)
        for title in ('Shape','Unfold Options','Bend','Corner'):
            page=W.QWidget()
            page.setObjectName('page')
            self.tabs.addTab(page,title)
        self.shape(self.tabs.widget(0))
        self.options()
        button(self,'?',10,280,21,21,self.help,tip='Contour Flange Help')
        self.ok=button(self,'OK',52,280,74,21,lambda:self.submit(True))
        self.ok.setDefault(True)
        button(self,'Cancel',133,280,74,21,self.reject)
        self.apply=button(self,'Apply',214,280,74,21,lambda:self.submit(False))
        self.more=button(self,'<<',313,280,23,21,self.toggle)
        place(W.QFrame(self),0,313,352,1).setStyleSheet('background:#ccc')
        self.width_panel()
        self.message=label(self,'',10,474,332,56)
        self.message.setWordWrap(True)
        self.message.setStyleSheet('color:#a20d0d')
        self.message.hide()
        self.update_ui()
        win.viewport.selection_changed.connect(self.selection)
        self.ghost=None
        self.delay=C.QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.preview)
        self.finished.connect(self.release)
        for group in (self.offset,self.ext,self.width_dir):
            group.buttonClicked.connect(self.schedule)
        for w in self.fields.values():
            (w.toggled if isinstance(w,W.QCheckBox) else w.textChanged).connect(self.schedule)
        self.radius.currentTextChanged.connect(self.schedule)
        self.relief.currentIndexChanged.connect(self.schedule)
        self.schedule()

    def shape(self,page):
        p=self.p
        profile=button(page,'',22,21,24,24,art='profile',tip='Select an open sketch')
        self.profile_text=label(page,'Profile',52,24,80)
        menu=W.QMenu(profile)
        profile.setMenu(menu)
        ids=self.win.browser.selected_feature_ids()
        self.sid=self.old.sources[0] if self.old else None
        candidates=[]
        for f in self.doc.features:
            if f is self.old:
                break
            if not isinstance(f,F.SketchFeature) or f.suppressed:
                continue
            try:
                path(f.sketch,False)
            except ValueError:
                continue
            candidates.append(f)
            menu.addAction(f'{f.name}  (#{f.id})',lambda checked=False,item=f:self.choose(item))
        if candidates:
            chosen=next((f for f in candidates if f.id in ids),candidates[-1])
            if not self.old:
                self.sid=chosen.id
            current=self.doc.feature(self.sid)
            if current and len(candidates)>1:
                self.choose(current)
            if current:
                profile.setToolTip('Profile: '+str(current.name))
        else:
            menu.addAction('Finish an open profile sketch first').setEnabled(False)
        self.solid=button(page,'',22,62,24,24,art='solid',tip='Select a solid')
        self.solid_text=label(page,'Solids',52,65,80)
        menu=W.QMenu(self.solid)
        self.solid.setMenu(menu)
        for name in self.bodies:
            menu.addAction(name,lambda checked=False,n=name:self.choose_body(n))
        place(W.QFrame(page),134,19,45,76).setStyleSheet('border:1px solid #dedede')
        self.ops=choices(page,[('join','join',142,26,28,'Join'),
                               ('new','new',142,59,28,'New Solid')],
                         'new' if p['operation']=='new' else 'join')
        self.ops.buttonClicked.connect(self.operation)
        place(W.QGroupBox('Bend',page),201,10,136,101)
        label(page,'Radius',210,28)
        self.radius=place(W.QComboBox(page),210,49,120,20)
        self.radius.setEditable(True)
        self.radius.setInsertPolicy(W.QComboBox.NoInsert)
        self.radius.addItems(list(dict.fromkeys(['BendRadius','Thickness']+
                                  list(self.doc.parameter_scope()))))
        self.radius.setCurrentText(p['radius'])
        self.radius.setToolTip('Bend Radius or expression')
        self.ext=choices(page,[('aligned','aligned',273,81,24,'Extend bend aligned to side faces (one full edge)'),
                               ('perpendicular','perpendicular',306,81,24,'Extend bend perpendicular to edge')],
                         p['extension'])
        place(W.QGroupBox('Edges',page),14,118,170,89)
        self.edge=button(page,'',21,142,24,24,lambda:self.pick('edge'),art='edge',tip='Pick edges (Ctrl for multiple)')
        self.loop=button(page,'',21,175,24,24,lambda:self.pick('loop'),art='loop',tip='Pick a planar face for its outer loop')
        frame=place(W.QFrame(page),57,132,117,68)
        frame.setObjectName('edges')
        label(frame,'Edges',2,4,113).setAlignment(C.Qt.AlignCenter)
        self.count=button(frame,'',3,25,111,18,self.clear_edges,tip='Clear the edge selection')
        self.add=button(frame,'Click to add',3,43,111,18,lambda:self.pick('edge'))
        for b in (self.count,self.add):
            b.setProperty('link',True)
        place(W.QGroupBox('Offset Direction',page),201,138,136,69)
        self.offset=choices(page,[(k,'offset'+str(i+1),x,167,24,t) for i,(k,x,t) in
                         enumerate(zip(SIDES,(243,274,306),('Default','Flipped','Both Sides')))],p['skin'])
        if p['skin'] not in SIDES:
            self.offset.buttons()[1].setChecked(True)
            self.offset.buttonClicked.connect(lambda:self.p.update(skin=value(self.offset)))

    def options(self):
        p=self.p
        unfold,bend,corner=[self.tabs.widget(i) for i in (1,2,3)]
        label(unfold,'Unfold Rule',15,12)
        self.rule=place(W.QComboBox(unfold),15,34,300,23)
        self.rule.addItem('Follow Defaults',None)
        self.rule.addItem('Custom K Factor','custom')
        rule=p['table'] or {}
        try:
            methods=tables.library(methods=True)
        except Exception:
            methods={}
        if rule:
            if rule.get('method')=='k':
                self.rule.setCurrentIndex(1)
            else:
                methods[rule['name']]=rule
        for name,data in methods.items():
            self.rule.addItem(name,data)
            if data==rule:
                self.rule.setCurrentIndex(self.rule.count()-1)
        label(unfold,'K Factor',15,69)
        self.factor=place(W.QLineEdit(str(rule.get('factor','0.44')),unfold),125,69,190,22)
        self.rule.currentIndexChanged.connect(self.update_ui)
        label(unfold,'Controls flat pattern, Unfold and DXF. Save the part and update drawing views. '
              'A corner rule takes precedence.',15,104,300,72).setWordWrap(True)
        self.relief=place(W.QComboBox(bend),156,14,155,22)
        label(bend,'Relief Shape',15,15,138)
        for title,key in [('Straight','Düz'),('Round','Yuvarlak'),('Tear','Yırtma')]:
            self.relief.addItem(title,key)
        self.relief.setCurrentIndex(self.relief.findData(p['end_style']))
        for page,key,title,y in [(bend,'relief','Relief Width',46),(bend,'relief_depth','Relief Depth',78),
                                 (bend,'remnant','Minimum Remnant',110),(corner,'seam','Miter Gap',49)]:
            label(page,title,15,y,138)
            self.fields[key]=place(W.QLineEdit(p[key],page),156,y,155,22)
        for page,key,title,y in [(bend,'reverse','Reverse Profile',146),(bend,'flip','Flip Face',176),
                                 (corner,'mitre','Auto-Miter',15)]:
            self.fields[key]=place(W.QCheckBox(title,page),15,y,288,22)
            self.fields[key].setChecked(p[key])
        self.fields['mitre'].toggled.connect(self.update_ui)
        label(corner,'Select adjacent full edges to enable Auto-Miter.',15,92,300,46).setWordWrap(True)

    def width_panel(self):
        p=self.p
        self.panel=place(W.QGroupBox('Width Extents',self),9,320,233,150)
        box=self.panel
        label(box,'Type',11,16)
        self.span=place(W.QComboBox(box),11,35,210,20)
        for text,key in SPANS:
            self.span.addItem(text,key)
        self.span.setCurrentIndex(self.span.findData(p['span']) if self.nedges() else 1)
        label(box,'Distance',11,61)
        self.fields['width']=place(W.QLineEdit(p['width'],box),11,80,210,21)
        self.width_dir=choices(box,[(d,'width'+str(i+1),11+i*27,114,26,t)
                                    for i,(d,t) in enumerate(zip(DIRS,('Direction 1','Direction 2','Symmetric')))],
                               p['direction'])
        self.extras=[]
        for name,title,y in [('first','Start Offset',16),('last','End Offset',61)]:
            self.extras.append(label(box,title,228,y))
            self.fields[name]=place(W.QLineEdit(p[name],box),228,y+19,94,21)
            self.extras.append(self.fields[name])
        self.fields['swap']=place(W.QCheckBox('Reverse Edge',box),11,114,116,23)
        self.pick_limit=button(box,'Select Faces',137,114,111,23,lambda:self.pick('limits'))
        self.span.currentIndexChanged.connect(self.update_ui)

    def choose(self,f):
        self.sid=f.id
        self.schedule()
        self.profile_text.setToolTip(f.name)
        self.profile_text.setText(self.fontMetrics().elidedText(f.name,C.Qt.ElideRight,78))

    def choose_body(self,name):
        self.p['body']=name
        self.schedule()
        self.solid_text.setText(self.fontMetrics().elidedText(name,C.Qt.ElideRight,78))
        self.solid_text.setToolTip(name)

    def nedges(self):
        return len(self.old.refs) if self.old else len(self.edges)

    def update_ui(self):
        self.schedule()
        n=self.nedges()
        attached=n>0
        join=value(self.ops)=='join'
        for b in self.ops.buttons():
            b.setEnabled(not self.old and (b.property('key')=='new' or bool(self.bodies)))
        self.solid.setEnabled(bool(self.bodies) and join and not self.old)
        for b in (self.edge,self.loop,self.add,self.count):
            b.setEnabled(bool(self.bodies) and not self.old)
        self.count.setText(f'{n} Selected')
        self.span.setEnabled(attached)
        if not attached and self.span.currentIndex()!=1:
            self.span.setCurrentIndex(1)
        self.panel.setFixedWidth(333 if attached else 233)
        span=self.span.currentData()
        partial=attached and span!='Tam kenar'
        for w in self.extras:
            w.setVisible(attached)
        self.fields['first'].setEnabled(span in ('İki uçtan','Başlangıç ve genişlik',
                                                  'Yüzler arasında','Yüzden genişlik'))
        self.fields['last'].setEnabled(span in ('İki uçtan','Yüzler arasında'))
        self.fields['width'].setEnabled(not attached or span in ('Ortala','Başlangıç ve genişlik','Yüzden genişlik'))
        self.fields['swap'].setVisible(attached)
        self.fields['swap'].setEnabled(span in ('İki uçtan','Başlangıç ve genişlik','Yüzden genişlik'))
        self.pick_limit.setVisible(attached and span in ('Yüzler arasında','Yüzden genişlik'))
        self.pick_limit.setEnabled(not self.old)
        # Edits reuse the references captured before this feature existed.
        for idx,needed in ((4,2),(5,1)):
            self.span.model().item(idx).setEnabled(n==1 and (not self.old or len(self.old.limits)==needed))
        if self.mode=='limits' and span not in ('Yüzler arasında','Yüzden genişlik'):
            self.release()
            self.limits=[]
            self.note('')
        self.pick_limit.setText(f'Faces ({len(self.old.limits) if self.old else len(self.limits)})')
        for b in self.width_dir.buttons():
            b.setVisible(not attached)
        self.relief.setEnabled(partial)
        for key in ('relief','relief_depth','remnant'):
            self.fields[key].setEnabled(partial)
        self.fields['flip'].setEnabled(attached)
        self.add.setText('Click to add' if not self.old else 'Locked')
        self.add.setToolTip('Select edges' if not self.old else 'Edit uses the original references.')
        self.fields['mitre'].setEnabled(n>1 and not partial)
        self.fields['seam'].setEnabled(self.fields['mitre'].isEnabled() and self.fields['mitre'].isChecked())
        self.factor.setEnabled(not tables.owner(self.doc) and self.rule.currentData()=='custom')
        self.rule.setEnabled(not tables.owner(self.doc))
        self.resize_panel()

    def toggle(self):
        self.expanded=not self.expanded
        self.panel.setVisible(self.expanded)
        self.more.setText('<<' if self.expanded else '>>')
        self.resize_panel()

    def resize_panel(self):
        h=474 if self.expanded else 313
        self.message.move(10,h)
        if not self.message.isHidden():
            self.message.setFixedHeight(max(56,self.message.heightForWidth(332)+6))
        self.setFixedSize(352,h+(0 if self.message.isHidden() else self.message.height()+4))

    def note(self,text):
        self.message.setText(text)
        self.message.setToolTip(text)
        self.message.setVisible(bool(text))
        self.resize_panel()

    def help(self):
        self.note('Select an open sketch. Pick New Solid or Join. For an attached flange pick edges or a face loop. Click the selection count to clear.')

    def operation(self):
        if value(self.ops)=='new':
            self.clear_edges()
        self.update_ui()

    def release(self):
        self.erase()
        if self.mode:
            self.mode=None
            if self.win.document is self.doc:
                self.win.set_pick_mode(None)

    def clear_edges(self):
        self.release()
        self.edges=[]
        self.limits=[]
        self.note('')
        self.span.setCurrentIndex(1)
        self.update_ui()

    def pick(self,mode):
        if self.win.document is not self.doc:
            return self.note('Return to the original part.')
        self.erase()
        self.mode=None
        self.win.viewport.clear_selection()
        if mode=='limits':
            self.limits=[]
            self.update_ui()
        self.win.set_pick_mode('edge' if mode=='edge' else 'face')
        self.mode=mode
        self.note({'edge':'Select edges. Hold Ctrl for multiple edges.',
                   'loop':'Pick a planar face with straight outer edges.',
                   'limits':'Select the limiting face or Ctrl-select two faces.'}[mode])

    def selection(self):
        if not self.mode or self.win.document is not self.doc:
            return
        v=self.win.viewport
        try:
            if self.mode=='limits':
                self.limits=list(v.selected_faces())
            else:
                if self.mode=='loop':
                    faces=v.selected_faces()
                    self.edges=[]
                    if faces:
                        self.edges=outer_edges(faces[-1])
                else:
                    self.edges=list(v.selected_edges())
                if self.edges:
                    self.ops.buttons()[0].setChecked(True)
                    if not self.span.isEnabled():
                        self.span.setCurrentIndex(0)
            self.note('')
        except Exception as exc:
            self.note(str(exc))
        self.update_ui()

    def schedule(self):
        if hasattr(self,'delay'):
            self.delay.start(130)

    def erase(self):
        self.delay.stop()
        if self.ghost is not None:
            self.win.viewport.erase([self.ghost])
            self.ghost=None
            self.win.viewport.redraw()

    def preview(self):
        self.erase()
        if not self.isVisible() or self.old or self.win._active_dialog:
            return
        try:
            # Build on temporary body records. No feature or undo entry is added.
            item=self.candidate()
            ctx=F.BuildContext(self.doc.parameter_scope())
            ctx.bodies=[F.Body(b.name,b.shape) for b in self.doc.bodies if b.valid]
            ctx.sketches[self.sid]=self.doc.feature(self.sid).sketch
            item.build(ctx)
            changed=[b for b in ctx.live if not any(b.shape.IsSame(x.shape) for x in self.doc.bodies if x.valid)]
            if len(changed)==1:
                self.ghost=self.win.viewport.draw_ghost(changed[0].shape,'#218ee4',.64)
                self.win.viewport.redraw()
        except Exception:
            # Partially typed expressions and incomplete picks are normal here.
            # Submit runs the same validation and reports the full error.
            return

    def candidate(self):
        if (self.doc is not self.win.document or self.win.editor.active or
                self.win.flat_mode or self.win._active_dialog):
            raise ValueError('Return to this folded part and finish the active sketch.')
        if not self.sid:
            raise ValueError('Finish an open profile sketch before starting Contour Flange.')
        if self.mode in ('edge','loop') and not self.nedges():
            raise ValueError('Select an edge or click the selection count to leave edge selection.')
        p=dict(self.p)
        for key,w in self.fields.items():
            p[key]=w.isChecked() if isinstance(w,W.QCheckBox) else w.text().strip()
        p.update(radius=self.radius.currentText().strip(),span=self.span.currentData(),
                 direction=value(self.width_dir),end_style=self.relief.currentData(),
                 operation='edge' if self.nedges() else value(self.ops),
                 table=self.rule.currentData(),extension=value(self.ext))
        if p['skin'] in SIDES:
            p['skin']=value(self.offset)
        if p['operation']!='edge' and p['extension']=='aligned':
            raise ValueError('Select a full edge for Aligned, or use the right bend extension for a free profile.')
        if p['table']=='custom':
            factor=float(self.factor.text().replace(',','.'))
            p['table']=dict(name=f'K {factor}',method='k',factor=factor)
        need={'Yüzler arasında':2,'Yüzden genişlik':1}.get(p['span'],0)
        limits=self.limits if need else []
        if need and need!=(len(self.old.limits) if self.old else len(limits)):
            raise ValueError(f'Select {need} limiting face(s).')
        if self.old:
            original=self.doc.feature(self.old.id)
            if not original or original.to_dict()!=self.old.to_dict():
                raise ValueError('The feature changed. Reopen Contour Flange.')
            item=F.Feature.from_dict(original.to_dict())
            item.settings=p
            item.sources=[self.sid]
            if not need:
                item.limits=E.RefSet()
                item.anchors={k:v for k,v in item.anchors.items() if k!='faces'}
            if not self.nedges():
                verify(self.doc,p,[],[])
            elif p['extension']=='aligned' and (self.nedges()!=1 or p['span']!='Tam kenar'):
                raise ValueError('Aligned extension requires a single full edge.')
            if p['table'] and p['table'].get('method')=='k' and not 0<float(p['table']['factor'])<1:
                raise ValueError('K Factor must be between 0 and 1.')
        else:
            item=E.make(self.doc,'contour_edge',self.edges,[self.sid],limits=limits,**p)
        return item

    def submit(self,close):
        try:
            item=self.candidate()
            self.release()
            try:
                E.commit(self.doc,item,self.old.id if self.old else 0)
            except Exception:
                if self.edges and not self.old:
                    self.clear_edges()
                raise
            finally:
                self.win.rebuild()
            self.old=item
            self.p=dict(item.settings)
            self.win.viewport.fit_all()
            if close:
                self.accept()
            else:
                self.update_ui()
                self.note('')
        except Exception as exc:
            self.note(str(exc))


def show(win,old=None):
    for dialog in win.findChildren(W.QDialog,'smp_contour'):
        if dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return
    dialog=Contour(win,old)
    dialog.show()
