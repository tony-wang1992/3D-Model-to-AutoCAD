"""2D 投影图元、剖面填充区域（含内孔孤岛）、中心线与剖切标注数据结构及几何清理。"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .math3d import Vec2, Vec3

# 图层语义角色（按 GB/T 4458.1 图线重合优先级：VISIBLE > HIDDEN > CENTER）
LAYER_VISIBLE = "VISIBLE"          # 粗实线：可见轮廓线
LAYER_HIDDEN = "HIDDEN"            # 细虚线：不可见内部轮廓线
LAYER_TANGENT_VIS = "TANGENT_VIS"  # 细实线：可见光滑过渡线
LAYER_TANGENT_HID = "TANGENT_HID"  # 细虚线：不可见光滑过渡线


@dataclass
class Line2D:
    x1: float
    y1: float
    x2: float
    y2: float

    def length(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)

    def bounds(self) -> Tuple[float, float, float, float]:
        return (min(self.x1, self.x2), min(self.y1, self.y2),
                max(self.x1, self.x2), max(self.y1, self.y2))

    def transformed(self, sx: float, ox: float, oy: float) -> "Line2D":
        return Line2D(self.x1 * sx + ox, self.y1 * sx + oy,
                      self.x2 * sx + ox, self.y2 * sx + oy)


@dataclass
class Circle2D:
    cx: float
    cy: float
    r: float

    def bounds(self) -> Tuple[float, float, float, float]:
        return (self.cx - self.r, self.cy - self.r, self.cx + self.r, self.cy + self.r)

    def transformed(self, sx: float, ox: float, oy: float) -> "Circle2D":
        return Circle2D(self.cx * sx + ox, self.cy * sx + oy, self.r * sx)


@dataclass
class Arc2D:
    """逆时针圆弧（角度单位：度，与 AutoCAD DXF ARC 一致）。"""
    cx: float
    cy: float
    r: float
    start_deg: float
    end_deg: float

    def span_deg(self) -> float:
        s = (self.end_deg - self.start_deg) % 360.0
        return 360.0 if s < 1e-6 else s

    def sample_points(self, n: int = 32) -> List[Vec2]:
        span = self.span_deg()
        pts = []
        for i in range(n + 1):
            ang = math.radians(self.start_deg + span * i / n)
            pts.append((self.cx + self.r * math.cos(ang), self.cy + self.r * math.sin(ang)))
        return pts

    def bounds(self) -> Tuple[float, float, float, float]:
        pts = self.sample_points(24)
        for cardinal in (0.0, 90.0, 180.0, 270.0):
            rel = (cardinal - self.start_deg) % 360.0
            if rel <= self.span_deg() + 1e-6:
                ang = math.radians(cardinal)
                pts.append((self.cx + self.r * math.cos(ang), self.cy + self.r * math.sin(ang)))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def transformed(self, sx: float, ox: float, oy: float) -> "Arc2D":
        return Arc2D(self.cx * sx + ox, self.cy * sx + oy, self.r * sx, self.start_deg, self.end_deg)


@dataclass
class Ellipse2D:
    """椭圆或椭圆弧（与 AutoCAD DXF ELLIPSE 定义一致，法向 +Z）。"""
    cx: float
    cy: float
    major_x: float
    major_y: float
    ratio: float
    start_param: float = 0.0
    end_param: float = 2.0 * math.pi

    def is_full(self) -> bool:
        return abs((self.end_param - self.start_param) - 2.0 * math.pi) < 1e-4

    def sample_points(self, n: int = 48) -> List[Vec2]:
        ux, uy = self.major_x, self.major_y
        vx, vy = -uy * self.ratio, ux * self.ratio
        span = self.end_param - self.start_param
        if span <= 1e-7:
            span += 2.0 * math.pi
        pts = []
        for i in range(n + 1):
            t = self.start_param + span * i / n
            ct, st = math.cos(t), math.sin(t)
            pts.append((self.cx + ux * ct + vx * st, self.cy + uy * ct + vy * st))
        return pts

    def bounds(self) -> Tuple[float, float, float, float]:
        pts = self.sample_points(48)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def transformed(self, sx: float, ox: float, oy: float) -> "Ellipse2D":
        return Ellipse2D(
            self.cx * sx + ox,
            self.cy * sx + oy,
            self.major_x * sx,
            self.major_y * sx,
            self.ratio,
            self.start_param,
            self.end_param,
        )


@dataclass
class Polyline2D:
    points: List[Vec2]
    closed: bool = False

    def length(self) -> float:
        L = 0.0
        for i in range(len(self.points) - 1):
            L += math.hypot(
                self.points[i + 1][0] - self.points[i][0],
                self.points[i + 1][1] - self.points[i][1],
            )
        if self.closed and len(self.points) >= 2:
            L += math.hypot(
                self.points[0][0] - self.points[-1][0],
                self.points[0][1] - self.points[-1][1],
            )
        return L

    def bounds(self) -> Tuple[float, float, float, float]:
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return (min(xs), min(ys), max(xs), max(ys))

    def transformed(self, sx: float, ox: float, oy: float) -> "Polyline2D":
        return Polyline2D([(x * sx + ox, y * sx + oy) for x, y in self.points], self.closed)


Prim2D = Line2D | Circle2D | Arc2D | Ellipse2D | Polyline2D


@dataclass
class HatchRegion2D:
    """单个剖面连通域：1 个外轮廓 + 0..N 个内孔边界（保证孔内绝不画剖面线）。"""
    outer: List[Vec2]
    holes: List[List[Vec2]] = field(default_factory=list)

    def transformed(self, sx: float, ox: float, oy: float) -> "HatchRegion2D":
        tr = lambda loop: [(x * sx + ox, y * sx + oy) for x, y in loop]
        return HatchRegion2D(outer=tr(self.outer), holes=[tr(h) for h in self.holes])


@dataclass
class CenterMark2D:
    cx: float
    cy: float
    r: float


@dataclass
class AxisLine2D:
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass
class SectionCallout2D:
    """绘制在参考视图上的剖切符号（GB/T 4458.1 粗短画剖切位置线 + 投射方向箭头 + 字母）。
    polyline_pts: 剖切迹线折点序列（全剖/斜剖为2点，阶梯剖为4点等）
    arrow_dir: 2D 单位向量，表示投射视线方向（箭头指向方向）
    """
    label: str
    polyline_pts: List[Vec2]
    arrow_dir: Vec2


@dataclass
class DirectionArrow2D:
    """向视图投射方向箭头标注（如 'B' 向）。"""
    label: str
    tip: Vec2
    direction: Vec2


@dataclass
class ProjectedView:
    key: str
    title: str
    right_3d: Vec3
    up_3d: Vec3
    sight_3d: Vec3
    primitives: List[Tuple[str, Prim2D]] = field(default_factory=list)
    hatch_regions: List[HatchRegion2D] = field(default_factory=list)
    center_marks: List[CenterMark2D] = field(default_factory=list)
    axis_lines: List[AxisLine2D] = field(default_factory=list)
    callouts: List[SectionCallout2D] = field(default_factory=list)
    view_arrows: List[DirectionArrow2D] = field(default_factory=list)
    show_title: bool = False
    is_section: bool = False
    is_orthographic_aligned: bool = False

    def geometry_bounds(self) -> Tuple[float, float, float, float]:
        """返回视图本身几何元素在投影平面 (u, v) 下的包围盒 (umin, vmin, umax, vmax)。"""
        umin, vmin = float("inf"), float("inf")
        umax, vmax = float("-inf"), float("-inf")
        for _, p in self.primitives:
            b0, b1, b2, b3 = p.bounds()
            umin, vmin = min(umin, b0), min(vmin, b1)
            umax, vmax = max(umax, b2), max(vmax, b3)
        for h in self.hatch_regions:
            for x, y in h.outer:
                umin, vmin = min(umin, x), min(vmin, y)
                umax, vmax = max(umax, x), max(vmax, y)
        if umin == float("inf"):
            return (-10.0, -10.0, 10.0, 10.0)
        return (umin, vmin, umax, vmax)


# ----------------------------------------------------------------------
# 多边形面积与环方向规范化（外环逆时针 CCW，内孔顺时针 CW）
# ----------------------------------------------------------------------
def polygon_signed_area(pts: Sequence[Vec2]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def ensure_orientation(pts: List[Vec2], ccw: bool = True) -> List[Vec2]:
    area = polygon_signed_area(pts)
    if (ccw and area < 0) or ((not ccw) and area > 0):
        return list(reversed(pts))
    return list(pts)


# ----------------------------------------------------------------------
# 图线清理、去重与“粗实线遮挡细虚线”裁剪（GB/T 4458.1 图线重合优先级）
# ----------------------------------------------------------------------
def _line_canonical(ln: Line2D) -> Tuple[float, float, float, float, float, float]:
    """将直线段表示为单位方向 (dx, dy) (dx>0 或 dx==0,dy>0)、法向截距 c、参数区间 [t0, t1]。"""
    dx = ln.x2 - ln.x1
    dy = ln.y2 - ln.y1
    L = math.hypot(dx, dy)
    ux, uy = dx / L, dy / L
    if ux < -1e-9 or (abs(ux) <= 1e-9 and uy < 0):
        ux, uy = -ux, -uy
    # 法向截距 c = -uy * x + ux * y
    c = -uy * ln.x1 + ux * ln.y1
    t1 = ux * ln.x1 + uy * ln.y1
    t2 = ux * ln.x2 + uy * ln.y2
    t0, t_end = (t1, t2) if t1 <= t2 else (t2, t1)
    return ux, uy, c, t0, t_end, L


def _merge_intervals(intervals: List[Tuple[float, float]], tol: float = 1e-4) -> List[Tuple[float, float]]:
    if not intervals:
        return []
    s = sorted(intervals, key=lambda x: x[0])
    merged = [s[0]]
    for a, b in s[1:]:
        pa, pb = merged[-1]
        if a <= pb + tol:
            merged[-1] = (pa, max(pb, b))
        else:
            merged.append((a, b))
    return merged


def _subtract_intervals(
    base: Tuple[float, float], masks: List[Tuple[float, float]], min_len: float = 1e-3
) -> List[Tuple[float, float]]:
    rem = [base]
    for ma, mb in masks:
        nxt = []
        for a, b in rem:
            if mb <= a + 1e-5 or ma >= b - 1e-5:
                nxt.append((a, b))
            else:
                if ma - a > min_len:
                    nxt.append((a, ma))
                if b - mb > min_len:
                    nxt.append((mb, b))
        rem = nxt
        if not rem:
            break
    return [iv for iv in rem if iv[1] - iv[0] > min_len]


def clean_primitives(prims: Sequence[Tuple[str, Prim2D]], tol: float = 1e-3) -> List[Tuple[str, Prim2D]]:
    """清理退化短边、合并共线重叠线段，并按 GB 优先级裁除与粗实线重合的细虚线段。"""
    vis_lines: List[Line2D] = []
    hid_lines: List[Tuple[str, Line2D]] = []
    vis_circles: List[Circle2D] = []
    other_vis: List[Tuple[str, Prim2D]] = []
    other_hid: List[Tuple[str, Prim2D]] = []

    for layer, p in prims:
        is_vis = layer in (LAYER_VISIBLE, LAYER_TANGENT_VIS)
        if isinstance(p, Line2D):
            if p.length() < tol:
                continue
            if layer == LAYER_VISIBLE:
                vis_lines.append(p)
            elif is_vis:
                other_vis.append((layer, p))
            else:
                hid_lines.append((layer, p))
        elif isinstance(p, Circle2D):
            if p.r < tol:
                continue
            if is_vis:
                if not any(
                    math.hypot(p.cx - c.cx, p.cy - c.cy) < tol and abs(p.r - c.r) < tol
                    for c in vis_circles
                ):
                    vis_circles.append(p)
                    other_vis.append((layer, p))
            else:
                other_hid.append((layer, p))
        elif isinstance(p, Arc2D):
            if p.r < tol or p.r * math.radians(p.span_deg()) < tol:
                continue
            (other_vis if is_vis else other_hid).append((layer, p))
        elif isinstance(p, Ellipse2D):
            if math.hypot(p.major_x, p.major_y) < tol:
                continue
            (other_vis if is_vis else other_hid).append((layer, p))
        elif isinstance(p, Polyline2D):
            if len(p.points) < 2 or p.length() < tol:
                continue
            (other_vis if is_vis else other_hid).append((layer, p))

    # 1. 按共线桶归并可见粗实线
    def bucket_key(ux: float, uy: float, c: float) -> Tuple[int, int, int]:
        return (round(ux * 2000), round(uy * 2000), round(c / max(tol, 1e-3)))

    vis_buckets: dict[Tuple[int, int, int], Tuple[float, float, float, List[Tuple[float, float]]]] = {}
    for ln in vis_lines:
        ux, uy, c, t0, t1, _ = _line_canonical(ln)
        bk = bucket_key(ux, uy, c)
        if bk not in vis_buckets:
            vis_buckets[bk] = (ux, uy, c, [(t0, t1)])
        else:
            vis_buckets[bk][3].append((t0, t1))

    result: List[Tuple[str, Prim2D]] = []
    merged_vis_map: dict[Tuple[int, int, int], List[Tuple[float, float]]] = {}
    for bk, (ux, uy, c, ivs) in vis_buckets.items():
        m_ivs = _merge_intervals(ivs, tol=tol)
        merged_vis_map[bk] = m_ivs
        ox, oy = -uy * c, ux * c
        for a, b in m_ivs:
            if b - a >= tol:
                result.append((LAYER_VISIBLE, Line2D(ox + ux * a, oy + uy * a, ox + ux * b, oy + uy * b)))

    result.extend(other_vis)

    # 2. 对虚线共线归并，并减去同桶可见实线覆盖区间
    hid_buckets: dict[Tuple[str, Tuple[int, int, int]], Tuple[float, float, float, List[Tuple[float, float]]]] = {}
    for layer, ln in hid_lines:
        ux, uy, c, t0, t1, _ = _line_canonical(ln)
        bk = bucket_key(ux, uy, c)
        key = (layer, bk)
        if key not in hid_buckets:
            hid_buckets[key] = (ux, uy, c, [(t0, t1)])
        else:
            hid_buckets[key][3].append((t0, t1))

    for (layer, bk), (ux, uy, c, ivs) in hid_buckets.items():
        m_ivs = _merge_intervals(ivs, tol=tol)
        # 查找邻近桶中的可见遮挡线
        masks: List[Tuple[float, float]] = []
        for dc in (-1, 0, 1):
            nbk = (bk[0], bk[1], bk[2] + dc)
            if nbk in merged_vis_map:
                v_ux, v_uy, v_c, _ = vis_buckets[nbk]
                if abs(ux * v_ux + uy * v_uy) > 0.9999 and abs(c - v_c) < 2.0 * tol:
                    masks.extend(merged_vis_map[nbk])
        ox, oy = -uy * c, ux * c
        for base_iv in m_ivs:
            for a, b in _subtract_intervals(base_iv, masks, min_len=tol):
                result.append((layer, Line2D(ox + ux * a, oy + uy * a, ox + ux * b, oy + uy * b)))

    # 3. 过滤与可见圆完全重合的虚线圆及重复圆弧
    seen_hid_circles: List[Circle2D] = []
    for layer, p in other_hid:
        if isinstance(p, Circle2D):
            if any(math.hypot(p.cx - c.cx, p.cy - c.cy) < 2 * tol and abs(p.r - c.r) < 2 * tol for c in vis_circles):
                continue
            if any(math.hypot(p.cx - c.cx, p.cy - c.cy) < 2 * tol and abs(p.r - c.r) < 2 * tol for c in seen_hid_circles):
                continue
            seen_hid_circles.append(p)
        result.append((layer, p))

    return result


def dedupe_center_marks(marks: Sequence[CenterMark2D], tol: float = 0.05) -> List[CenterMark2D]:
    """同心圆合并圆心十字，保留最大半径以绘制贯通同心圆的中心十字线。"""
    out: List[CenterMark2D] = []
    for m in marks:
        merged = False
        for i, ex in enumerate(out):
            if math.hypot(m.cx - ex.cx, m.cy - ex.cy) < tol:
                if m.r > ex.r:
                    out[i] = CenterMark2D(ex.cx, ex.cy, m.r)
                merged = True
                break
        if not merged:
            out.append(m)
    return out


def dedupe_axis_lines(axes: Sequence[AxisLine2D], tol: float = 0.05) -> List[AxisLine2D]:
    """共线回转轴线合并为单条贯通细点画线。"""
    buckets: dict[Tuple[int, int, int], Tuple[float, float, float, List[Tuple[float, float]]]] = {}
    for ax in axes:
        ln = Line2D(ax.x1, ax.y1, ax.x2, ax.y2)
        if ln.length() < 0.5:
            continue
        ux, uy, c, t0, t1, _ = _line_canonical(ln)
        bk = (round(ux * 1000), round(uy * 1000), round(c / tol))
        if bk not in buckets:
            buckets[bk] = (ux, uy, c, [(t0, t1)])
        else:
            buckets[bk][3].append((t0, t1))
    out: List[AxisLine2D] = []
    for ux, uy, c, ivs in buckets.values():
        ox, oy = -uy * c, ux * c
        for a, b in _merge_intervals(ivs, tol=2.0):
            out.append(AxisLine2D(ox + ux * a, oy + uy * a, ox + ux * b, oy + uy * b))
    return out
