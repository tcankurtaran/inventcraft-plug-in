"""Read a local AutoCAD COPYCLIP selection in an isolated Python worker."""
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def clipboard_dwg(sequence):
    import ctypes
    import win32clipboard as cb
    cb.OpenClipboard()
    try:
        if ctypes.windll.user32.GetClipboardSequenceNumber() & 0xffffffff != sequence:
            raise ValueError("Pano değişti. Yeniden Ctrl+V yapın.")
        data = cb.GetClipboardData(cb.RegisterClipboardFormat("AutoCAD.r19"))
        path = Path(data[:520].decode("utf-16-le", "ignore").split("\0")[0])
    finally:
        cb.CloseClipboard()
    temp = Path(os.environ['TEMP']).resolve(strict=True)
    if (not path.is_absolute() or path.drive.lower() != temp.drive.lower()
            or not re.fullmatch(r"A\$C[0-9A-F]{8}\.DWG", path.name, re.I)
            or path.parent.resolve(strict=True) != temp):
        raise ValueError("AutoCAD seçiminin geçici yolu geçersiz.")
    if path.resolve(strict=True).parent != temp or path.is_symlink():
        raise ValueError("Bağlantılı seçim kabul edilmiyor.")
    return path


def convert(path, directory):
    core = Path(r"C:\Program Files\Autodesk\AutoCAD 2017\accoreconsole.exe")
    local = directory / "selection.dwg"
    target = local.with_suffix(".dxf")
    script = local.with_suffix(".scr")
    with path.open("rb") as src:
        if src.read(4) != b"AC10" or src.seek(0, 2) > 64 * 1024**2:
            raise ValueError("DWG başlığı veya boyutu geçersiz (en fazla 64 MiB).")
        src.seek(0)
        with local.open("xb") as dest:
            shutil.copyfileobj(src, dest)
    script.write_text('_.DXFOUT\n"' + str(target) + '"\n16\n_.QUIT\n_Y\n', encoding="mbcs")
    result = subprocess.run([str(core), "/i", str(local), "/s", str(script), "/l", "en-US"],
                            cwd=directory, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode or not target.exists():
        raise ValueError("AutoCAD seçimi DXF biçimine çeviremedi.")
    return target


def read(sequence):
    path = clipboard_dwg(sequence)
    with tempfile.TemporaryDirectory(prefix="IC-Pano-") as folder:
        target = convert(path, Path(folder))
        import ezdxf
        return extract(ezdxf.readfile(target))


def extract(doc):
    from ezdxf import units
    from ezdxf.math import Vec3
    from ezdxf import bbox
    factor = units.conversion_factor(doc.units, units.MM) if doc.units else 1.0
    counts = {}
    out = dict(lines=[], circles=[], arcs=[], splines=[])
    base_z = None
    budget = 0

    def xy(p):
        nonlocal base_z
        p = Vec3(p)
        if base_z is None:
            base_z = p.z
        if abs((p.z - base_z) * factor) > 1e-6:
            raise ValueError("Seçim tek bir XY düzleminde olmalı.")
        return (p.x * factor, p.y * factor)

    def reject(child, reason):
        raise ValueError("Blok dönüştürülemedi: " + child.dxftype() + " " + str(reason))

    def visit(e, depth=0):
        nonlocal budget
        budget += 1
        if depth > 16 or budget > 1500:
            raise ValueError("Çok karmaşık seçim. Daha küçük bir grup seçin.")
        kind = e.dxftype()
        counts[kind] = counts.get(kind, 0) + 1
        p = e.dxf
        if kind == "INSERT":
            if e.attribs:
                raise ValueError("Öznitelikli blok için önce geometriyi ayırın.")
            for block in e.multi_insert() if e.mcount > 1 else (e,):
                for child in block.virtual_entities(skipped_entity_callback=reject):
                    visit(child, depth+1)
        elif kind in ("LWPOLYLINE", "POLYLINE"):
            if kind == "POLYLINE" and not e.is_2d_polyline:
                raise ValueError("Yalnız 2B POLYLINE destekleniyor.")
            if e.has_width:
                raise ValueError("Kalın polyline için önce konturu çıkarın.")
            for child in e.virtual_entities():
                visit(child, depth+1)
        elif kind == "LINE":
            a, b = xy(p.start), xy(p.end)
            if math.dist(a, b) < 1e-7:
                raise ValueError("Sıfır boyda çizgi.")
            out["lines"].append((a, b))
        elif kind in ("ARC", "CIRCLE"):
            if abs(abs(p.extrusion.z)-1) > 1e-9 or math.hypot(p.extrusion.x,p.extrusion.y)>1e-9:
                raise ValueError("Eğik yay veya çember.")
            c = xy(e.ocs().to_wcs(p.center))
            r = p.radius * factor
            if r < 1e-7:
                raise ValueError("Geçersiz yarıçap.")
            if kind == "CIRCLE":
                out["circles"].append((c, r))
            else:
                a, b = p.start_angle, p.end_angle
                if p.extrusion.z < 0:
                    a, b = 180-b, 180-a
                out["arcs"].append((c, r, a % 360, b % 360))
        elif kind == "SPLINE":
            points = []
            for v in e.flattening(0.005 / factor, segments=8):
                point = xy(v)
                if not points or math.dist(points[-1], point) > 1e-8:
                    points.append(point)
                if len(points)>800:
                    raise ValueError("Spline örnek sayısı 800'ü aşıyor.")
            if len(points)<2:
                raise ValueError("Boş spline.")
            if e.closed and math.dist(points[0],points[-1])>1e-7:
                points.append(points[0])
            out["splines"].append(points)
        else:
            raise ValueError("Desteklenmeyen nesne: " + kind + ". Yalnız 2B geometri seçin.")

    for e in doc.modelspace():
        visit(e)
    if not any(out.values()):
        raise ValueError("Seçimde çizilebilir geometri yok.")
    bounds = bbox.extents(doc.modelspace())
    return dict(data=out, units=int(doc.units), factor=factor, counts=counts,
                base=[v * factor for v in bounds.extmin.xy][:2])


if __name__ == "__main__":
    try:
        print(json.dumps(read(int(sys.argv[1])), allow_nan=False))
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
