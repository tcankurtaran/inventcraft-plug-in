"""Carry an isolated circular emboss through its supporting panel's rigid motion."""
import math
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Circle,GeomAbs_Cone,GeomAbs_Plane
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Pnt,gp_Ax2,gp_Dir,gp_Trsf
from inventcraft.core import kernel as k,sheetmetal as sm
from .ipt_history import box,volume


def move(shape,tr):
    return BRepBuilderAPI_Transform(shape,tr,True).Shape()


def transfer(solid, blank, found, order, xy, t):
    # Only a full circular boundary tangent to one flat panel is eligible.
    # The surrounding collar must be intact and the cutout must not cross a bend.
    result=blank
    for face,where in order:
        if sm._kind(face)!=GeomAbs_Plane:
            continue
        for edge in k.edges(face):
            c=BRepAdaptor_Curve(edge)
            if c.GetType()!=GeomAbs_Circle or c.LastParameter()-c.FirstParameter()<math.tau-1e-6:
                continue
            if not any(sm._kind(f)==GeomAbs_Cone for f in sm._faces_of(found,edge)):
                continue
            along=xy.Multiplied(where)
            centre=c.Circle().Location().Transformed(along)
            x,y,z=centre.Coord()
            if abs(z)>1e-4:
                continue
            r=c.Circle().Radius()
            outer=r+max(t,0.25)
            height=max(r,4*t)
            def cylinder(rad):
                return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x,y,-height),gp_Dir(0,0,1)),rad,2*height).Shape()
            mask=cylinder(outer)
            local=k.boolean(solid,move(mask,along.Inverted()),'intersect')
            patch=move(local,along)
            bounds=box(patch)
            if len(k.solids(patch))!=1 or min(bounds[2]+height,height-bounds[5])<1e-4:
                continue
            ring=k.boolean(mask,cylinder(outer-0.1*t),'cut')
            collar=k.boolean(ring,patch,'intersect')
            expected=math.pi*(outer**2-(outer-.1*t)**2)*t
            if abs(volume(collar)-expected)>1e-4 or abs(k.common_volume(result,collar)-expected)>1e-4:
                continue
            updated=k.boolean(k.boolean(result,mask,'cut'),patch,'join')
            if len(k.solids(updated))!=1 or not k.is_valid(updated):
                continue
            result=updated
    return result
