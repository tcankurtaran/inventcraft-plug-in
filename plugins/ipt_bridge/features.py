"""Runtime classes for existing documents. No COM dependencies."""
from dataclasses import dataclass
from OCP.TopoDS import TopoDS
from inventcraft.core import kernel
from inventcraft.core.features import Feature, FeatureError, FlangeFeature, ExtrudeFeature
from .ipt_table import allowance


@dataclass
class CenteredFlangeFeature(FlangeFeature):
    """One centred adjacent bend with two straight end clearances."""

    type_name: str = "centered_flange"
    width: str = ""
    gap_width: str = ""
    gap_depth: str = ""

    def field_dict(self):
        return dict(super().field_dict(), width=self.width,
                    gap_width=self.gap_width, gap_depth=self.gap_depth)

    def load_fields(self, data):
        super().load_fields(data)
        self.width = data["width"]
        self.gap_width = data["gap_width"]
        self.gap_depth = data["gap_depth"]

    def build(self, ctx):
        from inventcraft.core import sheetmetal as sm
        body = ctx.require_shape(self.name)
        edges, lost = self.edges.resolve_all(body)
        if lost or len(edges) != 1 or self.position != sm.ADJACENT:
            raise FeatureError("Expected one adjacent centred bend")
        edge = TopoDS.Edge_s(edges[0])
        owner = ctx.require_body(self.name, edge)
        shape = owner.shape
        t, r, angle, h, width, gap, depth = [
            ctx.evaluate(expr, self.name) for expr in
            (self.thickness, self.bend_radius, self.angle, self.height,
             self.width, self.gap_width, self.gap_depth)]
        length = kernel.edge_length(edge)
        margin = (length - width) / 2
        if min(width, gap, depth) <= 0 or margin < gap:
            raise FeatureError("Centred width and reliefs must fit the edge")
        _, tool = sm.flange_tools(shape, edge, t, r, angle, h, self.flipped,
                                  self.position, relief=(margin, margin))
        # Construct the clearance tools in the original edge frame. A cut
        # splits that edge, so the frame must be captured before either cut.
        a, b = sm.edge_ends_ordered(edge)
        d = sm._unit(sm._sub(b, a))
        faces = sorted(kernel.faces_beside(shape, edge),
                       key=kernel.face_area, reverse=True)
        n, side = (sm.face_normal(f, sm._mid(edge)) for f in faces)
        for low in (margin - gap, margin + width):
            poly = sm.BRepBuilderAPI_MakePolygon()
            for u, v in ((low, 1e-4), (low+gap, 1e-4),
                         (low+gap, -depth), (low, -depth)):
                point = sm._add(sm._add(a, sm._mul(d, u)), sm._mul(side, v))
                poly.Add(sm.gp_Pnt(*sm._add(point, sm._mul(n, 1e-4))))
            poly.Close()
            plane = sm.BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
            vec = sm.gp_Vec(*sm._mul(n, -(t + 2e-4)))
            cutter = sm.BRepPrimAPI_MakePrism(plane, vec).Shape()
            shape = kernel.boolean(shape, cutter, "cut")
        owner.shape = kernel.boolean(shape, tool, "join")


@dataclass
class IptSolidTool(Feature):
    """Frozen feature operand, kept separate from editable sketch operations."""
    table_allowance = staticmethod(allowance)
    type_name: str = "ipt_solid_tool"
    name: str = "Inventor solid tool"
    operation: str = "join"
    payload: str = ""
    source_kind: str = ""

    def build(self, ctx):
        if self.operation == 'pair':
            from dataclasses import replace
            cut, add = self.payload.split(':')
            for op, data in [('cut',cut),('join',add)]:
                replace(self,operation=op,payload=data).build(ctx)
            return
        import io, base64, zlib
        from OCP.BRep import BRep_Builder
        from OCP.BRepTools import BRepTools
        from OCP.TopoDS import TopoDS_Shape
        blob = zlib.decompressobj()
        data = blob.decompress(base64.b64decode(self.payload, validate=True), 64000000)
        if not blob.eof or self.operation not in ("join", "cut"):
            raise FeatureError("Invalid Inventor operand")
        shape = TopoDS_Shape()
        BRepTools.Read_s(shape, io.BytesIO(data), BRep_Builder())
        if shape.IsNull() or not kernel.is_valid(shape):
            raise FeatureError("Invalid Inventor shape")
        ctx.apply(shape, self.operation, self.id, targets=self.solids)

    def field_dict(self):
        return dict(operation=self.operation, payload=self.payload, source_kind=self.source_kind)

    def load_fields(self, data):
        self.operation = data["operation"]
        self.payload = data["payload"]
        self.source_kind = data["source_kind"]


@dataclass
class DirectionalCut(ExtrudeFeature):
    """Through all in one direction only. Re-evaluate reach on each rebuild."""
    type_name: str = 'ipt_directional_cut'

    def _tool(self, ctx, profile, plane, normal, taper, sign):
        if self.extent != 'through_all':
            return super()._tool(ctx, profile, plane, normal, taper, sign)
        from inventcraft.core.features import _through_all_reach
        return self._prism(ctx, profile, normal, sign*_through_all_reach(ctx.shape, plane), 0.0)
