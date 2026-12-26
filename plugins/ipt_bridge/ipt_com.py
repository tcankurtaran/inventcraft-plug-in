"""Inventor-only COM adapter. One private STA per reader process."""
from contextlib import contextmanager
from pathlib import Path
import threading

STEP_ID = "{90AF7F40-0C01-11D5-8E83-0010B541CD80}"
_state = threading.local()


def _typed(doc):
    from win32com.client import CastTo
    if doc.DocumentType != 12290:
        raise ValueError("IPT part required")
    return CastTo(doc, "PartDocument")


@contextmanager
def session():
    import pythoncom
    from win32com.client import DispatchEx, gencache
    if not hasattr(_state, "server"):
        pythoncom.CoInitialize()
        try:
            from pywintypes import com_error
            import time
            for attempt in (1,2):
                print(f'Inventor başlatılıyor  [{attempt}/2]', flush=True)
                try:
                    instance = DispatchEx("Inventor.Application")
                    break
                except com_error as exc:
                    if exc.hresult != -2146959355:
                        raise
                    if attempt == 2:
                        raise RuntimeError('Inventor başlatılamadı (0x80080005)') from exc
                    print('Inventor yanıt vermedi (0x80080005). 4 saniye sonra yeniden denenecek.',flush=True)
                    time.sleep(4)
            server = gencache.EnsureDispatch(instance, bForDemand=0)
            if server.Visible or server.Documents.Count:
                raise RuntimeError("Inventor session is not isolated")
            _state.server = server
        except BaseException:
            pythoncom.CoUninitialize()
            raise
    app = _state.server
    if app.Visible or app.Documents.Count:
        raise RuntimeError("Inventor reader session is busy")
    silent = app.SilentOperation
    opened = []
    try:
        app.SilentOperation = True
        yield app, opened
    finally:
        try:
            for part in reversed(opened):
                part.Close(True)
        finally:
            app.SilentOperation = silent


def shutdown():
    import pythoncom
    if hasattr(_state, "server"):
        app = _state.server
        del _state.server
        try:
            if not app.Visible and not app.Documents.Count:
                app.Quit()
        finally:
            pythoncom.CoUninitialize()


def _translate(app, doc, target, translator_id):
    from win32com.client import CastTo
    path = Path(target).resolve()
    if translator_id != STEP_ID or path.exists():
        raise ValueError("Expected a new STEP destination")
    objects = app.TransientObjects
    step = CastTo(app.ApplicationAddIns.ItemById(STEP_ID), "TranslatorAddIn")
    step.Activate()
    settings = objects.CreateNameValueMap()
    ctx = objects.CreateTranslationContext()
    ctx.Type = 13059
    step.HasSaveCopyAsOptions(doc, ctx, settings)
    settings.SetValue("ApplicationProtocolType", 3)
    file = objects.CreateDataMedium()
    file.FileName = str(path)
    step.SaveCopyAs(doc, ctx, settings, file)
    if path.stat().st_size == 0:
        raise RuntimeError("Empty STEP export")
