"""Inspect the exact entities slated for export, without changing the model."""
import math
from collections import Counter
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G

STYLES={
    'OUTER_PROFILE':('Cut','#eff6ff'),
    'IV_OUTER_PROFILE':('Outer Profile','#eff6ff'),
    'IV_INTERIOR_PROFILES':('Interior Profiles','#81e1ff'),
    'IV_BEND':('Bend Up','#ffb562'),
    'BEND_CENTERLINE':('Bend Centerline','#ffb562'),
    'IV_BEND_DOWN':('Bend Down','#f494c8'),
    'IV_TANGENT':('Bend Tangents','#8399af'),
    'IV_ARC_CENTERS':('Arc Centers','#a99cff'),
    'IV_FEATURE_PROFILES':('Front Tool Profiles','#66e9b2'),
    'IV_FEATURE_PROFILES_DOWN':('Back Tool Profiles','#c9e966'),
    'IV_TOOL_CENTER':('Front Tool Centers','#f1e275'),
    'IV_TOOL_CENTER_DOWN':('Back Tool Centers','#f1a281'),
    'PUNCH_CENTER':('Punch Centers','#f1e275')
}


def pos(xy):
    return C.QPointF(xy[0],-xy[1])


def path(item,mark):
    shape=G.QPainterPath()
    kind,layer,p,*args=item
    if kind=='line':
        shape.moveTo(pos(p))
        shape.lineTo(pos(args[0]))
    elif kind=='point':
        center=pos(p)
        for delta in (C.QPointF(mark,0),C.QPointF(0,mark)):
            shape.moveTo(center-delta)
            shape.lineTo(center+delta)
    elif kind=='circle':
        shape.addEllipse(pos(p),args[0],args[0])
    elif kind=='lwpolyline':
        shape.moveTo(pos(p[0]))
        for v in p[1:]:
            shape.lineTo(pos(v))
        if args[0]:
            shape.closeSubpath()
    elif kind in ('arc','ellipse'):
        if kind=='ellipse':
            (x,y),ratio,lo,hi=args
            r=math.hypot(x,y)
            lo,hi=map(math.degrees,(lo,hi))
        else:
            r,lo,hi=args
            ratio=1.
        span=(hi-lo)%360 or 360.
        rect=C.QRectF(-r,-r*ratio,2*r,2*r*ratio)
        shape.arcMoveTo(rect,lo)
        shape.arcTo(rect,lo,span)
        tr=G.QTransform()
        tr.translate(p[0],-p[1])
        if kind=='ellipse':
            tr.rotate(-math.degrees(math.atan2(y,x)))
        shape=tr.map(shape)
    else:
        raise ValueError('Önizlenemeyen DXF öğesi · '+kind)
    return shape


class Canvas(W.QGraphicsView):
    def __init__(self,sheet,caption):
        super().__init__()
        self.setScene(W.QGraphicsScene(self))
        self.setObjectName('drawing')
        self.caption=caption
        self.setBackgroundBrush(G.QColor('#101f30'))
        self.setFrameShape(W.QFrame.NoFrame)
        self.setRenderHint(G.QPainter.Antialiasing)
        self.setTransformationAnchor(W.QGraphicsView.AnchorUnderMouse)
        self.setDragMode(W.QGraphicsView.ScrollHandDrag)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(C.Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(C.Qt.ScrollBarAlwaysOff)
        self.paths={}
        self.magnets=[]
        self.anchor=None
        self.level=0
        mark=max(sheet.stock[:2])*.0035
        groups={}
        self.override=getattr(sheet,'punch_display',set())
        self.partials={}
        self.visible_points=[]
        for index,item in enumerate(sheet.items):
            first=len(self.magnets)
            kind,layer,p,*args=item
            outline=path(item,mark)
            groups.setdefault(layer,G.QPainterPath()).addPath(outline)
            if kind in ('point','circle','arc','ellipse'):
                self.magnets.append((layer,pos(p)))
            if kind=='arc':
                r,a,b=args
                for angle in map(math.radians,(a,b)):
                    self.magnets.append((layer,pos((p[0]+r*math.cos(angle),p[1]+r*math.sin(angle)))))
            elif kind=='ellipse':
                (x,y),ratio,lo,hi=args
                for angle in (lo,hi):
                    co,si=math.cos(angle),ratio*math.sin(angle)
                    self.magnets.append((layer,pos((p[0]+x*co-y*si,p[1]+y*co+x*si))))
            elif kind in ('line','lwpolyline'):
                self.magnets.extend((layer,pos(q)) for q in ([p,args[0]] if kind=='line' else p))
            if self.override and index not in self.override:
                self.partials.setdefault(layer,G.QPainterPath()).addPath(outline)
                self.visible_points.extend(self.magnets[first:])
        self.originals=groups
        self.all_points=self.magnets
        for key,group in groups.items():
            pen=G.QPen(G.QColor(STYLES[key][1]))
            pen.setCosmetic(True)
            pen.setWidthF(1.65 if 'PROFILE' in key else 1.25)
            if key=='IV_TANGENT':
                pen.setStyle(C.Qt.DotLine)
            if 'BEND' in key:
                pen.setDashPattern([8.,4.])
            self.paths[key]=self.scene().addPath(group,pen)
        rect=self.scene().itemsBoundingRect()
        self.bounds=rect.adjusted(-mark*10,-mark*10,mark*10,mark*10)
        self.setSceneRect(self.bounds.adjusted(-rect.width(),-rect.height(),rect.width(),rect.height()))
        pen=G.QPen(G.QColor('#f9db61'))
        pen.setCosmetic(True)
        pen.setWidthF(1.5)
        self.measure=self.scene().addLine(C.QLineF(),pen)
        self.snap=self.scene().addEllipse(-4,-4,8,8,pen)
        self.snap.setFlag(W.QGraphicsItem.ItemIgnoresTransformations)
        self.snap.hide()

    def override_punches(self,use):
        for key,group in self.paths.items():
            group.setPath(self.partials.get(key,G.QPainterPath()) if use else self.originals[key])
        self.magnets=self.visible_points if use else self.all_points
        self.measuring(self.dragMode()==W.QGraphicsView.NoDrag)

    def fit(self):
        self.fitInView(self.bounds,C.Qt.KeepAspectRatio)
        self.level=0

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'bounds') and self.level==0:
            self.fit()

    def wheelEvent(self,event):
        step=1 if event.angleDelta().y()>0 else -1
        if 0<=self.level+step<=26:
            self.level+=step
            if self.level:
                self.scale(1.24**step,1.24**step)
            else:
                self.fit()
        event.accept()

    def measuring(self,enabled):
        self.setDragMode(W.QGraphicsView.NoDrag if enabled else W.QGraphicsView.ScrollHandDrag)
        self.viewport().setCursor(C.Qt.CrossCursor if enabled else C.Qt.OpenHandCursor)
        self.measure.setLine(C.QLineF())
        self.anchor=None
        self.snap.hide()
        self.caption.setText('İki nokta seçin. Uç ve merkezlerde sarı halka belirir.' if enabled else
                             'Tekerlekle yakınlaştırın. Sürükleyerek kaydırın.')

    def pick(self,event):
        p=self.mapToScene(event.position().toPoint())
        nearest=min((q for layer,q in self.magnets if self.paths[layer].isVisible()),
                    key=lambda q:(p-q).manhattanLength(),default=None)
        self.snap.hide()
        if nearest is not None and C.QLineF(nearest,p).length()*self.transform().m11()<10:
            self.snap.setPos(nearest)
            self.snap.show()
            return nearest
        return p

    def show_distance(self,p):
        line=C.QLineF(self.anchor,p)
        self.measure.setLine(line)
        dx,dy=[value if abs(value)>=.0005 else 0. for value in (line.dx(),-line.dy())]
        self.caption.setText(f'Uzaklık {line.length():.3f} mm     ΔX {dx:.3f}     ΔY {dy:.3f}')

    def mouseMoveEvent(self,event):
        if self.dragMode()==W.QGraphicsView.NoDrag:
            p=self.pick(event)
            if self.anchor is not None:
                self.show_distance(p)
        super().mouseMoveEvent(event)

    def mousePressEvent(self,event):
        if self.dragMode()==W.QGraphicsView.NoDrag and event.button()==C.Qt.LeftButton:
            p=self.pick(event)
            if self.anchor is None:
                self.anchor=p
                self.measure.setLine(C.QLineF())
                self.caption.setText('İkinci noktayı seçin.')
            else:
                self.show_distance(p)
                self.anchor=None
            event.accept()
            return
        super().mousePressEvent(event)


class Preview(W.QDialog):
    def __init__(self,parent,sheet):
        super().__init__(parent)
        self.setWindowTitle('Export Flat DXF   •   Preview')
        self.resize(1040,645)
        size=self.screen().availableGeometry().size()
        self.resize(min(1040,size.width()-40),min(645,size.height()-70))
        box=W.QVBoxLayout(self)
        box.setContentsMargins(16,14,16,14)
        box.setSpacing(12)
        title=W.QHBoxLayout()
        box.addLayout(title)
        w,h,t=sheet.stock
        label=W.QLabel(f'<b>{w:.3f} × {h:.3f} mm</b>    ·    Thickness {t:g} mm')
        font=label.font()
        font.setPointSize(11)
        label.setFont(font)
        title.addWidget(label)
        title.addStretch()
        body=W.QHBoxLayout()
        box.addLayout(body,1)
        caption=W.QLabel()
        self.canvas=Canvas(sheet,caption)
        body.addWidget(self.canvas,1)
        column=W.QVBoxLayout()
        body.addLayout(column)
        column.setSpacing(8)
        column.addWidget(W.QLabel('<b>Layers</b>'))
        self.list=W.QListWidget()
        self.list.setMinimumWidth(207)
        self.list.setMaximumWidth(242)
        self.list.setHorizontalScrollBarPolicy(C.Qt.ScrollBarAlwaysOff)
        counts=Counter(it[1] for it in sheet.items)
        for key in [None]+[k for k in STYLES if k in counts]:
            text,color=STYLES[key] if key else ('All','#879bb0')
            pix=G.QPixmap(22,22)
            pix.fill(G.QColor('#101f30'))
            painter=G.QPainter(pix)
            painter.setRenderHint(G.QPainter.Antialiasing)
            painter.setPen(C.Qt.NoPen)
            painter.setBrush(G.QColor(color))
            painter.drawEllipse(5,5,12,12)
            painter.end()
            count=counts[key] if key else len(sheet.items)
            row=W.QListWidgetItem(G.QIcon(pix),f'{text}   ·   {count}')
            row.setData(C.Qt.UserRole,key)
            row.setToolTip(key or 'Full Drawing')
            row.setSizeHint(C.QSize(197,34))
            self.list.addItem(row)
        column.addWidget(self.list,1)
        code=W.QLabel()
        code.setFixedWidth(213)
        code.setWordWrap(True)
        column.addWidget(code)
        note=W.QLabel('Katman seçimi yalnız görünümü değiştirir. DXF listedeki tüm katmanları içerir.')
        note.setWordWrap(True)
        note.setFixedWidth(213)
        column.addWidget(note)
        button=W.QPushButton('Measure')
        button.setObjectName('ruler')
        button.setCheckable(True)
        button.setAutoDefault(False)
        button.toggled.connect(self.canvas.measuring)
        if self.canvas.override:
            override=W.QCheckBox('Use Punch Representation')
            override.setObjectName('use_overrides')
            override.setToolTip('Kapatırsanız kaydedilecek tüm zımba çizgileri görünür.')
            override.toggled.connect(self.canvas.override_punches)
            override.setChecked(True)
            note.setText('Zımba ve katman seçimleri yalnız önizlemeyi etkiler. Kaydedilen DXF, gizlenen çizgileri de içerir.')
            title.addWidget(override)
        title.addWidget(button)
        fit=W.QPushButton('Zoom All')
        fit.setAutoDefault(False)
        fit.clicked.connect(self.canvas.fit)
        title.addWidget(fit)
        def select(row):
            key=self.list.item(row).data(C.Qt.UserRole)
            for layer,group in self.canvas.paths.items():
                group.setVisible(not key or key==layer)
            self.canvas.measuring(button.isChecked())
            code.setText(key or 'All Layers Visible')
        self.list.currentRowChanged.connect(select)
        self.list.setCurrentRow(0)
        bottom=W.QHBoxLayout()
        bottom.addWidget(caption,1)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.Save|W.QDialogButtonBox.Cancel)
        buttons.button(W.QDialogButtonBox.Save).setText('Save DXF…')
        buttons.button(W.QDialogButtonBox.Cancel).setText('Cancel')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        box.addLayout(bottom)
        self.canvas.fit()
