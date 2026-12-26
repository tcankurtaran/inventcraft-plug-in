# Adapted from InventCraft (c) 2026 SIA IITEG, see LICENSE-InventCraft.txt
from __future__ import annotations
from inventcraft.core.sheetmetal import (BRepAdaptor_Surface, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform, BRepPrimAPI_MakePrism, FlatPattern, GeomAbs_Cylinder, GeomAbs_Plane, KernelError, TopAbs_EDGE, TopAbs_SOLID, TopoDS, _add, _cross, _dot, _edge_ends, _faces_of, _has_cylinder, _inside, _is_line, _kind, _merge_flat, _mid, _mul, _neighbours, _sub, _tangent, _unit, _unrolled, _v, base_face, face_normal, gp_Ax1, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec, kernel, math, thickness_of)
def unfold(shape: TopoDS_Shape, k_factor: float = 0.44,
           base: Optional[TopoDS_Shape] = None,
           thickness: Optional[float] = None, preserve_form: bool = False) -> FlatPattern:
    """Lay a sheet metal body flat.  See the module's description."""
    solids = kernel.explore(shape, TopAbs_SOLID)
    if not solids:
        raise KernelError("there is no solid to lay flat")
    solid = max(solids, key=kernel.volume) if base is None else next(
        (s for s in solids if any(f.IsSame(base) for f in kernel.faces(s))),
        solids[0])
    base = base if base is not None else base_face(solid)
    t = thickness if thickness is not None else thickness_of(solid, base)
    found = _neighbours(solid)

    centre = kernel.point_on_face(base) or kernel.shape_centre(base)
    normal = face_normal(base, centre)
    # the flat lies on the XY plane: the base face's plane, seen from its
    # outside, with Z its normal
    xdir = _unit(_cross(normal, (0.0, 0.0, 1.0))) if abs(normal[2]) < 0.9 \
        else _unit(_cross(normal, (1.0, 0.0, 0.0)))
    to_xy = gp_Trsf()
    # a point's coordinates in the base face's own frame: the base face
    # lands on XY, facing up.  (The two-frame form maps the other way, which
    # went unnoticed while every base face lay at height nought.)
    to_xy.SetTransformation(gp_Ax3(gp_Pnt(*centre), gp_Dir(*normal),
                                   gp_Dir(*xdir)))
    placed: Dict[int, gp_Trsf] = {}
    order: List[Tuple[TopoDS_Shape, gp_Trsf]] = []
    strips: List[TopoDS_Shape] = []
    bends = []
    infos: List[Dict[str, Any]] = []

    def key(face) -> int:
        return hash(face)

    def seen(face) -> bool:
        return any(face.IsSame(f) for f, _t in order)

    queue = [(base, gp_Trsf())]
    order.append((base, gp_Trsf()))
    while queue:
        face, where = queue.pop(0)
        for edge in kernel.explore(face, TopAbs_EDGE):
            for other in _faces_of(found, edge):
                if other.IsSame(face) or seen(other):
                    continue
                if not _tangent(found, face, other, edge):
                    continue
                kind = _kind(other)
                if kind == GeomAbs_Plane:
                    order.append((other, where))
                    queue.append((other, where))
                elif kind == GeomAbs_Cylinder and _kind(face) == GeomAbs_Plane:
                    made = _unbend(solid, found, face, other, edge, where, t,
                                   k_factor)
                    if made is None:
                        continue
                    children, child_where, strip, bend, info = made
                    order.append((other, where))      # marks it done
                    strips.append(strip)
                    bends.append(bend)
                    infos.append(info)
                    for child in children:
                        if not seen(child):
                            order.append((child, child_where))
                            queue.append((child, child_where))

    from inventcraft.core.sheet import through_face
    flat_faces = []
    pockets = 0
    for face, where in order:
        if _kind(face) != GeomAbs_Plane:
            continue
        whole, closed = through_face(solid, TopoDS.Face_s(face))
        pockets += closed
        moved = BRepBuilderAPI_Transform(whole, where, True).Shape()
        flat_faces.append(moved)
    flat_faces.extend(strips)
    on_xy = _merge_flat([BRepBuilderAPI_Transform(f, to_xy, True).Shape()
                         for f in flat_faces])
    result = FlatPattern(faces=kernel.faces(on_xy), thickness=t)
    # Everything the walk reached, laid flat and given the thickness, is
    # the body again but for the small difference the bends make.  A
    # sharp corner, a bend that is not a cylinder, or a body that is not
    # one thickness leaves a great deal behind; Inventor will not lay
    # those flat, and neither does this.
    flat_area = sum(kernel.face_area(f) for f in result.faces)
    body = kernel.volume(solid)
    if body > 0 and abs(body - flat_area * t) > 0.03 * body:
        raise KernelError(
            "the body cannot be laid flat: it has a corner that is not a "
            "bend (sharp, or not round), or it is not all one thickness")
    result.bend_info = infos
    if pockets:
        result.left_out.append(
            "%d pocket%s not go through, and %s not in the flat pattern" % (
                pockets, " does" if pockets == 1 else "s do",
                "is" if pockets == 1 else "are"))
    # Under that much it is laid flat, but what is missing is said.  A bend
    # is a little more or less in the flat than in the part, at the
    # K-factor: taken back out, so a small lip shows for what it is
    laid = flat_area * t
    for strip, info in zip(strips, infos):
        r = info["radius"]
        laid += kernel.face_area(strip) * t * (
            (r + t / 2.0) * math.radians(info["angle"]) / max(info["allowance"], 1e-9) - 1.0)
    missing = body - laid
    if preserve_form and bends and len(solids)==1:
        from .forms06 import transfer
        original=BRepPrimAPI_MakePrism(result.outline(),gp_Vec(0,0,-t)).Shape()
        revised=transfer(solid,original,found,order,to_xy,t)
        if revised is not original:
            missing -= kernel.volume(revised)-kernel.volume(original)
            result.formed_solid=kernel.unify(revised)
    if preserve_form and not bends and len(solids)==1:
        # An unbent blank retains the punch form in its 3D flat representation.
        pass
    elif missing > max(12.0 * t ** 3, 1e-4 * body):
        result.left_out.append(
            "%.4g mm3 of the part is not in the flat pattern: something is "
            "joined on without a bend" % missing)
    others = len(solids) - 1
    if others:
        result.left_out.append(
            "%d other solid%s in the part %s not in the flat pattern"
            % (others, "" if others == 1 else "s",
               "is" if others == 1 else "are"))
    for (a, b), angle in bends:
        pa = gp_Pnt(*a).Transformed(to_xy)
        pb = gp_Pnt(*b).Transformed(to_xy)
        result.bends.append(((pa.X(), pa.Y()), (pb.X(), pb.Y()), angle))
    try:
        result.solid = BRepPrimAPI_MakePrism(
            result.outline(), gp_Vec(0.0, 0.0, -t)).Shape()
    except Exception:
        result.solid = None
    if preserve_form and not bends and len(solids)==1:
        result.solid = BRepBuilderAPI_Transform(solid, to_xy, True).Shape()
    if hasattr(result,'formed_solid'):
        result.solid=result.formed_solid
    return result

def _unbend(solid, found, face, bend, edge, where: gp_Trsf, t: float,
            k: float):
    """Lay one bend flat: the strip it becomes, the face beyond it and how
    that face moves, and the bend line.  None for a bend it cannot read."""
    surface = BRepAdaptor_Surface(TopoDS.Face_s(bend))
    cylinder = surface.Cylinder()
    radius = cylinder.Radius()
    axis = cylinder.Axis()
    a_loc, a_dir = _v(axis.Location()), _v(axis.Direction())
    angle = abs(surface.LastUParameter() - surface.FirstUParameter())
    if angle < 1e-9 or angle > 2.0 * math.pi - 1e-6:
        return None

    # the far straight edge of the bend, and the face beyond it
    lines = [e for e in kernel.explore(bend, TopAbs_EDGE)
             if _is_line(e) and not e.IsSame(edge)]
    near_mid = _mid(edge)
    far = None
    off = _sub(near_mid, a_loc)
    r0 = _unit(_sub(off, _mul(a_dir, _dot(off, a_dir))))
    widest = 1e-6
    children: List[TopoDS_Shape] = []
    beyond = None

    def past(e):
        """The flat face that carries on from the bend across an edge."""
        return next((f for f in _faces_of(found, e)
                     if not f.IsSame(bend) and not f.IsSame(face)
                     and _kind(f) == GeomAbs_Plane
                     and _tangent(found, bend, f, e)), None)
    for e in lines:
        m = _mid(e)
        off = _sub(m, a_loc)
        radial = _sub(off, _mul(a_dir, _dot(off, a_dir)))
        if abs(math.sqrt(_dot(radial, radial)) - radius) > 1e-4:
            continue
        # the far edge is the one turned furthest from the near one: a
        # relief cut part way round leaves straight edges between.  One the
        # sheet carries on from comes first: a notch at the wall's foot
        # leaves a bare piece of the same edge beside it, as far round
        turned = math.acos(max(-1.0, min(1.0, _dot(_unit(radial), r0))))
        if turned < 1e-6:
            continue
        child = past(e)
        if child is not None:
            children.append(child)
            if beyond is None:
                beyond = e
        if turned > widest:
            widest, far = turned, e
    far = beyond if beyond is not None else far
    if far is None:
        return None

    # inner or outer side: material just outside this radius means inner
    mid_u = (surface.FirstUParameter() + surface.LastUParameter()) / 2.0
    mid_v = (surface.FirstVParameter() + surface.LastVParameter()) / 2.0
    p = _v(surface.Value(mid_u, mid_v))
    off = _sub(p, a_loc)
    radial = _unit(_sub(off, _mul(a_dir, _dot(off, a_dir))))
    inner = _inside(solid, _add(p, _mul(radial, t / 2.0)))
    r_inner = radius if inner else radius - t
    # The bend's other side must be the same cylinder a thickness further
    # in or out, about the same axis: a bend whose two sides do not share
    # a centre is not a bend of this sheet, and Inventor will not lay it
    # flat either
    other = radius - t if not inner else radius + t
    if not _has_cylinder(solid, a_loc, a_dir, other):
        raise KernelError(
            "a bend's inside and outside are not about the same centre, "
            "so it cannot be laid flat")
    rule = 'linear'
    if isinstance(k, dict):
        from inventcraft.core.features import FEATURE_TYPES
        providers = [cls.table_allowance for cls in FEATURE_TYPES.values()
                     if hasattr(cls, "table_allowance")]
        if len(providers) != 1:
            raise KernelError("One active bend table provider is required")
        allowance, = providers
        try:
            length = allowance(k["sheets"], t, r_inner, angle)
            rule = 'table'
        except ValueError:
            length = angle * (r_inner + k["fallback_k"] * t)
            rule = 'outside_table_linear'
    else:
        length = angle * (r_inner + k * t)

    # which way is away from the face, in its plane, across the edge
    n_face = face_normal(face, near_mid)
    e0, e1 = _edge_ends(edge)
    d = _unit(_sub(e1, e0))
    # the bend's whole root, not only the part of it the face shares: a
    # bend relief or a notch beside it leaves the rest of the root on
    # another face, and the strip is still the bend's full length
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    along = [0.0, _dot(_sub(e1, e0), d)]
    for vertex in kernel.explore(bend, TopAbs_VERTEX):
        rel = _sub(_v(BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertex))), e0)
        off = _sub(rel, _mul(d, _dot(rel, d)))
        if _dot(off, off) < 1e-8:
            along.append(_dot(rel, d))
    e0, e1 = _add(e0, _mul(d, min(along))), _add(e0, _mul(d, max(along)))
    u = _unit(_cross(d, n_face))
    if _dot(_sub(p, near_mid), u) < 0:
        u = _mul(u, -1.0)

    # turn the far side back about the bend's axis until its edge lies on
    # the near one, then slide it out by the bend's flat length
    best = None
    for sign in (1.0, -1.0):
        turn = gp_Trsf()
        turn.SetRotation(gp_Ax1(gp_Pnt(*a_loc), gp_Dir(*a_dir)),
                         sign * angle)
        m = gp_Pnt(*_mid(far)).Transformed(turn)
        rel = _sub(_v(m), e0)
        miss = _sub(rel, _mul(d, _dot(rel, d)))
        gap = math.sqrt(_dot(miss, miss))
        if best is None or gap < best[0]:
            best = (gap, turn)
    turn = best[1]
    slide = gp_Trsf()
    slide.SetTranslation(gp_Vec(*_mul(u, length)))
    local = slide.Multiplied(turn)
    child_where = where.Multiplied(local)

    # the strip, between the near edge and where it has slid to; a bend
    # with a relief or a tear cut in it is unrolled as it is
    strip = _unrolled(bend, a_loc, a_dir, near_mid, p, e0, d, u,
                      length / angle, where)
    if strip is None:
        corners = [e0, e1, _add(e1, _mul(u, length)),
                   _add(e0, _mul(u, length))]
        poly = BRepBuilderAPI_MakePolygon()
        for c in corners:
            poly.Add(gp_Pnt(*c).Transformed(where))
        poly.Close()
        strip = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    half = _mul(u, length / 2.0)
    line = (_v(gp_Pnt(*_add(e0, half)).Transformed(where)),
            _v(gp_Pnt(*_add(e1, half)).Transformed(where)))
    # Limit the bend centreline to stock present at half allowance.
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    probe = BRepBuilderAPI_MakeEdge(gp_Pnt(*line[0]), gp_Pnt(*line[1])).Edge()
    clip = BRepAlgoAPI_Common(probe, strip)
    if clip.IsDone():
        segments = kernel.explore(clip.Shape(), TopAbs_EDGE)
        if len(segments) == 1:
            line = _edge_ends(segments[0])
    # which way it folds: the axis on the outward side of the face the
    # walk came along (the front, the side the flat lies on) is a bend
    # toward the front
    front = _dot(_sub(a_loc, near_mid), n_face) > 0.0
    info = {"radius": r_inner, "angle": math.degrees(angle),
            "allowance": length, "method": rule, "toward": "front" if front else "back"}
    return children, child_where, strip, (line, math.degrees(angle)), info

def flat_pattern(doc) -> FlatPattern:
    """The part's body laid flat with its K-factor."""
    if doc.sheet_metal is None:
        raise KernelError("the part is not sheet metal")
    shape = getattr(doc, "shape", None)
    if shape is None or not kernel.is_valid(shape):
        raise KernelError("there is no body to lay flat yet")
    scope = doc.parameter_scope()
    from inventcraft.core.params import evaluate
    k = float(evaluate(doc.sheet_metal.k_factor, scope))
    t = float(evaluate(doc.sheet_metal.thickness, scope))
    if not 0.0 <= k <= 1.0:
        raise KernelError("the K-factor must be between 0 and 1")
    base = None
    if doc.sheet_metal.base:
        from inventcraft.core.naming import RefSet
        found = RefSet.from_list(doc.sheet_metal.base).resolve_all(shape)[0]
        if not found:
            raise KernelError("the base face it was converted from is gone; "
                              "convert it again")
        base = found[0]
    rule = dict(doc.sheet_metal.bend_table, fallback_k=k) if doc.sheet_metal.bend_table else k
    formed = any(getattr(f, "source_kind", "") == "tool" for f in doc.features)
    flat = unfold(shape, rule, base=base, thickness=t, preserve_form=formed)
    for feature in doc.sheet_metal.flat_features:
        if feature.suppressed:
            continue
        feature.error = ""
        try:
            flat = feature.apply(flat, scope)
        except (KernelError, ValueError) as exc:
            feature.error = str(exc)
    return flat
