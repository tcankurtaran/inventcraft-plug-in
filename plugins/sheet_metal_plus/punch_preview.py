"""Two views of the actual cutting and forming tools, in sketch coordinates."""
import math
from PySide6 import QtWidgets as W,QtGui as G,QtCore as C
from inventcraft.core import kernel as k
from inventcraft.core.params import evaluate
from . import stamps,tools
from .geometry import dot,unit,cross
from .picker import contours


class Preview(W.QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName('tool_preview')
        self.setMinimumSize(285,300)
        self.paths=[]
        self.error=''
        self.title=''
        self.detail=''

    def render_tool(self,row,rotation):
        self.paths=[]
        self.title=row['file']
        self.error=''
        boxes=[]
        for code,color in [('cut','#62c7fe'),('join','#6ce6b9')]:
            if row.get(code):
                shape=stamps.decode(row[code])
                if rotation:
                    shape=k.rotate(shape,(0.,0.,0.),(0.,0.,1.),rotation)
                boxes.append(k.exact_bounding_box(shape))
                self.paths.append((list(contours(shape)),color))
        width,height,depth=[max(b[i+3] for b in boxes)-min(b[i] for b in boxes) for i in range(3)]
        self.detail=f'{width:.3f} × {height:.3f} mm   ·   {rotation:g}°'
        self.setToolTip(f'Takımın toplam yüksekliği {depth:.3f} mm')
        self.update()

    def fail(self,message):
        self.paths=[]
        self.error=message
        self.update()

    def paintEvent(self,event):
        p=G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        p.fillRect(self.rect(),G.QColor('#101f30'))
        canvas=C.QRectF(self.rect()).adjusted(12,10,-12,-10)
        def text(rect,label,color='#e6f1ff',size=13,bold=False):
            font=p.font()
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(G.QColor(color))
            p.drawText(rect,C.Qt.AlignCenter|C.Qt.TextWordWrap,label)
        if not self.paths:
            text(canvas,self.error or 'Önizleme hazırlanıyor','#ffcb83' if self.error else '#e6f1ff')
            p.end()
            return
        def view(rect,normal,caption):
            x=unit(cross((0,0,1),normal)) if abs(normal[2])<.95 else (1.,0.,0.)
            y=cross(normal,x)
            def project(point):
                return C.QPointF(dot(x,point),-dot(y,point))
            items=[]
            bounds=C.QRectF()
            for edges,color in self.paths:
                path=G.QPainterPath()
                for edge in edges:
                    path.moveTo(project(edge[0]))
                    for q in edge[1:]:
                        path.lineTo(project(q))
                items.append((path,color))
                bounds=bounds.united(path.boundingRect())
            bounds=bounds.united(C.QRectF(-.01,-.01,.02,.02))
            scale=min((rect.width()-24)/bounds.width(),(rect.height()-40)/bounds.height())
            tr=G.QTransform()
            tr.translate(rect.center().x(),rect.center().y()+11)
            tr.scale(scale,scale)
            tr.translate(-bounds.center().x(),-bounds.center().y())
            text(C.QRectF(rect.x(),rect.y(),rect.width(),20),caption,'#a2b8d1',12)
            for path,col in items:
                p.setPen(G.QPen(G.QColor(col),1.6 if normal[2]>.95 else 1.1))
                p.drawPath(tr.map(path))
            center=tr.map(C.QPointF())
            p.setPen(G.QPen(G.QColor('#ffc25e'),1.7))
            for v in (C.QPointF(0,5),C.QPointF(5,0)):
                p.drawLine(center-v,center+v)
        w=canvas.width()
        h=canvas.height()
        text(C.QRectF(12,10,w,24),self.title,size=15,bold=True)
        text(C.QRectF(12,35,w,21),self.detail)
        height=(h-91)/2
        view(C.QRectF(12,65,w,height),(0,0,1),'Eskize dik')
        view(C.QRectF(12,65+height,w,height),unit((.85,-1.,.68)),'İzometrik')
        for i,(label,color) in enumerate([('Kesim','#62c7fe'),('Form','#6ce6b9'),('Merkez','#ffc25e')]):
            text(C.QRectF(12+i*w/3,h-17,w/3,24),label,color,12,True)
        p.end()


def attach(d,controls,selector,rows,t,doc):
    preview=Preview()
    scroll=d.findChild(W.QScrollArea)
    layout=d.layout()
    screen=d.screen().availableGeometry()
    layout.removeWidget(scroll)
    box=W.QHBoxLayout()
    box.addWidget(scroll,3)
    box.addWidget(preview,2)
    layout.insertLayout(2,box,1)
    d.resize(min(945,int(screen.width()*.94)),min(780,int(screen.height()*.87)))
    scope=doc.parameter_scope()
    def measure():
        try:
            row=rows[selector.currentIndex()]
            params=dict(recipe=row,adapt=controls['adapt'].isChecked(),custom=controls['custom'].isChecked())
            def size(code):
                value=evaluate(controls[code].text().strip().replace(',','.'),scope)
                if not math.isfinite(value) or (code!='angle' and value<=0):
                    raise ValueError('Ölçüleri denetleyin.')
                return value
            recipe=tools.resized(params,size,t)
            preview.render_tool(recipe,size('angle'))
        except Exception as exc:
            preview.fail(str(exc)[:180])
    timer=C.QTimer(d)
    timer.setSingleShot(True)
    timer.timeout.connect(measure)
    def refresh():
        preview.paths=[]
        preview.error=''
        preview.update()
        timer.start(180)
    for field in controls.values():
        if isinstance(field,W.QLineEdit):
            field.textChanged.connect(refresh)
        elif isinstance(field,W.QCheckBox):
            field.toggled.connect(refresh)
    selector.currentIndexChanged.connect(refresh)
    d.finished.connect(lambda *_:timer.stop())
    measure()
