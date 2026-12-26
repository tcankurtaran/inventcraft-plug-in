"""Pick one or more actual open hinges in the current part."""
import json,math
from PySide6 import QtWidgets as W,QtCore as C,QtGui as G
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.TopoDS import TopoDS
from OCP.GeomAbs import GeomAbs_Line
from inventcraft.core import kernel as k
from .geometry import dot,cross,sub,unit


def state(doc,old):
    from .engine import open_source
    from inventcraft.core.document import Document
    from inventcraft.core import paramlink,modelparams
    current=doc
    if old or not doc._curves:
        # Workers only send the main solid. For an edit the appropriate
        # geometry is the document just before the refold feature.
        current=Document()
        current.stored=dict(doc.stored)
        current.load_dict(json.loads(doc.snapshot()))
        if old:
            del current.features[current.features.index(current.feature(old.id)):]
        paramlink.refresh(current)
        modelparams.assign_names(current)
        report=current._rebuild_here()
        if not report.ok:
            raise ValueError(report.message)
    parent=open_source(current)
    lines=current._curves.get(parent.id) or []
    if not lines or not all(all(key in m for key in ('id','a','b','info','up')) for m in lines):
        raise ValueError('Bu işlem tek parça halinde katlanır. Numaraları boş bırakıp Apply seçin.')
    return current.shape,sorted(lines,key=lambda m:m['id'])


def contours(body):
    for edge in k.edges(body):
        curve=BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        n=1 if curve.GetType()==GeomAbs_Line else 24
        a,b=curve.FirstParameter(),curve.LastParameter()
        yield [curve.Value(a+(b-a)*i/n).Coord() for i in range(n+1)]


class Diagram(W.QWidget):
    clicked=C.Signal(int)
    focused=C.Signal(int)

    def __init__(self,body,lines):
        super().__init__()
        self.edges=list(contours(body))
        self.rows=lines
        self.selected=set()
        self.hover=0
        self.setMinimumSize(320,225)
        self.setMouseTracking(True)
        self.setObjectName('bend_map')
        self.hits={}
        self.drag=None
        self.project(0)

    def project(self,index):
        n=[self.rows[0]['up'],unit((1.,-1.,1.)),(0,0,1),(0,-1,0),(1,0,0)][index]
        u=unit(cross((0,0,1),n)) if abs(n[2])<.9 else unit(cross((0,1,0),n))
        v=cross(n,u)
        origin=self.edges[0][0]
        def point(p):
            d=sub(p,origin)
            return C.QPointF(dot(d,u),-dot(d,v))
        self.outline=G.QPainterPath()
        for edge in self.edges:
            self.outline.moveTo(point(edge[0]))
            for p in edge[1:]:
                self.outline.lineTo(point(p))
        self.segments={m['id']:(point(m['a']),point(m['b'])) for m in self.rows}
        self.fit()

    def fit(self):
        self.offset=C.QPointF()
        self.zoom=1.
        self.update()

    def paintEvent(self,event):
        p=G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        p.fillRect(self.rect(),G.QColor('#101f30'))
        bounds=self.outline.boundingRect()
        s=self.zoom*min((self.width()-70)/max(.001,bounds.width()),(self.height()-70)/max(.001,bounds.height()))
        center=C.QRectF(self.rect()).center()+self.offset
        tr=G.QTransform()
        tr.translate(center.x(),center.y())
        tr.scale(s,s)
        tr.translate(-bounds.center().x(),-bounds.center().y())
        p.setPen(G.QPen(G.QColor('#afc4d9'),1.1))
        p.drawPath(tr.map(self.outline))
        self.hits={}
        used=[]
        for i,(a,b) in self.segments.items():
            A,B=tr.map(a),tr.map(b)
            active=i in self.selected
            color=G.QColor('#ffcb66' if self.hover==i else '#50e7bf' if active else '#6ab7ff')
            p.setPen(G.QPen(color,3.4 if self.hover==i else 2.5 if active else 1.6))
            p.drawLine(A,B)
            candidates=[A+(B-A)*t for t in (.5,.31,.69,.16,.84,.07,.93)]
            label=next((q for q in candidates if all((q-z).manhattanLength()>32 for z in used)),candidates[0])
            used.append(label)
            self.hits[i]=(A,B,label,color)
        font=p.font()
        font.setPixelSize(12)
        font.setBold(True)
        p.setFont(font)
        for i,(_,_,c,color) in self.hits.items():
            r=C.QRectF(c.x()-12,c.y()-12,24,24)
            p.setBrush(color if i in self.selected else G.QColor('#101f30'))
            p.setPen(G.QPen(color,1.5))
            p.drawEllipse(r)
            p.setPen(G.QColor('#101f30') if i in self.selected else color)
            p.drawText(r,C.Qt.AlignCenter,str(i))
        p.end()

    def locate(self,pos):
        def distance(i):
            a,b,c,_=self.hits[i]
            if C.QLineF(c,pos).length()<13:
                return -1
            v=b-a
            t=C.QPointF.dotProduct(pos-a,v)/max(1.e-7,C.QPointF.dotProduct(v,v))
            return C.QLineF(pos,a+v*max(0.,min(1.,t))).length()
        i=min(self.hits,key=distance,default=0)
        return i if i and distance(i)<9 else 0

    def mousePressEvent(self,e):
        hit=self.locate(e.position())
        if e.button()==C.Qt.LeftButton and hit:
            self.clicked.emit(hit)
        else:
            self.drag=e.position()

    def mouseReleaseEvent(self,e):
        self.drag=None

    def mouseMoveEvent(self,e):
        if self.drag is not None:
            self.offset+=e.position()-self.drag
            self.drag=e.position()
            self.update()
            return
        i=self.locate(e.position())
        if i!=self.hover:
            self.hover=i
            self.setCursor(C.Qt.PointingHandCursor if i else C.Qt.OpenHandCursor)
            self.focused.emit(i)
            self.update()

    def wheelEvent(self,e):
        q=min(32.,max(.35,self.zoom*(1.25 if e.angleDelta().y()>0 else .8)))
        anchor=e.position()-C.QRectF(self.rect()).center()
        self.offset=anchor-(anchor-self.offset)*(q/self.zoom)
        self.zoom=q
        self.update()


class Picker(W.QDialog):
    def __init__(self,parent,body,lines,text):
        super().__init__(parent)
        self.setWindowTitle('Refold   •   Select Bends')
        self.setObjectName('bend_picker')
        size=self.screen().availableGeometry()
        self.resize(min(1120,int(size.width()*.9)),min(650,int(size.height()*.86)))
        outer=W.QVBoxLayout(self)
        outer.setContentsMargins(18,16,18,14)
        outer.setSpacing(12)
        top=W.QHBoxLayout()
        outer.addLayout(top)
        title=W.QLabel('Select Bends')
        font=title.font()
        font.setBold(True)
        font.setPointSize(14)
        title.setFont(font)
        top.addWidget(title)
        top.addStretch()
        orientation=W.QComboBox()
        orientation.addItems(['Büküme dik','İzometrik','Üst','Ön','Sağ'])
        top.addWidget(orientation)
        fit=W.QPushButton('Zoom All')
        top.addWidget(fit)
        main=W.QHBoxLayout()
        outer.addLayout(main,1)
        graph=self.graph=Diagram(body,lines)
        orientation.currentIndexChanged.connect(graph.project)
        fit.clicked.connect(graph.fit)
        main.addWidget(graph,1)
        table=self.table=W.QTableWidget(len(lines),4)
        table.setObjectName('bend_table')
        table.setHorizontalHeaderLabels(['No.','Angle','R (mm)','BA (mm)'])
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        table.setFixedWidth(332)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        table.setMouseTracking(True)
        main.addWidget(table)
        self.ids=[m['id'] for m in lines]
        chosen={int(i) for i in text.replace(',',' ').split() if i.isdigit()}
        for row,m in enumerate(lines):
            info=m['info']
            for column,value in enumerate((str(m['id']),f"{info['angle']:.2f}°",f"{info['radius']:.3f}",f"{info['allowance']:.3f}")):
                cell=W.QTableWidgetItem(value)
                cell.setTextAlignment(C.Qt.AlignCenter)
                if column==0:
                    cell.setCheckState(C.Qt.Checked if m['id'] in chosen else C.Qt.Unchecked)
                table.setItem(row,column,cell)
        note=W.QLabel('Çizgiye veya numaraya tıklayın. Yeşil bükümler katlanacak. Tekerlekle yakınlaştırın, boşluğu sürükleyerek kaydırın.')
        note.setWordWrap(True)
        outer.addWidget(note)
        buttons=W.QHBoxLayout()
        outer.addLayout(buttons)
        self.label=W.QLabel()
        buttons.addWidget(self.label)
        buttons.addStretch()
        for name,slot in [('Select All',lambda:self.mark(True)),('Clear',lambda:self.mark(False)),('Cancel',self.reject),('Use Selection',self.accept)]:
            btn=W.QPushButton(name)
            btn.setAutoDefault(False)
            btn.clicked.connect(slot)
            buttons.addWidget(btn)
        self.ok=btn
        self.ok.setObjectName('use_bends')
        def hover(i):
            if i:
                table.selectRow(self.ids.index(i))
            else:
                table.clearSelection()
        def highlight(row,col):
            graph.hover=self.ids[row]
            graph.update()
        graph.clicked.connect(self.toggle)
        graph.focused.connect(hover)
        table.cellEntered.connect(highlight)
        table.itemChanged.connect(self.sync)
        self.sync()

    def toggle(self,i):
        item=self.table.item(self.ids.index(i),0)
        item.setCheckState(C.Qt.Unchecked if item.checkState()==C.Qt.Checked else C.Qt.Checked)

    def mark(self,checked):
        with C.QSignalBlocker(self.table):
            for row in range(len(self.ids)):
                self.table.item(row,0).setCheckState(C.Qt.Checked if checked else C.Qt.Unchecked)
        self.sync()

    def sync(self):
        active=[i for row,i in enumerate(self.ids) if self.table.item(row,0).checkState()==C.Qt.Checked]
        self.graph.selected=set(active)
        self.graph.update()
        self.label.setText(f'{len(active)} / {len(self.ids)} büküm seçildi')
        self.text=' '.join(map(str,active)) if len(active)<len(self.ids) else ''
        self.ok.setEnabled(bool(active))


def choose(parent,doc,old,field):
    try:
        shape,lines=state(doc,old)
        dlg=Picker(parent,shape,lines,field.text())
        if dlg.exec()==W.QDialog.Accepted:
            field.setText(dlg.text)
        dlg.deleteLater()
    except Exception as exc:
        W.QMessageBox.information(parent,'Select Bends',str(exc))
