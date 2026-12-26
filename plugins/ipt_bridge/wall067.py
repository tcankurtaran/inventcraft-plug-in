# Adapted from InventCraft (c) 2026 SIA IITEG, see LICENSE-InventCraft.txt
from __future__ import annotations
from inventcraft.core.features import (FeatureError, KernelError, TopoDS, kernel, math, plane_from_face, provenance)
def build(self, ctx: BuildContext) -> None:
    from inventcraft.core import sheetmetal
    body = ctx.require_shape(self.name)
    edges, lost = self.edges.resolve_all(body)
    if lost and not edges:
        raise FeatureError("%s: its edges no longer exist" % self.name)
    if not edges:
        raise FeatureError("%s: no edges selected" % self.name)
    t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
    r = ctx.evaluate(self.bend_radius, "%s bend radius" % self.name)
    h = ctx.evaluate(self.height, "%s height" % self.name)
    a = ctx.evaluate(self.angle, "%s angle" % self.name)
    # its own gap, or the one of the part's sheet metal rules
    gap = ctx.evaluate(self.miter_gap, "%s miter gap" % self.name) \
        if self.miter_gap.strip() else getattr(ctx, "sheet_gap", None)
    size = ctx.evaluate(self.relief_size, "%s relief size"
                        % self.name) if self.relief_size.strip() \
        else None
    try:
        owner = ctx.require_body(self.name, edges[0])
        original = owner.shape
        owner.shape = sheetmetal.flanges(
            owner.shape, [TopoDS.Edge_s(e) for e in edges], t, r, a, h,
            self.flipped, self.position, gap,
            "meet" if self.automiter else "square", self.relief, size,
            getattr(ctx, "k_factor", 0.44))
    except KernelError as exc:
        raise FeatureError("%s: %s" % (self.name, exc)) from exc
    if len(edges) == 1 and not lost:
        _name_wall(self, ctx, owner, original, TopoDS.Edge_s(edges[0]),
                        t, r, a, h)
    least = sheetmetal.setback(t, r, a)
    if h < least - 1e-6:
        ctx.log.append("%s: a height of %.4g is less than its bend, which "
                       "is %.4g by itself: there is no wall, only the "
                       "bend" % (self.name, h, least))

def _name_wall(self, ctx, owner, original, edge, t, r, a, h):
    # Single straight, right-angle bend. The outer tip edge is the
    # intersection of the wall with its narrow end cap. Their roles
    # stay constant when the height changes, unlike a spatial pick.
    from inventcraft.core import sheetmetal
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    if not provenance.ENABLED or abs(a - 90.0) > 1e-7:
        return
    if BRepAdaptor_Curve(edge).GetType() != GeomAbs_Line:
        return
    frame = sheetmetal.flange_wall_tip(
        original, edge, t, r, a, self.flipped, self.position)
    if frame is None:
        return
    base, up = frame
    point = tuple(b + h * d for b, d in zip(base, up))
    length = kernel.edge_length(edge)
    tips = [e for e in kernel.edges(owner.shape)
            if BRepAdaptor_Curve(e).GetType() == GeomAbs_Line
            and abs(kernel.edge_length(e) - length) < 1e-5
            and math.dist(kernel.edge_middle(e), point) < 1e-5]
    if len(tips) != 1:
        return
    picks = {}
    for face in kernel.faces_beside(owner.shape, tips[0]):
        plane = plane_from_face(face)
        if plane is None:
            return
        dot = abs(sum(x * y for x, y in zip(plane.normal, up)))
        if 1e-6 < dot < 1 - 1e-6:
            return
        picks["flange_tip" if dot > 0.5 else "flange_outer"] = face
    if len(picks) != 2:
        return
    tags = ctx.tags_of(owner) or provenance.FaceTags(owner.shape)
    if tags.count > provenance.MAX_FACES:
        return
    for role, face in picks.items():
        tags.add(face, provenance.role_name(self.id, role))
    owner.tags = tags
