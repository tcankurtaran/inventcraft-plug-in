"""Live IPT terminal. Only the InventCraft GUI thread touches Qt."""
import codecs
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import subprocess
import time

_current = ContextVar("ipt_progress", default=None)


def report(message):
    console = _current.get()
    if console is not None:
        console.stage(message)


def output(*parts, **kwargs):
    console = _current.get()
    if console is None:
        import sys
        if sys.stdout is not None:
            text=" ".join(map(str,parts))
            codec=sys.stdout.encoding or 'utf-8'
            print(text.encode(codec,'replace').decode(codec),**kwargs)
    else:
        console.line(" ".join(map(str, parts)))
        console.refresh()


def reader_process(command, log, **options):
    """Preserve reader.log verbatim, including tracebacks and partial UTF-8."""
    console = _current.get()
    if console is None:
        return subprocess.run(command, stdout=log, **options)
    console.line("Günlük  " + str(log.name))
    console.stage("Inventor okuyucusu başlatılıyor")
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    with Path(log.name).open("rb") as stream, subprocess.Popen(
            command, stdout=log, **options) as proc:
        while True:
            try:
                proc.wait(timeout=0.09)
            except subprocess.TimeoutExpired:
                pass
            done = proc.returncode is not None
            text = decoder.decode(stream.read(), final=done)
            if text:
                console.write(text)
            console.refresh()
            if done:
                return proc


@contextmanager
def progress(ctx, path):
    if not ctx.interactive:
        yield
        return
    from PySide6.QtCore import Qt, QEventLoop
    from PySide6.QtGui import QFontDatabase, QTextCursor
    from PySide6.QtWidgets import (QApplication, QDialog, QLabel, QPlainTextEdit,
                                   QProgressBar, QVBoxLayout, QHBoxLayout, QPushButton)

    class Terminal(QDialog):
        def __init__(self):
            super().__init__(ctx.window)
            self.start = time.monotonic()
            self.failed = False
            self.setWindowTitle("IPT Bridge  •  " + path.name)
            self.setWindowModality(Qt.WindowModal)
            self.setWindowFlag(Qt.WindowCloseButtonHint, False)
            self.resize(730, 416)
            self.setMinimumSize(510, 260)
            box = QVBoxLayout(self)
            box.setContentsMargins(16, 14, 16, 14)
            box.setSpacing(10)
            row = QHBoxLayout()
            self.title = QLabel()
            self.title.setTextFormat(Qt.PlainText)
            self.title.setStyleSheet("font-size: 15px; font-weight: 600")
            self.timer = QLabel("00:00")
            row.addWidget(self.title, 1)
            row.addWidget(self.timer)
            box.addLayout(row)
            self.bar = QProgressBar()
            self.bar.setRange(0, 0)
            self.bar.setFixedHeight(5)
            self.bar.setTextVisible(False)
            box.addWidget(self.bar)
            self.text = QPlainTextEdit()
            self.text.setReadOnly(True)
            self.text.setMaximumBlockCount(2000)
            self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
            self.text.setStyleSheet("background:#101926;color:#b3f0d9;border:0;"
                                    "border-radius:5px;padding:10px;font-size:13px;")
            box.addWidget(self.text)
            self.dismiss = QPushButton("Kapat")
            self.dismiss.hide()
            self.dismiss.clicked.connect(self.close)
            box.addWidget(self.dismiss)
            self.line("IPT Bridge   |   " + path.name)
            self.show()
            self.stage("İçe aktarma hazırlanıyor")

        def reject(self):
            # Escape must not close the view while Inventor still owns the file.
            if self.failed:
                super().reject()

        def failure(self, error):
            self.failed = True
            self.setAttribute(Qt.WA_DeleteOnClose)
            self.bar.hide()
            self.title.setText("İçe aktarma durdu")
            self.line("\n> " + str(error))
            self.dismiss.show()
            self.hide()
            self.setWindowModality(Qt.NonModal)
            self.setWindowFlag(Qt.WindowCloseButtonHint, True)
            self.show()

        def write(self, text):
            self.text.moveCursor(QTextCursor.End)
            self.text.insertPlainText(text.replace("\r\n", "\n"))
            self.text.ensureCursorVisible()

        def line(self, text):
            self.write(text + "\n")

        def stage(self, text):
            self.title.setText(text)
            self.line("\n> " + text)
            self.refresh()

        def refresh(self):
            minutes, seconds = divmod(int(time.monotonic() - self.start), 60)
            self.timer.setText(f"{minutes:02d}:{seconds:02d}")
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)

    window = Terminal()
    token = _current.set(window)
    try:
        yield
    except Exception as exc:
        window.failure(exc)
        raise
    finally:
        _current.reset(token)
        if not window.failed:
            window.hide()
            window.deleteLater()
