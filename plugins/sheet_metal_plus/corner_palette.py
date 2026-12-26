"""Nonmodal corner palette. The part changes only when applying a transaction."""
from PySide6 import QtCore as C,QtWidgets as W
from inventcraft.core import kernel as k, features as F
from inventcraft.core.params import evaluate
from . import engine as E,geometry as g,corner_sets as sets
from .labels import ModelChoice, FIELDS
from .catalog import TASKS

_positions={}


class Palette(W.QDialog):
    def __init__(self,window,key):
        super().__init__(window,C.Qt.Tool)
        self.setAttribute(C.Qt.WA_DeleteOnClose)
        self.setObjectName('sac_corner_palette')
        self.host=window
        self.key=key
        self.doc=window.document
        self.view=window.viewport
        self.prior=self.view.selection_mode
        self.base=self.doc.shape
        self.busy=False
        self.groups=[]
        self.setWindowTitle('Sheet Metal +   •   '+TASKS[key].title)
        self.setMinimumWidth(382)
        self.setSizeGripEnabled(True)
        outer=W.QVBoxLayout(self)
        outer.setSpacing(12)
        outer.setContentsMargins(16,15,16,14)
        self.status=W.QLabel()
        self.status.setTextFormat(C.Qt.PlainText)
        font=self.status.font()
        font.setBold(True)
        font.setPointSize(11)
        self.status.setFont(font)
        outer.addWidget(self.status)
        note=W.QLabel('Kalınlık kenarlarını seçin. Ctrl ile seçim ekleyin. '+
                ('Aynı unsurda farklı yarıçaplar için her seçimi gruba ekleyin.' if key=='round' else
                 'İki uzaklık veya açılı pah için ölçünün başlayacağı uzun kenarı da seçebilirsiniz.'))
        note.setWordWrap(True)
        outer.addWidget(note)
        form=W.QFormLayout()
        self.controls={}
        for name,title,default in TASKS[key].fields:
            if isinstance(default,tuple):
                c=ModelChoice(default)
                c.currentIndexChanged.connect(self.refresh)
            elif isinstance(default,bool):
                c=W.QCheckBox()
            else:
                c=W.QLineEdit(default)
                c.setClearButtonEnabled(True)
            c.setObjectName(name)
            form.addRow(FIELDS[title],c)
            self.controls[name]=c
        outer.addLayout(form)
        def button(row,name,title,slot):
            b=W.QPushButton(title)
            b.setObjectName(name)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
            return b
        if key=='round':
            row=W.QHBoxLayout()
            outer.addLayout(row)
            button(row,'by_feature','Select by Feature',self.by_feature)
            button(row,'add_group','Add to Group',self.add_group)
            self.table=W.QTableWidget(0,2)
            self.table.setHorizontalHeaderLabels(['Corners','Radius (mm)'])
            self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
            self.table.setSelectionBehavior(W.QTableView.SelectRows)
            self.table.setMaximumHeight(148)
            self.table.setMinimumHeight(115)
            outer.addWidget(self.table)
            self.remove=button(outer,'remove_group','Remove Group',self.remove_group)
        self.info=W.QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(C.Qt.PlainText)
        outer.addWidget(self.info)
        row=W.QHBoxLayout()
        row.addStretch(1)
        outer.addLayout(row)
        self.ok=button(row,'finish','OK',lambda:self.submit(True))
        self.ok.setDefault(True)
        self.apply=button(row,'repeat','Apply',lambda:self.submit(False))
        button(row,'close_palette','Close',self.reject)
        self.view.set_selection_mode('edge')
        self.view.selection_changed.connect(self.refresh)
        self.finished.connect(self.cleanup)
        timer=C.QTimer(self)
        timer.timeout.connect(self.guard)
        timer.start(200)
        self.timer=timer
        if key in _positions:
            self.restoreGeometry(_positions[key])
        else:
            self.adjustSize()
            start=self.view.mapToGlobal(C.QPoint(18,22))
            area=window.screen().availableGeometry()
            self.move(max(area.left(),min(start.x(),area.right()-self.width()-14)),
                      max(area.top(),min(start.y(),area.bottom()-self.height()-50)))
        self.refresh()

    def guard(self):
        if self.busy:
            return False
        if (self.host.document is not self.doc or self.host.editor.active or self.host.flat_mode
            or self.host._active_dialog or not self.host.in_part or self.doc.shape is not self.base):
            self.reject()
            return False
        return True

    def cleanup(self,*_):
        self.timer.stop()
        self.view.selection_changed.disconnect(self.refresh)
        _positions[self.key]=self.saveGeometry()
        if self.host.document is self.doc and self.view.selection_mode=='edge' and not self.host.editor.active and not self.host._active_dialog:
            self.view.set_selection_mode(self.prior)

    def parameters(self):
        return {key:(c.currentData() if isinstance(c,W.QComboBox) else
                c.isChecked() if isinstance(c,W.QCheckBox) else c.text().strip().replace(',','.'))
                for key,c in self.controls.items()}

    def selection(self):
        edges=list(self.view.selected_edges())
        walls=[]
        if edges and self.key=='chamfer' and self.controls['mode'].currentIndex():
            t=evaluate(self.doc.sheet_metal.thickness,self.doc.parameter_scope())
            long=[e for e in edges if abs(k.edge_length(e)-t)>max(1.e-5,1.e-5*t)]
            if long:
                if len(long)!=1 or len(edges)==1:
                    raise ValueError('Tek ölçü kenarı ve ona komşu köşeleri seçin.')
                edges=[e for e in edges if not e.IsSame(long[0])]
                walls=[sets.reference(self.base,edges,long[0])]
        if edges:
            g.corner(self.base,edges,evaluate(self.doc.sheet_metal.thickness,self.doc.parameter_scope()))
            if any(e.IsSame(x) for group in self.groups for x in group for e in edges):
                raise ValueError('Seçilen köşe bir grupta zaten var.')
        return edges,walls

    def refresh(self,*_):
        if self.busy:
            return
        if self.key=='chamfer':
            mode=self.controls['mode'].currentIndex()
            self.controls['second'].setEnabled(mode==1)
            self.controls['angle'].setEnabled(mode==2)
            self.controls['flip'].setEnabled(bool(mode))
        else:
            self.table.setVisible(bool(self.groups))
            self.remove.setVisible(bool(self.groups))
        try:
            picks,walls=self.selection()
            n=sum(map(len,self.groups))
            self.status.setText(f'{len(picks)} köşe seçili'+(f'   ·   {n} köşe grupta' if n else '')+
                                ('   ·   Ölçü kenarı seçildi' if walls else ''))
            self.info.setText('Apply ile aynı ölçülerle devam edin. Her işlem ayrı geri alınır.')
            active=bool(picks or self.groups)
        except Exception as exc:
            active=False
            self.status.setText('Seçimi düzeltin')
            self.info.setText(str(exc))
        self.ok.setEnabled(active)
        self.apply.setEnabled(active)

    def by_feature(self):
        if not self.guard():
            return
        try:
            from OCP.StdSelect import StdSelect_BRepOwner
            ids=self.host.browser.selected_feature_ids()
            if len(ids)!=1:
                raise ValueError('Model ağacından tek bir yüz veya kesim unsuru seçin.')
            edges=sets.feature_edges(self.doc,ids[0])
            if self.view._model_ais is None:
                raise ValueError('Gövde görünür olmalı.')
            self.view.clear_selection()
            for e in edges:
                self.view.context.AddOrRemoveSelected(StdSelect_BRepOwner(e,self.view._model_ais,0),False)
            self.view.view.Redraw()
            self.view.selection_changed.emit()
        except Exception as exc:
            self.info.setText(str(exc))

    def add_group(self):
        if not self.guard():
            return
        try:
            edges,_=self.selection()
            if not edges:
                raise ValueError('Önce bir köşe seçin.')
            r=self.parameters()['radius']
            E.positive(evaluate(r,self.doc.parameter_scope()),'Yarıçap')
            i=len(self.groups)
            self.groups.append(edges)
            self.table.insertRow(i)
            cell=W.QTableWidgetItem(str(len(edges)))
            cell.setFlags(cell.flags() & ~C.Qt.ItemIsEditable)
            cell.setToolTip('\n'.join(', '.join(f'{x:.3f}' for x in k.edge_middle(e)) for e in edges))
            self.table.setItem(i,0,cell)
            self.table.setItem(i,1,W.QTableWidgetItem(r))
            self.table.selectRow(i)
            self.view.clear_selection()
            self.refresh()
        except Exception as exc:
            self.info.setText(str(exc))

    def remove_group(self):
        i=self.table.currentRow()
        if i>=0:
            self.groups.pop(i)
            self.table.removeRow(i)
            self.refresh()

    def submit(self,finish):
        if not self.guard():
            return
        self.busy=True
        try:
            picks,walls=self.selection()
            opts=self.parameters()
            if self.groups:
                groups=[[len(edges),self.table.item(i,1).text().strip().replace(',','.')]
                        for i,edges in enumerate(self.groups)]
                if picks:
                    groups.append([len(picks),opts['radius']])
                picks=[e for edges in self.groups for e in edges]+picks
                if len(groups)==1:
                    opts['radius']=groups[0][1]
                else:
                    opts['groups']=groups
            feature=E.make(self.doc,self.key,picks,limits=walls,**opts)
            try:
                E.commit(self.doc,feature)
            finally:
                # A failed build can restore the part from a snapshot.
                # In either case old BRep handles must never be reused.
                self.groups.clear()
                if self.key=='round':
                    self.table.setRowCount(0)
                self.view.clear_selection()
                self.host.rebuild()
                self.base=self.doc.shape
                self.view.set_selection_mode('edge')
            self.host.status_message.setText(f'{feature.name} · {len(picks)} köşe uygulandı.')
            self.busy=False
            if finish:
                self.accept()
            else:
                self.refresh()
                self.info.setText(f'{len(picks)} köşe uygulandı. Yeni köşeleri seçin.')
        except Exception as exc:
            self.busy=False
            self.refresh()
            self.info.setText(str(exc)[:250])


def open_palette(window,key):
    if not window.document.sheet_metal or window.document.shape is None:
        raise ValueError('Önce bir sac yüzü oluşturun.')
    for existing in window.findChildren(W.QDialog,'sac_corner_palette'):
        if existing.isVisible():
            existing.reject()
    palette=Palette(window,key)
    palette.show()
    return palette


def edit_groups(window,old):
    from .ui import layout
    dialog,form=layout(window,old.name,'Aynı unsurdaki her grup için ayrı bir yarıçap veya parametre yazın.')
    fields=[]
    for i,(n,r) in enumerate(old.settings['groups']):
        field=W.QLineEdit(r)
        field.setObjectName(f'group_{i}')
        fields.append(field)
        form.addRow(f'Group {i+1} · {n} corner(s) (mm)',field)
    if dialog.exec()!=W.QDialog.Accepted:
        return
    groups=[[n,field.text().strip().replace(',','.')] for (n,_),field in zip(old.settings['groups'],fields)]
    return dict(groups=groups,radius=groups[0][1]),[]
