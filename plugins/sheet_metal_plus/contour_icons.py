"""Original, high-DPI pictograms for the modeless Contour Flange controls."""
from PySide6 import QtCore as C, QtGui as G


def icon(key):
    img=G.QPixmap(72,72)
    img.fill(C.Qt.transparent)
    p=G.QPainter(img)
    p.scale(3,3)
    p.setRenderHint(G.QPainter.Antialiasing)
    def polygon(points,color,outline='#343434',weight=.85):
        p.setPen(G.QPen(G.QColor(outline),weight))
        p.setBrush(G.QColor(color))
        p.drawPolygon(G.QPolygonF([C.QPointF(*pt) for pt in points]))
    def line(x,y,u,v,color='#222',w=1):
        p.setPen(G.QPen(G.QColor(color),w))
        p.drawLine(C.QPointF(x,y),C.QPointF(u,v))
    def arrow(x,y,dx,dy):
        u,v=x+dx,y+dy
        polygon([(x-dy*.105,y+dx*.105),(u-dx*.38-dy*.105,v-dy*.38+dx*.105),
                 (u-dx*.38-dy*.32,v-dy*.38+dx*.32),(u,v),
                 (u-dx*.38+dy*.32,v-dy*.38-dx*.32),(u-dx*.38+dy*.105,v-dy*.38-dx*.105),
                 (x+dy*.105,y-dx*.105)],'#101010','#fff',.55)
    def cube(x,y,w,h,color='#74bcff'):
        polygon([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],color,'#0c438e')
        polygon([(x,y),(x+4,y-4),(x+w+4,y-4),(x+w,y)],'#d8efff','#0c438e')
        polygon([(x+w,y),(x+w+4,y-4),(x+w+4,y+h-4),(x+w,y+h)],'#3992ee','#0c438e')
    if key in ('profile','solid','limits'):
        polygon([(6,2),(17,13),(12,13),(15,18),(12,19),(9,13),(6,17)],'white')
        line(4,21,20,21,{'profile':'#12ad35','solid':'#ed26ac','limits':'#1687d0'}[key],2)
    elif key in ('new','join'):
        if key=='join':
            cube(4,13,13,6)
            cube(8,8,5,7,'#97cafe')
        else:
            cube(3,11,10,10)
            for x,y in [(4,0),(3,3),(0,4),(3,-3)]:
                line(17-x,6-y,17+x,6+y,'#ef3d00',1.6)
            p.fillRect(15,4,4,4,G.QColor('#ffcd00'))
    elif key in ('aligned','perpendicular'):
        for x in (6,18):
            line(x,3,x,11)
        p.fillRect(7,3,11,6,G.QColor('#2188f4'))
        polygon([(6,10),(18,10),(18,13),(6,13)],'#f42922')
        left=2 if key=='aligned' else 6
        polygon([(6,13),(18,13),(24-left,21),(left,21)],'#3894f0')
    elif key in ('edge','loop'):
        polygon([(3,15),(9,8),(21,8),(15,15)],'#c7e6fb')
        polygon([(3,15),(15,15),(15,18),(3,18)],'#82b6ce')
        line(3,15,15,15,'#006bec',2.2)
        if key=='loop':
            for x,y,u,v in [(3,15,9,8),(9,8,21,8),(21,8,15,15)]:
                line(x,y,u,v,'#006bec',2)
    else:
        width=key.startswith('width')
        if width:
            polygon([(4,7),(12,2),(20,7),(12,12)],'#ffe3c2','#bc5904')
            polygon([(4,7),(12,12),(12,22),(4,17)],'#e28a39','#9e4608')
            polygon([(12,12),(20,7),(20,17),(12,22)],'#ffc792','#9e4608')
            line(6,6,6,17,'white',1.6)
            line(15,10,15,20,'#fffaf0',1.6)
        else:
            polygon([(4,3),(19,12),(19,21),(4,12)],'#ffc68a','#8b490d')
            polygon([(4,3),(6,2),(21,11),(19,12)],'#fff6eb','#ce6c13')
            polygon([(19,12),(21,11),(21,20),(19,21)],'#f78620','#814708')
            line(7,7,16,12.5,'#ffe7cc',1.5)
        if key.endswith(('1','3')):
            arrow(10,13,-8,8)
        if key.endswith(('2','3')):
            arrow(13,11,8,-9)
    p.end()
    result=G.QIcon(img)
    if key=='solid':
        # Keep the selector stripe legible even when no solid exists yet.
        faded=G.QPixmap(img.size())
        faded.fill(C.Qt.transparent)
        paint=G.QPainter(faded)
        paint.setOpacity(.44)
        paint.drawPixmap(0,0,img)
        paint.setOpacity(1.)
        paint.fillRect(12,60,48,6,G.QColor('#eb25b9'))
        paint.end()
        result.addPixmap(faded,G.QIcon.Disabled)
    return result
