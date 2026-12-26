"""Clipboard Bridge for InventCraft 0.6.7 on Windows."""
import ctypes
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import subprocess
import sys

from inventcraft.plugin_api import Command
from inventcraft.core import plugins, dxfprofile
from PySide6 import QtCore as Q, QtWidgets as W, QtGui as G

ROOT = Path(__file__).parent
Qt = Q.Qt
Event = Q.QEvent.Type


def read_selection(seq):
    python = Path(json.loads((ROOT / "reader.json").read_text("utf-8-sig"))["python"])
    if not python.is_absolute() or python.name.lower() != "python.exe" or not python.is_file():
        raise ValueError("Okuyucu Python yolu geçersiz.")
    proc = subprocess.run([str(python), "-B", "-E", "-s", "-X", "utf8", str(ROOT/"reader.py"), str(seq)],
                          cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=85,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode:
        raise ValueError(proc.stderr.decode("utf8","replace").strip()[-400:])
    return json.loads(proc.stdout)


def drawing(packet, scale):
    def pt(p):
        return tuple((x-y)*scale for x,y in zip(p,packet["base"]))
    d = packet["data"]
    return dxfprofile.Drawing(
        lines=[(pt(a),pt(b)) for a,b in d["lines"]],
        circles=[(pt(c),r*scale) for c,r in d["circles"]],
        arcs=[(pt(c),r*scale,a,b) for c,r,a,b in d["arcs"]],
        splines=[[pt(p) for p in points] for points in d["splines"]])


def preview_lines(d):
    yield from d.lines
    for curve in d.splines:
        yield from zip(curve, curve[1:])
    for (x,y),r,a,b in d.arcs + [(p,r,0,360) for p,r in d.circles]:
        arc = math.radians((b-a)%360 or 360)
        n = max(4, math.ceil(arc*6))
        for i in range(n+1):
            t = math.radians(a) + arc*i/n
            p = (x + r*math.cos(t), y + r*math.sin(t))
            if i:
                yield previous,p
            previous = p


class Paste(Q.QObject):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.timer = Q.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.pending = self.future = self.win = self.sketch = self.release = None
        self.user = ctypes.windll.user32
        self.fmt = self.user.RegisterClipboardFormatW("AutoCAD.r19")

    def stop(self):
        self.app.removeEventFilter(self)
        self.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.deleteLater()

    def clear(self, msg=""):
        win = self.win
        self.timer.stop()
        self.pending = self.win = self.sketch = None
        if win is not None:
            try:
                win.viewport.clear_preview()
                win.viewport.redraw()
                win.statusBar().clearMessage()
                if msg:
                    win.status_message.setText(msg)
                    win.statusBar().showMessage(msg,6500)
            except RuntimeError:
                pass

    def start(self, win, custom=False):
        if not getattr(getattr(win,"editor",None),"active",False):
            if win:
                win.statusBar().showMessage("Önce bir 2B eskiz açın.",5000)
            return
        if self.future and not self.future.done():
            win.status_message.setText("Pano okuyucusu çalışıyor. Biraz sonra tekrar deneyin.")
            return
        self.clear()
        if not self.user.IsClipboardFormatAvailable(self.fmt):
            win.status_message.setText("Önce AutoCAD’de nesneleri seçip Ctrl+C yapın.")
            return
        if win.editor.form is not None:
            win.status_message.setText("Önce açık eskiz komutunu bitirin.")
            return
        win.editor.set_tool("select")
        self.win, self.sketch = win, win.editor.sketch
        self.custom = custom
        self.future = self.pool.submit(read_selection, self.user.GetClipboardSequenceNumber() & 0xffffffff)
        win.status_message.setText("AutoCAD seçimi okunuyor…   Esc  İptal")
        win.statusBar().showMessage(win.status_message.text())
        self.timer.start(100)

    def valid(self):
        return (self.win and self.win.editor.active and self.win.editor.sketch is self.sketch
                and self.win.editor.tool == "select" and plugins.is_on("clipboard_bridge",False))

    def poll(self):
        try:
            if not self.valid():
                return self.clear()
            if not self.future or not self.future.done():
                return
            if self.app.activeModalWidget() is not None:
                return
            self.timer.stop()
            data = self.future.result()
            self.future = None
            factor = 1.
            if not data["units"]:
                label,ok = W.QInputDialog.getItem(self.win,"Drawing Units","Kaynakta birim tanımsız.",
                                                 ["mm","cm","m","inç"],0,False)
                if not ok:
                    return self.clear("İptal edildi.")
                factor = {"mm":1,"cm":10,"m":1000,"inç":25.4}[label]
            if self.custom:
                ratio,ok = W.QInputDialog.getDouble(self.win,"Paste Scaled",
                    "Birim dönüşümünden sonra çarpan (1 = gerçek boy)",1.,0.000001,10000.,6)
                if not ok:
                    return self.clear("İptal edildi.")
                factor *= ratio
            if not self.valid():
                return self.clear()
            self.pending = drawing(data,factor)
            self.edges = list(preview_lines(self.pending))
            if len(self.edges)>300:
                x,y,u,v = self.pending.bounds()
                p = [(x,y),(u,y),(u,v),(x,v),(x,y)]
                self.edges = list(zip(p,p[1:]))
            self.win.viewport.setFocus()
            self.timer.start(250)
            self.hint = ("%d öğe · 1 birim = %.8g mm · Sol alt köşeyi tıklayın · Enter: orijin · Esc: iptal"
                         % (self.pending.count,data["factor"]*factor))
            if self.pending.splines:
                self.hint += " · Spline yaklaşık"
            self.win.status_message.setText(self.hint)
            self.win.statusBar().showMessage(self.hint)
            self.show(self.win.viewport.mapFromGlobal(G.QCursor.pos()),Qt.NoModifier)
        except Exception as exc:
            self.clear("Pano okunamadı · "+str(exc))

    def locate(self,pos,mods):
        p = self.win.viewport.plane_point(pos.x(),pos.y())
        if p is not None:
            return self.win.editor._snap(*p, mods)

    def show(self,pos,mods):
        vp = self.win.viewport
        vp.clear_preview()
        here = self.locate(pos,mods)
        if here:
            x,y = here
            def world(p):
                return self.sketch.plane.to_3d(p[0]+x,p[1]+y)
            for a,b in self.edges:
                vp.draw_edge(world(a),world(b),"#0079BE",1.6,preview=True)
            vp.draw_point(world((0,0)),"#E26000",6.,preview=True)
            self.win.status_message.setText(self.hint+"   (%.3f, %.3f) mm"%here)
            self.win.statusBar().showMessage(self.win.status_message.text())
        vp.redraw()

    def commit(self, xy):
        if not self.valid() or xy is None:
            return self.clear("Hedef düzlem bulunamadı.")
        ed, d, win = self.win.editor, self.pending, self.win
        self.clear()
        before = json.dumps(ed.sketch.to_dict())
        old_undo, old_redo = list(ed._undo_stack), list(ed._redo_stack)
        try:
            ed.begin_change()
            ids = dxfprofile.into_sketch(ed.sketch,d,at=xy)
            if len(ids) != d.count:
                raise ValueError("Eksik geometri")
            ed._touch()
        except Exception as exc:
            ed._undo_stack[:], ed._redo_stack[:] = old_undo, old_redo
            ed._change_open = False
            ed._restore(before)
            win.status_message.setText("Yapıştırma geri alındı · "+str(exc))
            return
        win.status_message.setText("AutoCAD · %d öğe eklendi · Ctrl+Z ile geri al"%len(ids))
        win.statusBar().showMessage(win.status_message.text(),4000)

    def eventFilter(self, obj, event):
        try:
            return self.handle(obj,event)
        except Exception as exc:
            self.clear("Pano · "+str(exc))
            return False

    def handle(self,obj,event):
        t = event.type()
        if t == Event.MouseButtonRelease and self.release is obj:
            self.release = None
            return True
        if t in (Event.ShortcutOverride, Event.KeyPress):
            key = event.key()
            win = self.app.activeWindow()
            if not getattr(getattr(win,"editor",None),"active",False):
                return False
            focus = self.app.focusWidget()
            if isinstance(focus,(W.QLineEdit,W.QTextEdit,W.QPlainTextEdit,W.QAbstractSpinBox,W.QComboBox)):
                return False
            custom = event.modifiers() == (Qt.ControlModifier | Qt.ShiftModifier)
            paste = key == Qt.Key_V and (custom or event.modifiers() == Qt.ControlModifier)
            cancel = self.win is win and key == Qt.Key_Escape
            place = self.win is win and self.pending and key in (Qt.Key_Return,Qt.Key_Enter)
            if paste:
                if not self.user.IsClipboardFormatAvailable(self.fmt) or not plugins.is_on("clipboard_bridge",False):
                    return False
            elif not (cancel or place):
                if self.win is win and t == Event.KeyPress and key not in (Qt.Key_Alt,Qt.Key_Shift,Qt.Key_Control):
                    self.clear("İptal edildi.")
                return False
            event.accept()
            if t == Event.KeyPress and not event.isAutoRepeat():
                if paste:
                    self.start(win,custom)
                elif cancel:
                    self.clear("İptal edildi.")
                else:
                    self.commit((0.,0.))
            return True
        if self.win is None or t not in (Event.MouseButtonPress,Event.MouseMove):
            return False
        if obj is not self.win.viewport:
            if t == Event.MouseButtonPress and isinstance(obj,W.QWidget) and obj.window() is self.win:
                self.clear("İptal edildi.")
            return False
        if t == Event.MouseMove:
            if self.pending:
                self.show(event.position().toPoint(),event.modifiers())
            return True
        if not self.valid():
            self.clear()
            return False
        if event.button() == Qt.RightButton:
            self.clear("İptal edildi.")
        elif event.button() == Qt.LeftButton:
            if self.pending:
                self.commit(self.locate(event.position().toPoint(),event.modifiers()))
        else:
            return False
        self.release = obj
        return True


def setup(api):
    app = W.QApplication.instance()
    if sys.platform != "win32" or not isinstance(app,W.QApplication):
        return
    previous = getattr(app,"_clipboard_bridge",None)
    if previous:
        previous.stop()
    tool = Paste(app)
    app._clipboard_bridge = tool
    app.installEventFilter(tool)
    api.add_command(Command(id="scaled", title='Paste Scaled', icon='scaled.svg',
                            description="Açık eskize AutoCAD seçimini ölçek çarpanıyla ekle",
                            run=lambda ctx:tool.start(ctx.window,True) if ctx.interactive else None))
