"""OpenCascade (OCP) 3D 内核封装：
- 读取 STEP / IGES / BREP / STL 3D 数模与同域面合并
- 精确 B-Rep 消隐 (HLRBRep_Algo) 与快速网格消隐 (HLRBRep_PolyAlgo)
- 解析提取真实解析曲线 (LINE / CIRCLE / ARC / ELLIPSE / POLYLINE)
- 自动识别孔/轴回转特征生成圆心十字与对称中心线
- 支持全剖、半剖、阶梯剖、斜剖三维布尔剖切与带内孔孤岛的剖面填充域提取
"""
from __future__ import annotations

import math
import os
from typing import Iterable, List, Optional, Sequence, Tuple

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepLib import BRepLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import (
    GeomAbs_Circle,
    GeomAbs_Cone,
    GeomAbs_Cylinder,
    GeomAbs_Ellipse,
    GeomAbs_Line,
    GeomAbs_Plane,
)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import (
    HLRBRep_Algo,
    HLRBRep_HLRToShape,
    HLRBRep_PolyAlgo,
    HLRBRep_PolyHLRToShape,
)
from OCP.TopAbs import (
    TopAbs_EDGE,
    TopAbs_FACE,
    TopAbs_REVERSED,
    TopAbs_SHELL,
    TopAbs_WIRE,
)
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Face, TopoDS_Shape, TopoDS_Wire

from . import math3d as m3
from .entities import (
    LAYER_HIDDEN,
    LAYER_TANGENT_HID,
    LAYER_TANGENT_VIS,
    LAYER_VISIBLE,
    Arc2D,
    AxisLine2D,
    CenterMark2D,
    Circle2D,
    Ellipse2D,
    HatchRegion2D,
    Line2D,
    Polyline2D,
    Prim2D,
    ProjectedView,
    clean_primitives,
    dedupe_axis_lines,
    dedupe_center_marks,
    ensure_orientation,
)
from .math3d import Vec2, Vec3


# 兼容 OCP 7.x (_s 后缀) 与 OCP 8.x 静态方法
def _static(cls, name: str):
    return getattr(cls, name + "_s", None) or getattr(cls, name)


_to_edge = _static(TopoDS, "Edge")
_to_face = _static(TopoDS, "Face")
_to_wire = _static(TopoDS, "Wire")
_to_shell = _static(TopoDS, "Shell")
_outer_wire = _static(BRepTools, "OuterWire")
_brep_read = _static(BRepTools, "Read")
_build_curves3d = _static(BRepLib, "BuildCurves3d")
_bnd_add = _static(BRepBndLib, "Add")
_triangulation = _static(BRep_Builder, "MakeFace")  # placeholder check


def iter_subshapes(shape: TopoDS_Shape, kind) -> Iterable:
    cast = {
        TopAbs_EDGE: _to_edge,
        TopAbs_FACE: _to_face,
        TopAbs_WIRE: _to_wire,
        TopAbs_SHELL: _to_shell,
    }[kind]
    exp = TopExp_Explorer(shape, kind)
    while exp.More():
        yield cast(exp.Current())
        exp.Next()


def get_bounding_box(shape: TopoDS_Shape) -> Tuple[Vec3, Vec3]:
    box = Bnd_Box()
    _bnd_add(shape, box)
    if box.IsVoid():
        return ((-1.0, -1.0, -1.0), (1.0, 1.0, 1.0))
    pmin, pmax = box.CornerMin(), box.CornerMax()
    return ((pmin.X(), pmin.Y(), pmin.Z()), (pmax.X(), pmax.Y(), pmax.Z()))


def unify_same_domain(shape: TopoDS_Shape) -> TopoDS_Shape:
    """合并同一解析几何面上的碎片面与冗余拼缝边（例如两半圆柱拼成的整孔）。"""
    try:
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
        up = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
        up.Build()
        res = up.Shape()
        if res is not None and not res.IsNull():
            return res
    except Exception:
        pass
    return shape


def _load_stl_as_shape(path: str) -> TopoDS_Shape:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
    from OCP.StlAPI import StlAPI_Reader

    raw = TopoDS_Shape()
    if not StlAPI_Reader().Read(raw, path):
        raise RuntimeError(f"无法读取 STL 模型: {path}")
    sew = BRepBuilderAPI_Sewing(1e-4)
    sew.Add(raw)
    sew.Perform()
    sewn = sew.SewedShape()
    try:
        for sh in iter_subshapes(sewn, TopAbs_SHELL):
            mk = BRepBuilderAPI_MakeSolid(sh)
            if mk.IsDone():
                return mk.Solid()
    except Exception:
        pass
    return sewn


def load_3d_model(path: str, unify: bool = True) -> TopoDS_Shape:
    """读取 STEP/STP/IGES/IGS/BREP/STL 3D 数模。"""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"未找到模型文件: {path}")
    ext = os.path.splitext(path)[1].lower()
    if ext in (".step", ".stp"):
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_Reader

        reader = STEPControl_Reader()
        if reader.ReadFile(path) != IFSelect_RetDone:
            raise RuntimeError(f"STEP 文件读取失败: {path}")
        reader.TransferRoots()
        shape = reader.OneShape()
    elif ext in (".iges", ".igs"):
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.IGESControl import IGESControl_Reader

        reader = IGESControl_Reader()
        if reader.ReadFile(path) != IFSelect_RetDone:
            raise RuntimeError(f"IGES 文件读取失败: {path}")
        reader.TransferRoots()
        shape = reader.OneShape()
    elif ext in (".brep", ".brp"):
        shape = TopoDS_Shape()
        if not _brep_read(shape, path, BRep_Builder()):
            raise RuntimeError(f"BREP 文件读取失败: {path}")
    elif ext == ".stl":
        shape = _load_stl_as_shape(path)
        unify = True
    else:
        raise ValueError(f"不支持的 3D 格式 {ext!r}（支持 .step/.stp/.iges/.igs/.brep/.stl）")

    if shape is None or shape.IsNull():
        raise RuntimeError("读取到的 3D 几何体为空")
    if unify:
        shape = unify_same_domain(shape)
    return shape


def sample_wireframe_3d(shape: TopoDS_Shape, deflection: float = 0.5) -> List[List[Vec3]]:
    """提取 3D 模型的边线采样，用于 GUI 中的轻量 3D 方位与剖切平面交互预览。"""
    polylines: List[List[Vec3]] = []
    for edge in iter_subshapes(shape, TopAbs_EDGE):
        pts = discretize_edge_3d(edge, deflection=deflection)
        if len(pts) >= 2:
            polylines.append(pts)
    return polylines


def discretize_edge_3d(edge, deflection: float = 0.05) -> List[Vec3]:
    ad = BRepAdaptor_Curve(edge)
    u1, u2 = ad.FirstParameter(), ad.LastParameter()
    pts: List[Vec3] = []
    try:
        disc = GCPnts_QuasiUniformDeflection(ad, max(deflection, 1e-3))
        if disc.IsDone() and disc.NbPoints() >= 2:
            for i in range(1, disc.NbPoints() + 1):
                p = disc.Value(i)
                pts.append((p.X(), p.Y(), p.Z()))
    except Exception:
        pts = []
    if not pts:
        n = 32
        for i in range(n + 1):
            p = ad.Value(u1 + (u2 - u1) * i / n)
            pts.append((p.X(), p.Y(), p.Z()))
    if edge.Orientation() == TopAbs_REVERSED:
        pts.reverse()
    return pts


# ----------------------------------------------------------------------
# 2D 投影曲线解析转换（保留真实 LINE / CIRCLE / ARC / ELLIPSE）
# ----------------------------------------------------------------------
def _projected_edge_to_prim(edge, deflection: float) -> Optional[Prim2D]:
    ad = BRepAdaptor_Curve(edge)
    ctype = ad.GetType()
    u1, u2 = ad.FirstParameter(), ad.LastParameter()

    if ctype == GeomAbs_Line:
        p1, p2 = ad.Value(u1), ad.Value(u2)
        return Line2D(p1.X(), p1.Y(), p2.X(), p2.Y())

    if ctype == GeomAbs_Circle:
        circ = ad.Circle()
        axz = circ.Axis().Direction().Z()
        if abs(abs(axz) - 1.0) < 1e-5:
            ctr = circ.Location()
            cx, cy, r = ctr.X(), ctr.Y(), circ.Radius()
            if abs((u2 - u1) - 2.0 * math.pi) < 1e-5:
                return Circle2D(cx, cy, r)
            p1, p2 = ad.Value(u1), ad.Value(u2)
            a1 = math.degrees(math.atan2(p1.Y() - cy, p1.X() - cx)) % 360.0
            a2 = math.degrees(math.atan2(p2.Y() - cy, p2.X() - cx)) % 360.0
            if axz < 0:
                a1, a2 = a2, a1
            return Arc2D(cx, cy, r, a1, a2)

    if ctype == GeomAbs_Ellipse:
        el = ad.Ellipse()
        a, b = el.MajorRadius(), el.MinorRadius()
        if a < 1e-6:
            return None
        if b / a < 1e-4:
            # 侧视退化椭圆即为直线段
            p1, p2 = ad.Value(u1), ad.Value(u2)
            return Line2D(p1.X(), p1.Y(), p2.X(), p2.Y())
        axz = el.Axis().Direction().Z()
        if abs(abs(axz) - 1.0) < 1e-5:
            ctr = el.Location()
            xdir = el.XAxis().Direction()
            mx, my = a * xdir.X(), a * xdir.Y()
            ratio = b / a
            if abs((u2 - u1) - 2.0 * math.pi) < 1e-5:
                return Ellipse2D(ctr.X(), ctr.Y(), mx, my, ratio, 0.0, 2.0 * math.pi)
            if axz > 0:
                sp, ep = u1, u2
            else:
                sp, ep = -u2, -u1
            # 归一化参数使 ep > sp
            while sp < 0:
                sp += 2.0 * math.pi
                ep += 2.0 * math.pi
            while ep <= sp:
                ep += 2.0 * math.pi
            return Ellipse2D(ctr.X(), ctr.Y(), mx, my, ratio, sp, ep)

    pts = [(x, y) for x, y, _ in discretize_edge_3d(edge, deflection)]
    if len(pts) < 2:
        return None
    return Polyline2D(pts, closed=False)


# ----------------------------------------------------------------------
# OpenCascade HLR 消隐投影核心
# ----------------------------------------------------------------------
def project_shape_hlr(
    shape: TopoDS_Shape,
    right: Vec3,
    up: Vec3,
    sight: Vec3,
    *,
    include_hidden: bool = True,
    include_tangent: bool = False,
    hlr_mode: str = "exact",
    deflection: float = 0.05,
) -> List[Tuple[str, Prim2D]]:
    """执行消隐投影。
    注意：投影原点固定为世界原点 (0,0,0)，保证各基本视图与剖视图严格满足
    “长对正、高平齐、宽相等”的三维坐标一一对应！
    """
    r = m3.norm(right)
    u = m3.norm(up)
    s = m3.norm(sight)
    # HLRAlgo_Projector 的主方向 Z 指向观察者 (-sight)，X 方向为图纸右向 r，Y 自动为 (-s)×r = u
    ax2 = gp_Ax2(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(-s[0], -s[1], -s[2]), gp_Dir(r[0], r[1], r[2]))
    projector = HLRAlgo_Projector(ax2)

    def _run_exact():
        algo = HLRBRep_Algo()
        algo.Add(shape)
        algo.Projector(projector)
        algo.Update()
        algo.Hide()
        return HLRBRep_HLRToShape(algo)

    def _run_poly():
        BRepMesh_IncrementalMesh(shape, max(deflection, 0.01), False, 0.25, True)
        algo = HLRBRep_PolyAlgo(shape)
        algo.Projector(projector)
        algo.Update()
        hlr_res = HLRBRep_PolyHLRToShape()
        hlr_res.Update(algo)
        return hlr_res

    if hlr_mode == "poly":
        hlr = _run_poly()
    else:
        try:
            hlr = _run_exact()
        except Exception:
            hlr = _run_poly()

    groups: List[Tuple[str, List[TopoDS_Shape]]] = [
        (LAYER_VISIBLE, [hlr.VCompound(), hlr.OutLineVCompound()]),
    ]
    if include_hidden:
        groups.append((LAYER_HIDDEN, [hlr.HCompound(), hlr.OutLineHCompound()]))
    if include_tangent:
        groups.append((LAYER_TANGENT_VIS, [hlr.Rg1LineVCompound()]))
        if include_hidden:
            groups.append((LAYER_TANGENT_HID, [hlr.Rg1LineHCompound()]))

    out: List[Tuple[str, Prim2D]] = []
    for layer_name, comp_list in groups:
        for comp in comp_list:
            if comp is None or comp.IsNull():
                continue
            try:
                _build_curves3d(comp)
            except Exception:
                pass
            for edge in iter_subshapes(comp, TopAbs_EDGE):
                try:
                    prim = _projected_edge_to_prim(edge, deflection)
                except Exception:
                    prim = None
                if prim is not None:
                    out.append((layer_name, prim))
    return out


# ----------------------------------------------------------------------
# 自动中心线与圆心十字提取（孔、轴、锥面）
# ----------------------------------------------------------------------
def extract_center_features(
    shape: TopoDS_Shape, right: Vec3, up: Vec3, sight: Vec3
) -> Tuple[List[CenterMark2D], List[AxisLine2D]]:
    marks: List[CenterMark2D] = []
    axes: List[AxisLine2D] = []
    proj = lambda p: (m3.dot(p, right), m3.dot(p, up))

    for face in iter_subshapes(shape, TopAbs_FACE):
        try:
            surf = BRepAdaptor_Surface(face)
            stype = surf.GetType()
            if stype not in (GeomAbs_Cylinder, GeomAbs_Cone):
                continue
            u_span = abs(surf.LastUParameter() - surf.FirstUParameter())
            # 过滤小于 150° 的圆角过渡面，仅对孔/轴/圆台提取中心线
            if u_span < math.radians(150.0):
                continue
            v1, v2 = surf.FirstVParameter(), surf.LastVParameter()
            if stype == GeomAbs_Cylinder:
                cyl = surf.Cylinder()
                ax = cyl.Axis()
                rad = cyl.Radius()
                z1, z2 = v1, v2
            else:
                cone = surf.Cone()
                ax = cone.Axis()
                ang = cone.SemiAngle()
                rad = max(
                    abs(cone.RefRadius() + v1 * math.sin(ang)),
                    abs(cone.RefRadius() + v2 * math.sin(ang)),
                )
                z1, z2 = v1 * math.cos(ang), v2 * math.cos(ang)

            adir = (ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z())
            aloc = (ax.Location().X(), ax.Location().Y(), ax.Location().Z())
            p1 = m3.add(aloc, m3.scale(adir, z1))
            p2 = m3.add(aloc, m3.scale(adir, z2))

            align = abs(m3.dot(adir, sight))
            if align > 0.9995:
                cx, cy = proj(p1)
                marks.append(CenterMark2D(cx, cy, rad))
            elif align < 0.005:
                q1, q2 = proj(p1), proj(p2)
                axes.append(AxisLine2D(q1[0], q1[1], q2[0], q2[1]))
        except Exception:
            continue

    return dedupe_center_marks(marks), dedupe_axis_lines(axes)


# ----------------------------------------------------------------------
# 剖视图构建（全剖 / 半剖 / 阶梯剖 / 斜剖）与带孤岛剖面线环提取
# ----------------------------------------------------------------------
def build_standard_or_custom_view(
    shape: TopoDS_Shape,
    key: str,
    title: str,
    right: Vec3,
    up: Vec3,
    sight: Vec3,
    *,
    include_hidden: bool = True,
    include_tangent: bool = False,
    include_centerlines: bool = True,
    hlr_mode: str = "exact",
    deflection: float = 0.05,
    show_title: bool = False,
    is_orthographic_aligned: bool = False,
) -> ProjectedView:
    raw_prims = project_shape_hlr(
        shape,
        right,
        up,
        sight,
        include_hidden=include_hidden,
        include_tangent=include_tangent,
        hlr_mode=hlr_mode,
        deflection=deflection,
    )
    cleaned = clean_primitives(raw_prims)
    marks, axes = ([], [])
    if include_centerlines:
        marks, axes = extract_center_features(shape, right, up, sight)
    return ProjectedView(
        key=key,
        title=title,
        right_3d=right,
        up_3d=up,
        sight_3d=sight,
        primitives=cleaned,
        center_marks=marks,
        axis_lines=axes,
        show_title=show_title,
        is_section=False,
        is_orthographic_aligned=is_orthographic_aligned,
    )


def _wire_to_2d_loop(wire: TopoDS_Wire, face: TopoDS_Face, right: Vec3, up: Vec3, deflection: float) -> List[Vec2]:
    pts: List[Vec2] = []
    wexp = BRepTools_WireExplorer(wire, face)
    while wexp.More():
        edge = wexp.Current()
        for p3 in discretize_edge_3d(edge, deflection=max(deflection * 0.5, 0.02)):
            q = (m3.dot(p3, right), m3.dot(p3, up))
            if not pts or math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > 1e-6:
                pts.append(q)
        wexp.Next()
    if len(pts) > 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-5:
        pts.pop()
    return pts


def _face_to_hatch_region(face: TopoDS_Face, right: Vec3, up: Vec3, deflection: float) -> Optional[HatchRegion2D]:
    """从单个剖切断面提取外轮廓(CCW)与全部内孔边界(CW)，确保内孔绝不被填充剖面线。"""
    try:
        ow = _outer_wire(face)
    except Exception:
        ow = None
    if ow is None or ow.IsNull():
        return None
    outer_pts = _wire_to_2d_loop(ow, face, right, up, deflection)
    if len(outer_pts) < 3:
        return None
    outer_ccw = ensure_orientation(outer_pts, ccw=True)
    holes_cw: List[List[Vec2]] = []
    for w in iter_subshapes(face, TopAbs_WIRE):
        if w.IsSame(ow):
            continue
        h_pts = _wire_to_2d_loop(w, face, right, up, deflection)
        if len(h_pts) >= 3:
            holes_cw.append(ensure_orientation(h_pts, ccw=False))
    return HatchRegion2D(outer=outer_ccw, holes=holes_cw)


def _make_cutting_box(
    origin: Vec3,
    normal: Vec3,
    u_axis: Vec3,
    v_axis: Vec3,
    u_range: Tuple[float, float],
    v_range: Tuple[float, float],
    n_depth: float,
) -> TopoDS_Shape:
    """构造位于剖切平面 -normal 侧（观察者侧）的切除长方体：
    因 (u_axis, v_axis, -normal) 构成标准右手正交基：(-normal) × u_axis = +v_axis，
    取 Ax2 主方向为 -normal、X 方向为 u_axis，则盒体精确覆盖：
      u ∈ [u0, u1], v ∈ [v0, v1], (-normal) ∈ [0, n_depth]（即 normal ∈ [-n_depth, 0]）。
    """
    u0, u1 = u_range
    v0, v1 = v_range
    neg_n = (-normal[0], -normal[1], -normal[2])
    corner = m3.add(origin, m3.add(m3.scale(u_axis, u0), m3.scale(v_axis, v0)))
    ax2 = gp_Ax2(gp_Pnt(*corner), gp_Dir(*neg_n), gp_Dir(*u_axis))
    return BRepPrimAPI_MakeBox(ax2, u1 - u0, v1 - v0, n_depth).Shape()


def _collect_cut_faces_from_op(
    op: BRepAlgoAPI_Cut,
    cut_tool: TopoDS_Shape,
    res_shape: TopoDS_Shape,
    plane_origins_normals: Sequence[Tuple[Vec3, Vec3]],
    tol: float,
) -> List[TopoDS_Face]:
    """精确收集由剖切工具表面生成的真实实体断面（排除零件原本就暴露在空气中的外表面）。"""
    # 先收集由 cut_tool 在剖切平面上的面经布尔运算保留/分割而来的面
    candidate_from_tool: List[TopoDS_Face] = []
    for tf in iter_subshapes(cut_tool, TopAbs_FACE):
        s = BRepAdaptor_Surface(tf)
        if s.GetType() != GeomAbs_Plane:
            continue
        pl = s.Plane()
        dn = (pl.Axis().Direction().X(), pl.Axis().Direction().Y(), pl.Axis().Direction().Z())
        loc = (pl.Location().X(), pl.Location().Y(), pl.Location().Z())
        on_cut_plane = any(
            abs(abs(m3.dot(dn, n)) - 1.0) < 1e-5 and abs(m3.dot(m3.sub(loc, o), n)) < tol
            for o, n in plane_origins_normals
        )
        if not on_cut_plane:
            continue
        modified = op.Modified(tf)
        it_fn = getattr(modified, "__iter__", None)
        if it_fn is not None:
            for mf in modified:
                candidate_from_tool.append(_to_face(mf))
        else:
            # 兼容无 __iter__ 的列表包装
            while not modified.IsEmpty():
                candidate_from_tool.append(_to_face(modified.First()))
                modified.RemoveFirst()
        # 若整张工具面未被分割而直接成为结果面（罕见但可能）
        for rf in iter_subshapes(res_shape, TopAbs_FACE):
            if rf.IsSame(tf):
                candidate_from_tool.append(rf)

    if candidate_from_tool:
        # 去重
        uniq: List[TopoDS_Face] = []
        for f in candidate_from_tool:
            if not any(f.IsSame(u) for u in uniq):
                uniq.append(f)
        return uniq

    # 几何兜底：查找结果实体上位于剖切平面内的全部平面面片
    fallback: List[TopoDS_Face] = []
    for rf in iter_subshapes(res_shape, TopAbs_FACE):
        s = BRepAdaptor_Surface(rf)
        if s.GetType() != GeomAbs_Plane:
            continue
        pl = s.Plane()
        dn = (pl.Axis().Direction().X(), pl.Axis().Direction().Y(), pl.Axis().Direction().Z())
        loc = (pl.Location().X(), pl.Location().Y(), pl.Location().Z())
        if any(
            abs(abs(m3.dot(dn, n)) - 1.0) < 1e-5 and abs(m3.dot(m3.sub(loc, o), n)) < tol
            for o, n in plane_origins_normals
        ):
            fallback.append(rf)
    return fallback


def _suppress_split_line_artifacts(
    prims: List[Tuple[str, Prim2D]],
    uncut_vis_prims: List[Tuple[str, Prim2D]],
    axis_is_vertical: bool,
    split_coord: float,
    tol: float = 1e-2,
) -> List[Tuple[str, Prim2D]]:
    """按 GB/T 4458.1 清除半剖视图或阶梯剖视图在对称面/转折面处因布尔切除产生的伪分界实线：
    - 半剖视图：视图与剖视图应以细点画线为界，不得画粗实线；
    - 阶梯剖视图：剖切平面转折处在剖视图中不应画投影实线。
    但若零件原本外形在该位置本来就有真实可见轮廓线（例如贯穿顶面的水平边交点除外，共线长边保留），则保留原边。
    """
    # 收集未剖切外形在同一条分界线上的可见线段区间
    uncut_intervals: List[Tuple[float, float]] = []
    for layer, p in uncut_vis_prims:
        if layer != LAYER_VISIBLE or not isinstance(p, Line2D):
            continue
        if axis_is_vertical:
            if abs(p.x1 - split_coord) < tol and abs(p.x2 - split_coord) < tol:
                uncut_intervals.append((min(p.y1, p.y2), max(p.y1, p.y2)))
        else:
            if abs(p.y1 - split_coord) < tol and abs(p.y2 - split_coord) < tol:
                uncut_intervals.append((min(p.x1, p.x2), max(p.x1, p.x2)))

    filtered: List[Tuple[str, Prim2D]] = []
    for layer, p in prims:
        if isinstance(p, Line2D):
            if axis_is_vertical and abs(p.x1 - split_coord) < tol and abs(p.x2 - split_coord) < tol:
                a, b = min(p.y1, p.y2), max(p.y1, p.y2)
                # 仅当未剖切外形也在该区间存在可见轮廓线时才保留
                if not any(ua <= a + tol and ub >= b - tol for ua, ub in uncut_intervals):
                    continue
            elif (not axis_is_vertical) and abs(p.y1 - split_coord) < tol and abs(p.y2 - split_coord) < tol:
                a, b = min(p.x1, p.x2), max(p.x1, p.x2)
                if not any(ua <= a + tol and ub >= b - tol for ua, ub in uncut_intervals):
                    continue
        filtered.append((layer, p))
    return filtered


def _filter_half_external_hidden(
    prims: List[Tuple[str, Prim2D]],
    half_side: str,
    split_coord: float,
    tol: float = 1e-2,
) -> List[Tuple[str, Prim2D]]:
    """半剖视图中，未剖切外形一侧默认省略内部虚线（GB/T 4458.1）。"""
    out: List[Tuple[str, Prim2D]] = []
    for layer, p in prims:
        if layer in (LAYER_HIDDEN, LAYER_TANGENT_HID):
            bmin_x, bmin_y, bmax_x, bmax_y = p.bounds()
            cx = 0.5 * (bmin_x + bmax_x)
            cy = 0.5 * (bmin_y + bmax_y)
            if half_side == "right" and cx < split_coord - tol:
                continue
            if half_side == "left" and cx > split_coord + tol:
                continue
            if half_side == "top" and cy < split_coord - tol:
                continue
            if half_side == "bottom" and cy > split_coord + tol:
                continue
        out.append((layer, p))
    return out


def build_section_view(
    shape: TopoDS_Shape,
    key: str,
    title: str,
    origin: Vec3,
    normal: Vec3,
    right: Vec3,
    up: Vec3,
    *,
    mode: str = "full",
    half_side: str = "right",
    step_offset2: Optional[float] = None,
    step_split_u: float = 0.0,
    include_hidden: bool = False,
    omit_half_external_hidden: bool = True,
    include_tangent: bool = False,
    include_centerlines: bool = True,
    hlr_mode: str = "exact",
    deflection: float = 0.05,
    is_orthographic_aligned: bool = False,
) -> ProjectedView:
    """构建剖视图：
    - mode="full"     : 全剖视图（任意平面法向，支持正交全剖与斜剖）
    - mode="half"     : 半剖视图（half_side 取 right/left/top/bottom，分界线按国标转为细点画线）
    - mode="stepped"  : 阶梯剖视图（在 u <= step_split_u 处按 origin 剖切，在 u >= step_split_u 处按 offset2 偏移平面剖切）
    """
    n = m3.norm(normal)
    r = m3.norm(right)
    u = m3.norm(up)
    bmin, bmax = get_bounding_box(shape)
    ctr = m3.scale(m3.add(bmin, bmax), 0.5)
    diag = m3.length(m3.sub(bmax, bmin))
    L = 2.5 * diag + 2.0 * m3.length(m3.sub(origin, ctr)) + 50.0

    # 注意：(r, u, -n) 为右手系，而 MakeBox(Ax2(P, N_dir=n, X_dir=r)) 的 Y_dir = n × r = u！
    # 因此局部 u_axis = r, v_axis = u 时，n × r = +u 恰好完全一致！
    plane_list: List[Tuple[Vec3, Vec3]] = [(origin, n)]

    if mode == "half":
        # 对称分界基准取 origin 在视图平面的投影坐标
        u_sym = m3.dot(origin, r)
        v_sym = m3.dot(origin, u)
        # 局部坐标相对 origin 的偏移范围
        if half_side == "right":
            u_rng, v_rng = (0.0, L), (-L, L)
            axis_vert, split_val = True, u_sym
        elif half_side == "left":
            u_rng, v_rng = (-L, 0.0), (-L, L)
            axis_vert, split_val = True, u_sym
        elif half_side == "top":
            u_rng, v_rng = (-L, L), (0.0, L)
            axis_vert, split_val = False, v_sym
        elif half_side == "bottom":
            u_rng, v_rng = (-L, L), (-L, 0.0)
            axis_vert, split_val = False, v_sym
        else:
            raise ValueError(f"未知半剖方位: {half_side!r}（可选 right/left/top/bottom）")
        cut_tool = _make_cutting_box(origin, n, r, u, u_rng, v_rng, L)

    elif mode == "stepped":
        # 第一阶平面过 origin，第二阶平面沿 normal 相对 origin 偏移 delta = step_offset2
        delta = float(step_offset2 if step_offset2 is not None else 0.0)
        origin2 = m3.add(origin, m3.scale(n, delta))
        # step_split_u 为图纸 u 坐标（相对于世界原点投影），换算为相对 origin 的局部偏移 du
        du = step_split_u - m3.dot(origin, r)
        box1 = _make_cutting_box(origin, n, r, u, (-L, du), (-L, L), L)
        box2 = _make_cutting_box(origin2, n, r, u, (du, L), (-L, L), L + abs(delta) + 10.0)
        fuse = BRepAlgoAPI_Fuse(box1, box2)
        if hasattr(fuse, "Build"):
            fuse.Build()
        cut_tool = fuse.Shape()
        plane_list = [(origin, n), (origin2, n)]
        axis_vert, split_val = True, step_split_u

    else:
        # 全剖或斜剖
        cut_tool = _make_cutting_box(origin, n, r, u, (-L, L), (-L, L), L)
        axis_vert, split_val = True, 0.0

    op = BRepAlgoAPI_Cut(shape, cut_tool)
    if hasattr(op, "Build"):
        op.Build()
    if not op.IsDone():
        raise RuntimeError(f"剖视图 {title!r} 布尔剖切运算失败")
    cut_res_raw = op.Shape()

    tol = 1e-4 * max(1.0, diag)
    cut_faces = _collect_cut_faces_from_op(op, cut_tool, cut_res_raw, plane_list, tol)

    # 提取带内孔孤岛的剖面填充域
    hatch_regions: List[HatchRegion2D] = []
    for cf in cut_faces:
        hr = _face_to_hatch_region(cf, r, u, deflection)
        if hr is not None:
            hatch_regions.append(hr)

    # 对剩余实体合并同域面以消除多余拼缝线后执行 HLR 投影
    cut_res = unify_same_domain(cut_res_raw)
    need_hlr_hidden = include_hidden
    raw_prims = project_shape_hlr(
        cut_res,
        r,
        u,
        n,
        include_hidden=need_hlr_hidden,
        include_tangent=include_tangent,
        hlr_mode=hlr_mode,
        deflection=deflection,
    )
    cleaned = clean_primitives(raw_prims)

    # 半剖 / 阶梯剖国标分界线处理
    if mode in ("half", "stepped"):
        uncut_vis = project_shape_hlr(
            shape, r, u, n, include_hidden=False, include_tangent=False, hlr_mode=hlr_mode, deflection=deflection
        )
        cleaned = _suppress_split_line_artifacts(cleaned, clean_primitives(uncut_vis), axis_vert, split_val)

    if mode == "half" and (not include_hidden or omit_half_external_hidden):
        cleaned = _filter_half_external_hidden(cleaned, half_side, split_val)

    marks, axes = ([], [])
    if include_centerlines:
        marks, axes = extract_center_features(cut_res, r, u, n)

    v = ProjectedView(
        key=key,
        title=title,
        right_3d=r,
        up_3d=u,
        sight_3d=n,
        primitives=cleaned,
        hatch_regions=hatch_regions,
        center_marks=marks,
        axis_lines=axes,
        show_title=True,
        is_section=True,
        is_orthographic_aligned=is_orthographic_aligned,
    )

    # 半剖视图确保在对称分界处生成贯穿细点画线
    if mode == "half":
        umin, vmin, umax, vmax = v.geometry_bounds()
        if axis_vert:
            v.axis_lines = dedupe_axis_lines(list(v.axis_lines) + [AxisLine2D(split_val, vmin, split_val, vmax)])
        else:
            v.axis_lines = dedupe_axis_lines(list(v.axis_lines) + [AxisLine2D(umin, split_val, umax, split_val)])

    return v
