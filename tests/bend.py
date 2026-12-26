"""Synthetic dimensions only. Run with Python 3.11, no CAD required."""
import math
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugins/ipt_bridge'))
from ipt_table import read_table, allowance, lookup

with tempfile.TemporaryDirectory() as tmp:
    sample=Path(tmp)/'sample.txt'
    sample.write_text('/U mm\n/S 2\n/R 1 3\n/A 90 1 3\n/A 120 2 4\n','ascii')
    data=read_table(sample)
    assert abs(allowance(data,2,2,math.pi/2)-6)<1e-8
    assert abs(lookup([(120,4),(90,2)],105)-3)<1e-8
    try:
        allowance(data,2,10,math.pi/2)
    except ValueError:
        pass
    else:
        raise AssertionError('An out-of-range radius must not silently extrapolate')
print('OK: bend table parsing, interpolation and range checks')
