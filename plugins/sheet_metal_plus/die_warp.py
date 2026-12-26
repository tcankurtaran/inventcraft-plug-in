"""Fold embossed sheet in one bend. InventCraft 0.6.7 private adapter, no host mutation.

A conical surface's UV box continues past the trimmed material. Fit one smooth
extension of the correct slab, never a piecewise bend over that entire box.
The surface's 2D trim must retain its original 3D parameter, even for circles.
"""
import numpy as np
from inventcraft.core import kernel as k,warp
from .cross_stamp import bounds
from .geometry import validate,precise_volume
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Pnt2d
from OCP.Geom2d import Geom2d_BSplineCurve
from OCP.TColgp import TColgp_Array1OfPnt2d
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.BRepTools import BRepTools


class DieBend(warp.Bend):
    cylindrical=False

    def points(self,p):
        if not self.cylindrical or np.ndim(p)!=2:
            return super().points(p)
        delta=p-self.o
        theta=(delta@self.u)/self.r
        rad=self.r-delta@self.n
        return (self.o+np.outer(rad*np.sin(theta),self.u)+
                np.outer(self.r-rad*np.cos(theta),self.n)+np.outer(delta@self.t,self.t))


class Carrier(warp._Carrier):
    def face(self,face):
        self.extent=bounds(face,self.warp.u,self.warp.o)
        lo,hi=self.extent
        self.warp.cylindrical=hi>=1.e-5 and lo<=self.warp.length-1.e-5
        return super().face(face)

    def place(self,points):
        if self.extent is not None:
            lo,hi=self.extent
            self.extent=None
            if hi<1.e-5 or lo>self.warp.length-1.e-5:
                return self.warp.rigid(0 if hi<1.e-5 else self.warp.length)
        return super().place(points)

    def on_face(self,edge,face,held,change):
        if change is None:
            return super().on_face(edge,face,held,change)
        curve,lo,hi=warp._pcurve(edge,face)
        matrix,offset=change
        axis=warp._Axis(lo,hi,{})
        def f(values):
            return np.array([tuple(curve.Value(float(v)).Coord()) for v in values])@matrix.T+offset
        while True:
            poles=axis.back@f(axis.at)
            err=np.max(np.abs(axis.probed@poles-f(axis.probe)))
            if err<1.e-8:break
            if not axis.finer():raise ValueError('Yüzey üzerindeki kesim sınırı doğrulanamadı.')
        arr=TColgp_Array1OfPnt2d(1,len(poles))
        for i,(x,y) in enumerate(poles,1):
            arr.SetValue(i,gp_Pnt2d(x,y))
        knots,mults=axis.arrays()
        for i in range(1,knots.Length()+1):
            knots.SetValue(i,held.a+held.b*knots.Value(i))
        return Geom2d_BSplineCurve(arr,knots,mults,warp.DEGREE)


def target_volume(slabs,bend):
    total=0.
    for s in slabs:
        props=GProp_GProps()
        BRepGProp.VolumeProperties_s(s,props,1.e-9)
        centre=np.asarray(props.CentreOfMass().Coord())
        level=bend.level(centre)
        ratio=1.-(centre-bend.o)@bend.n/bend.r if 0<level<bend.length else 1.
        total+=props.Mass()*ratio
    return total


def fold(stamped,m):
    b=DieBend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
    slabs,_=warp._slabs(stamped,b)
    b.check(slabs)
    expected=target_volume(slabs,b)
    faces=TopTools_IndexedMapOfShape()
    counts={}
    for solid in slabs:
        for f in k.faces(solid):
            i=faces.Add(f)
            counts[i]=counts.get(i,0)+1
    builder=Carrier(b,TopTools_IndexedMapOfShape())
    items=[builder.face(faces.FindKey(i)) for i,multiplicity in counts.items() if multiplicity==1]
    solid=warp._solid(items,builder.make)
    BRepTools.Update_s(solid)
    validate(solid)
    if abs(precise_volume(solid)-expected)>.001:
        raise ValueError('Zımba formunun büküm hacmi uyuşmadı.')
    return solid
