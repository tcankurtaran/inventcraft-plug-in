"""Inventor correction tables. Internal lengths in mm, angles in degrees."""
import math


def read_table(path):
    scales={'cm':10., 'mm':1., 'in':25.4}
    scale=None
    result=[]
    for line in path.read_bytes().decode('latin1').splitlines():
        parts=line.replace(',','.').split()
        if not parts:
            continue
        key, *fields = parts
        if key=='/U':
            scale=scales[fields[0].lower()]
        if key=='/S':
            result.append(dict(t=float(fields[0])*scale, rows=[]))
        if key=='/R':
            result[-1]['r']=[float(x)*scale for x in fields]
        if key=='/A':
            values=[float(x)*scale for x in fields[1:]]
            if len(values)!=len(result[-1]['r']):
                raise ValueError('Incomplete bend table row')
            result[-1]['rows'].append([float(fields[0]),values])
    if not result or not all(row['rows'] for row in result):
        raise ValueError('Empty bend table')
    return result


def lookup(points,x,eps=1e-5):
    ordered=sorted(points)
    for a,y in ordered:
        if abs(a-x)<=eps:
            return y
    for (a,v),(b,w) in zip(ordered,ordered[1:]):
        if a<x<b:
            return v+(x-a)*(w-v)/(b-a)
    raise ValueError('Outside bend table range: %g' % x)


def allowance(table,t,r,angle):
    """Outer tangent dimensions minus the tabulated bend deduction."""
    row,=[s for s in table if abs(s['t']-t)<1e-5]
    opening=180-math.degrees(angle)
    deduction=lookup([(a,lookup(zip(row['r'],vals),r,.004)) for a,vals in row['rows']],opening,.0004)
    setback=(r+t)*math.tan(min(angle,math.pi/2)/2)
    length=2*setback-deduction
    if not math.isfinite(length) or length<=0:
        raise ValueError('Invalid bend allowance')
    return length
