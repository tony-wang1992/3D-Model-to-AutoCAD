"""机械制图多视图构建与严格三维坐标对齐排版引擎：
- 支持第一角投影法（GB/T 国标默认）与第三角投影法（ISO/ASME）
- 严格保证主/俯/仰“长对正”、主/左/右/后“高平齐”、俯/左/右“宽相等”的三维坐标锚点对齐
- 支持基本六视图、任意方向自定义视图（向量/球面角/轴测预设）、全剖/半剖/阶梯剖/斜剖视图
- 支持全局与单视图/单剖视图独立的细虚线（内部不可见轮廓）开关
- 自动匹配 GB/T 14690 标准比例与 GB/T 14689 A0~A4 图幅
"""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import math3d as m3
from .entities import (
    DirectionArrow2D,
    ProjectedView,
    SectionCallout2D,
)
from .math3d import PRESET_CUSTOM_SPECS, STANDARD_VIEW_SPECS, ModelFrame, Vec2, Vec3
from .occ_engine import (
    build_section_view,
    build_standard_or_custom_view,
    get_bounding_box,
    load_3d_model,
)

# GB/T 14689 横装/竖装标准图幅尺寸 (宽 W × 高 H, mm) 与留边 (左装订边 a=25, 其余边 c=10/5)
PAPER_SIZES_MM: Dict[str, Tuple[float, float, float, float]] = {
    "A4": (297.0, 210.0, 25.0, 5.0),
    "A3": (420.0, 297.0, 25.0, 10.0),
    "A2": (594.0, 420.0, 25.0, 10.0),
    "A1": (841.0, 594.0, 25.0, 10.0),
    "A0": (1189.0, 841.0, 25.0, 10.0),
}

# GB/T 14690 优先与允许绘图比例（从常用 1:1 向两端搜索最合适比例）
GB_STANDARD_SCALES: List[float] = [
    10.0, 5.0, 4.0, 2.5, 2.0, 1.0,
    0.5, 0.4, 0.25, 0.2, 0.1, 0.05, 0.02, 0.01,
]

DEFAULT_CONFIG: Dict[str, Any] = {
    "input": "",
    "output": "",
    "projection": "first",              # "first" = 第一角画法(GB默认), "third" = 第三角画法
    "views": ["front", "top", "left"],  # 可选: front, top, left, right, bottom, rear
    "include_isometric": True,          # 默认自动输出立体视图（正等轴测图）
    "iso_dir": "iso",                   # 默认立体图视角: iso / iso_fl / iso_br / iso_bl / dimetric
    "iso_hidden": False,                # 立体视图是否显示内部细虚线（默认关闭，可独立开启）
    "front_sight": [0.0, 1.0, 0.0],     # 主视图视线方向 (由前向后)
    "up_dir": [0.0, 0.0, 1.0],          # 主视图上方方向
    "hidden_lines": True,               # 全局默认：是否用细虚线表示内部不可见构造
    "hidden_per_view": {},              # 单视图独立覆盖: {"front": True, "right": False, "iso": True, ...}
    "tangent_edges": False,             # 是否输出光滑过渡线/相贯切线
    "center_lines": True,               # 自动提取孔十字中心线与回转体轴线
    "hlr_mode": "exact",                # "exact" (精确解析B-Rep消隐) 或 "poly" (快速三角网格消隐)
    "deflection": 0.05,                 # 曲线离散弦高公差 (mm)
    "custom_views": [],                 # 自定义视图列表
    "sections": [],                     # 自定义剖视图列表
    "view_offsets": {},                 # 用户手动拖曳微调的单视图图纸偏移 {"key": [dx_mm, dy_mm]}
    "paper": "auto",                    # "auto" | "A4" | "A3" | "A2" | "A1" | "A0" | "none"
    "scale": "auto",                    # "auto" 或浮点数 (如 1.0, 0.5, 2.0)
    "label_standard_views": False,      # 基本对齐视图默认不标名称(符合国标)，设为 True 则全部标注
    "overall_dimensions": False,        # 是否在主/俯/左视图自动附加外廓总尺寸标注
    "title_block": {
        "part_name": "机械零件工程图",
        "drawing_no": "CAD-2D-001",
        "material": "45钢",
        "company": "机械制图自动转换系统",
        "designer": "AutoCAD-Gen",
    },
}


def merge_config(user_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not user_cfg:
        return cfg
    for k, v in user_cfg.items():
        if k == "title_block" and isinstance(v, dict):
            cfg["title_block"].update(v)
        elif k == "hidden_per_view" and isinstance(v, dict):
            cfg["hidden_per_view"].update(v)
        else:
            cfg[k] = copy.deepcopy(v)
    return cfg


def load_config_file(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return merge_config(data)


def format_scale_ratio(scale: float) -> str:
    """将浮点比例格式化为标准机械制图比例字符串，如 '1:1', '1:2', '2:1', '1:2.5'。"""
    if abs(scale - 1.0) < 1e-6:
        return "1:1"
    if scale > 1.0:
        v = round(scale, 3)
        return f"{int(v) if abs(v - round(v)) < 1e-5 else v}:1"
    inv = round(1.0 / scale, 3)
    return f"1:{int(inv) if abs(inv - round(inv)) < 1e-5 else inv}"


@dataclass
class PlacedView:
    """已完成比例缩放与图纸定位的视图：
    图纸坐标转换关系：X_sheet = u * scale + ox,  Y_sheet = v * scale + oy
    """
    view: ProjectedView
    scale: float
    ox: float
    oy: float

    def sheet_bounds(self) -> Tuple[float, float, float, float]:
        u0, v0, u1, v1 = self.view.geometry_bounds()
        return (
            u0 * self.scale + self.ox,
            v0 * self.scale + self.oy,
            u1 * self.scale + self.ox,
            v1 * self.scale + self.oy,
        )


@dataclass
class SheetLayout:
    paper_name: str               # "A4".."A0" 或 "NONE"
    width: float                  # 图幅宽 (mm)
    height: float                 # 图幅高 (mm)
    margin_left: float
    margin_other: float
    scale: float                  # 全局主比例
    projection: str               # "first" | "third"
    placed_views: List[PlacedView] = field(default_factory=list)
    title_block: Dict[str, str] = field(default_factory=dict)
    overall_dimensions: bool = False
    model_bbox: Tuple[Vec3, Vec3] = ((0, 0, 0), (0, 0, 0))


# ----------------------------------------------------------------------
# 剖切符号自动投射到参考视图
# ----------------------------------------------------------------------
def _attach_section_callout(
    sec_name: str,
    origin: Vec3,
    normal: Vec3,
    mode: str,
    step_offset2: Optional[float],
    step_split_u: float,
    sec_right: Vec3,
    mark_on: Optional[str],
    ortho_views: Dict[str, ProjectedView],
) -> None:
    if mark_on and str(mark_on).lower() == "none":
        return

    n = m3.norm(normal)
    target_view: Optional[ProjectedView] = None
    if mark_on and mark_on != "auto" and mark_on in ortho_views:
        cand = ortho_views[mark_on]
        if abs(m3.dot(n, cand.sight_3d)) < 0.05:
            target_view = cand

    if target_view is None:
        # 按常用主、俯、左、右优先级，自动寻找视线与剖切平面平行的视图（即剖切面在该视图中积聚成线）
        priority = ["top", "front", "left", "right", "bottom", "rear"]
        ordered_keys = [k for k in priority if k in ortho_views] + [
            k for k in ortho_views if k not in priority
        ]
        for k in ordered_keys:
            cand = ortho_views[k]
            if abs(m3.dot(n, cand.sight_3d)) < 1e-3:
                target_view = cand
                break

    if target_view is None:
        return

    rv, uv = target_view.right_3d, target_view.up_3d
    nx, ny = m3.dot(n, rv), m3.dot(n, uv)
    nlen = math.hypot(nx, ny)
    if nlen < 1e-6:
        return
    # 投射视线方向单位向量（箭头指向方向）
    an: Vec2 = (nx / nlen, ny / nlen)
    # 剖切迹线切向单位向量
    at: Vec2 = (-an[1], an[0])

    # 计算视图包围盒在切向 at 上的投影跨度；同一视图存在多组剖切符号时自动向外阶梯错开避免重叠
    u0, v0, u1, v1 = target_view.geometry_bounds()
    corners = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    ts = [c[0] * at[0] + c[1] * at[1] for c in corners]
    tmin, tmax = min(ts), max(ts)
    stagger = len(target_view.callouts) * 11.0
    ext = max(5.5, 0.12 * (tmax - tmin)) + stagger
    ta, tb = tmin - ext, tmax + ext

    # 剖切平面在 (rv, uv) 上的法向截距 c1 = (origin · rv)*an_x + (origin · uv)*an_y
    o2x, o2y = m3.dot(origin, rv), m3.dot(origin, uv)
    c1 = o2x * an[0] + o2y * an[1]
    mk_pt = lambda c_val, t_val: (an[0] * c_val + at[0] * t_val, an[1] * c_val + at[1] * t_val)

    if mode == "stepped" and step_offset2 is not None and abs(step_offset2) > 1e-6:
        # 阶梯剖转折点：在剖视图中横坐标 u_sec = step_split_u，对应 3D 点 origin + (step_split_u - origin·sec_right)*sec_right
        du = step_split_u - m3.dot(origin, sec_right)
        p_turn_3d = m3.add(origin, m3.scale(sec_right, du))
        t_split = m3.dot(p_turn_3d, rv) * at[0] + m3.dot(p_turn_3d, uv) * at[1]
        c2 = c1 + float(step_offset2) * nlen
        # 判断 sec_right 与 at 同向还是反向，以确保第一阶与第二阶左右侧严格对应
        align_sign = m3.dot(sec_right, rv) * at[0] + m3.dot(sec_right, uv) * at[1]
        if align_sign >= 0:
            pts = [mk_pt(c1, ta), mk_pt(c1, t_split), mk_pt(c2, t_split), mk_pt(c2, tb)]
        else:
            pts = [mk_pt(c2, ta), mk_pt(c2, t_split), mk_pt(c1, t_split), mk_pt(c1, tb)]
    else:
        pts = [mk_pt(c1, ta), mk_pt(c1, tb)]

    target_view.callouts.append(SectionCallout2D(label=sec_name, polyline_pts=pts, arrow_dir=an))


def _attach_custom_view_arrow(
    label_letter: str,
    sight: Vec3,
    mark_on: Optional[str],
    ortho_views: Dict[str, ProjectedView],
) -> None:
    if not mark_on or mark_on not in ortho_views:
        return
    tv = ortho_views[mark_on]
    s = m3.norm(sight)
    if abs(m3.dot(s, tv.sight_3d)) > 0.85:
        return
    dx, dy = m3.dot(s, tv.right_3d), m3.dot(s, tv.up_3d)
    L = math.hypot(dx, dy)
    if L < 1e-6:
        return
    d2 = (dx / L, dy / L)
    u0, v0, u1, v1 = tv.geometry_bounds()
    cx, cy = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
    # 箭头置于迎着视线一侧 (-d2 侧) 外围
    rx, ry = 0.5 * (u1 - u0), 0.5 * (v1 - v0)
    dist = math.hypot(rx, ry) + 6.0
    tip = (cx - d2[0] * (dist * 0.72), cy - d2[1] * (dist * 0.72))
    tv.view_arrows.append(DirectionArrow2D(label=label_letter, tip=tip, direction=d2))


# ----------------------------------------------------------------------
# 构建全套投影视图并计算机械制图排版
# ----------------------------------------------------------------------
def _resolve_hidden_flag(key: str, explicit: Optional[bool], cfg: Dict[str, Any], default_override: Optional[bool] = None) -> bool:
    if explicit is not None:
        return bool(explicit)
    per_view = cfg.get("hidden_per_view") or {}
    if key in per_view and per_view[key] is not None:
        return bool(per_view[key])
    if default_override is not None:
        return default_override
    return bool(cfg.get("hidden_lines", True))


def build_all_views_and_layout(cfg_in: Dict[str, Any], preloaded_shape=None) -> SheetLayout:
    cfg = merge_config(cfg_in)
    shape = preloaded_shape if preloaded_shape is not None else load_3d_model(cfg["input"])
    bmin, bmax = get_bounding_box(shape)
    bbox_ctr = m3.scale(m3.add(bmin, bmax), 0.5)

    frame = ModelFrame(cfg.get("front_sight", (0, 1, 0)), cfg.get("up_dir", (0, 0, 1)))
    hlr_mode = cfg.get("hlr_mode", "exact")
    deflection = float(cfg.get("deflection", 0.05))
    inc_tangent = bool(cfg.get("tangent_edges", False))
    inc_center = bool(cfg.get("center_lines", True))
    label_std = bool(cfg.get("label_standard_views", False))

    requested_std = [v.strip().lower() for v in cfg.get("views", ["front", "top", "left"])]
    sections_cfg: List[Dict[str, Any]] = list(cfg.get("sections") or [])
    customs_cfg: List[Dict[str, Any]] = list(cfg.get("custom_views") or [])

    # 默认立体视图（正等轴测图）：当 include_isometric=True 且 custom_views 未手工定义同名轴测图时自动加入
    if cfg.get("include_isometric", True):
        has_explicit_iso = any(
            str(c.get("name", "")).upper() == "ISO"
            or (isinstance(c.get("dir"), str) and c.get("dir", "").strip().lower() in PRESET_CUSTOM_SPECS)
            for c in customs_cfg
        )
        if not has_explicit_iso:
            iso_preset = str(cfg.get("iso_dir") or "iso").strip().lower()
            iso_hid_override = (cfg.get("hidden_per_view") or {}).get("iso", cfg.get("iso_hidden", False))
            preset_title = PRESET_CUSTOM_SPECS.get(iso_preset, {}).get("title", "正等轴测图")
            customs_cfg.insert(
                0,
                {
                    "name": "iso",
                    "dir": iso_preset,
                    "label": f"立体图 ({preset_title})" if "立体" not in preset_title else preset_title,
                    "hidden": bool(iso_hid_override) if iso_hid_override is not None else False,
                },
            )

    # 记录哪些基本视图槽位将被原位剖视图替代
    replaced_slots: Dict[str, Dict[str, Any]] = {}
    standalone_sections: List[Dict[str, Any]] = []
    for idx, sec in enumerate(sections_cfg):
        rep = (sec.get("replace") or "").strip().lower()
        if rep in STANDARD_VIEW_SPECS:
            replaced_slots[rep] = sec
            if rep not in requested_std:
                requested_std.append(rep)
        else:
            standalone_sections.append(sec)

    # 1. 构建正交视图槽位（基本视图或原位替换剖视图）
    ortho_views: Dict[str, ProjectedView] = {}
    deferred_callouts: List[Tuple[str, Vec3, Vec3, str, Optional[float], float, Vec3, Optional[str]]] = []

    for vkey in requested_std:
        if vkey not in STANDARD_VIEW_SPECS:
            raise ValueError(f"不支持的基本视图名: {vkey!r}，可选: {', '.join(STANDARD_VIEW_SPECS)}")
        right, up, sight = frame.resolve_view_axes(vkey)
        std_title = STANDARD_VIEW_SPECS[vkey]["title"]

        if vkey in replaced_slots:
            sec = replaced_slots[vkey]
            sname = str(sec.get("name") or "A").strip()
            mode = str(sec.get("mode") or "full").strip().lower()
            slabel = sec.get("label") or (f"{sname}-{sname}" if sname else f"{std_title}(剖视)")
            # 解析剖切面法向（原位替换基本视图时，视线必须与该基本视图一致以保证投影对齐）
            normal = sight
            offset = float(sec.get("offset", 0.0))
            if sec.get("origin") is not None:
                origin = m3.add(m3.v3(sec["origin"]), m3.scale(normal, offset))
            else:
                origin = m3.add(bbox_ctr, m3.scale(normal, offset))

            # 剖视图默认不画虚线（GB原则：内部已剖开表达），但完全支持用户开启虚线
            hid_flag = _resolve_hidden_flag(
                vkey, sec.get("hidden"), cfg, default_override=False
            )
            step_split = float(sec.get("step_split_u", m3.dot(bbox_ctr, right)))
            step_off2 = float(sec["step_offset2"]) if sec.get("step_offset2") is not None else None

            pv = build_section_view(
                shape,
                key=vkey,
                title=slabel,
                origin=origin,
                normal=normal,
                right=right,
                up=up,
                mode=mode,
                half_side=str(sec.get("half_side", "right")).lower(),
                step_offset2=step_off2,
                step_split_u=step_split,
                include_hidden=hid_flag,
                omit_half_external_hidden=not hid_flag,
                include_tangent=inc_tangent,
                include_centerlines=inc_center,
                hlr_mode=hlr_mode,
                deflection=deflection,
                is_orthographic_aligned=True,
            )
            # 若全剖正交过对称面且替换主/左/俯视图，用户指定 mark_on != none 时绘制 A-A 剖切符号
            mark_target = sec.get("mark_on", "auto")
            deferred_callouts.append(
                (sname, origin, normal, mode, step_off2, step_split, right, mark_target)
            )
            ortho_views[vkey] = pv
        else:
            hid_flag = _resolve_hidden_flag(vkey, None, cfg)
            ortho_views[vkey] = build_standard_or_custom_view(
                shape,
                key=vkey,
                title=std_title,
                right=right,
                up=up,
                sight=sight,
                include_hidden=hid_flag,
                include_tangent=inc_tangent,
                include_centerlines=inc_center,
                hlr_mode=hlr_mode,
                deflection=deflection,
                show_title=label_std,
                is_orthographic_aligned=True,
            )

    # 2. 构建独立剖视图（如斜剖视图、独立移出/阶梯/全剖/半剖视图）
    extra_views: List[ProjectedView] = []
    for idx, sec in enumerate(standalone_sections):
        sname = str(sec.get("name") or chr(ord("A") + idx)).strip()
        mode = str(sec.get("mode") or "full").strip().lower()
        slabel = sec.get("label") or f"{sname}-{sname}"
        plane_spec = sec.get("normal", sec.get("plane", "front"))
        if sec.get("azimuth_deg") is not None or sec.get("elevation_deg") is not None:
            az = float(sec.get("azimuth_deg", 0.0))
            el = float(sec.get("elevation_deg", 0.0))
            rl = float(sec.get("roll_deg", 0.0))
            s_dir, u_dir = frame.spherical_to_sight_up(az, el, rl)
            right, up, normal = frame.resolve_view_axes(s_dir, u_dir)
        else:
            right, up, normal = frame.resolve_view_axes(
                plane_spec,
                up_override=sec.get("up"),
                roll_deg=float(sec.get("roll_deg", 0.0)),
            )

        offset = float(sec.get("offset", 0.0))
        if sec.get("origin") is not None:
            origin = m3.add(m3.v3(sec["origin"]), m3.scale(normal, offset))
        else:
            origin = m3.add(bbox_ctr, m3.scale(normal, offset))

        skey = f"sec_{sname}_{idx}"
        hid_flag = _resolve_hidden_flag(skey, sec.get("hidden"), cfg, default_override=False)
        step_split = float(sec.get("step_split_u", m3.dot(bbox_ctr, right)))
        step_off2 = float(sec["step_offset2"]) if sec.get("step_offset2") is not None else None

        pv = build_section_view(
            shape,
            key=skey,
            title=slabel,
            origin=origin,
            normal=normal,
            right=right,
            up=up,
            mode=mode,
            half_side=str(sec.get("half_side", "right")).lower(),
            step_offset2=step_off2,
            step_split_u=step_split,
            include_hidden=hid_flag,
            omit_half_external_hidden=not hid_flag,
            include_tangent=inc_tangent,
            include_centerlines=inc_center,
            hlr_mode=hlr_mode,
            deflection=deflection,
            is_orthographic_aligned=False,
        )
        extra_views.append(pv)
        deferred_callouts.append(
            (sname, origin, normal, mode, step_off2, step_split, right, sec.get("mark_on", "auto"))
        )

    # 3. 构建自定义视图（任意向量、球面方位角/仰角、向视图、正等轴测图等）
    for idx, cv in enumerate(customs_cfg):
        cname = str(cv.get("name") or f"custom_{idx + 1}").strip()
        roll_deg = float(cv.get("roll_deg", 0.0))
        dir_spec = cv.get("dir", cv.get("sight", cv.get("preset", "iso")))
        is_iso_preset = isinstance(dir_spec, str) and dir_spec.strip().lower() in PRESET_CUSTOM_SPECS

        if cv.get("azimuth_deg") is not None or cv.get("elevation_deg") is not None:
            az = float(cv.get("azimuth_deg", 45.0))
            el = float(cv.get("elevation_deg", 35.264))
            s_dir, u_dir = frame.spherical_to_sight_up(az, el, roll_deg)
            right, up, sight = frame.resolve_view_axes(s_dir, u_dir)
            default_title = f"自定义视图({az:g}°, {el:g}°)"
        else:
            right, up, sight = frame.resolve_view_axes(dir_spec, up_override=cv.get("up"), roll_deg=roll_deg)
            if is_iso_preset:
                default_title = PRESET_CUSTOM_SPECS[dir_spec.strip().lower()]["title"]
            else:
                default_title = f"{cname}向" if len(cname) <= 2 and cname.isalpha() else cname

        clabel = cv.get("label") or cv.get("title") or default_title
        # 轴测图按机械制图惯例默认不画内部虚线，向视图/斜视图默认跟随全局虚线设置；均支持显式覆盖
        default_hid = False if is_iso_preset else None
        hid_flag = _resolve_hidden_flag(cname, cv.get("hidden"), cfg, default_override=default_hid)
        # 轴测图一般不叠加正交回转中心十字以免混乱，正交/向视图保留中心线
        use_cl = bool(cv.get("center_lines", False if is_iso_preset else inc_center))

        pv = build_standard_or_custom_view(
            shape,
            key=cname,
            title=clabel,
            right=right,
            up=up,
            sight=sight,
            include_hidden=hid_flag,
            include_tangent=inc_tangent,
            include_centerlines=use_cl,
            hlr_mode=hlr_mode,
            deflection=deflection,
            show_title=True,
            is_orthographic_aligned=False,
        )
        extra_views.append(pv)
        if cv.get("mark_arrow_on"):
            _attach_custom_view_arrow(cname, sight, cv["mark_arrow_on"], ortho_views)

    # 4. 将剖切符号投射附加到对应的参考基本视图上
    for args in deferred_callouts:
        _attach_section_callout(*args, ortho_views=ortho_views)

    # 5. 执行满足“长对正、高平齐、宽相等”的精确图幅排版
    sheet = _compute_sheet_layout(
        ortho_views=ortho_views,
        extra_views=extra_views,
        cfg=cfg,
        model_bbox=(bmin, bmax),
    )

    # 6. 应用用户通过鼠标自由拖曳视图产生的偏移微调（若有）
    v_offsets = cfg.get("view_offsets") or {}
    if v_offsets:
        for pv in sheet.placed_views:
            if pv.view.key in v_offsets:
                dx, dy = v_offsets[pv.view.key]
                pv.ox += float(dx)
                pv.oy += float(dy)

    return sheet


def _ortho_grid_positions(projection: str, present_keys: Sequence[str]) -> Dict[str, Tuple[int, int]]:
    """返回正交基本视图在十字网格中的 (col, row) 坐标：
    (0, 0) 恒为 front（或基准视图）。
    第一角投影法(GB/T): 左视图在右(+1,0)，右视图在左(-1,0)，俯视图在下(0,-1)，仰视图在上(0,+1)，后视图在最右(+2,0)。
    第三角投影法(ISO/ASME): 左视图在左(-1,0)，右视图在右(+1,0)，俯视图在上(0,+1)，仰视图在下(0,-1)，后视图在最右(+2,0)。
    """
    if projection == "third":
        mapping = {
            "front":  (0, 0),
            "top":    (0, 1),
            "bottom": (0, -1),
            "left":   (-1, 0),
            "right":  (1, 0),
            "rear":   (2, 0) if "right" in present_keys else (1, 0),
        }
    else:
        mapping = {
            "front":  (0, 0),
            "top":    (0, -1),
            "bottom": (0, 1),
            "left":   (1, 0),
            "right":  (-1, 0),
            "rear":   (2, 0) if "left" in present_keys else (1, 0),
        }
    return {k: mapping[k] for k in present_keys if k in mapping}


def _evaluate_layout_at_scale(
    ortho_views: Dict[str, ProjectedView],
    grid_pos: Dict[str, Tuple[int, int]],
    extra_views: Sequence[ProjectedView],
    scale: float,
    gap_mm: float,
) -> Tuple[List[PlacedView], float, float]:
    """在给定比例 scale 下，按严格三维投影锚点对齐各行列正交视图，并排布附加视图。
    返回 (placed_views, total_width_mm, total_height_mm)，且整体左下角对齐到 (0, 0)。
    """
    placed: List[PlacedView] = []

    if ortho_views:
        cols = sorted({c for c, _ in grid_pos.values()})
        rows = sorted({r for _, r in grid_pos.values()})

        # 统计每一列在投影坐标 u 下的 [umin, umax]，以及每一行在投影坐标 v 下的 [vmin, vmax]
        col_u_bounds: Dict[int, Tuple[float, float]] = {}
        row_v_bounds: Dict[int, Tuple[float, float]] = {}

        for k, pv in ortho_views.items():
            c, r = grid_pos[k]
            u0, v0, u1, v1 = pv.geometry_bounds()
            # 为带标题或剖切符号的视图预留少量标注边距
            pad_u = 8.0 / scale if pv.callouts or pv.view_arrows else 0.0
            pad_v_bot = 10.0 / scale if pv.show_title else (6.0 / scale if pv.callouts else 0.0)
            pad_v_top = 6.0 / scale if pv.callouts else 0.0
            u0_p, u1_p = u0 - pad_u, u1 + pad_u
            v0_p, v1_p = v0 - pad_v_bot, v1 + pad_v_top

            if c not in col_u_bounds:
                col_u_bounds[c] = (u0_p, u1_p)
            else:
                col_u_bounds[c] = (min(col_u_bounds[c][0], u0_p), max(col_u_bounds[c][1], u1_p))

            if r not in row_v_bounds:
                row_v_bounds[r] = (v0_p, v1_p)
            else:
                row_v_bounds[r] = (min(row_v_bounds[r][0], v0_p), max(row_v_bounds[r][1], v1_p))

        # 关键原则：同一列共享完全相同的 ox_col[c]，保证主/俯/仰视图 u=P·R 坐标 100% 严格“长对正”！
        #          同一行共享完全相同的 oy_row[r]，保证主/左/右/后视图 v=P·U 坐标 100% 严格“高平齐”！
        ox_col: Dict[int, float] = {}
        cursor_x = 0.0
        for c in cols:
            umin_c, umax_c = col_u_bounds[c]
            ox_col[c] = cursor_x - umin_c * scale
            cursor_x = umax_c * scale + ox_col[c] + gap_mm
        ortho_w = max(0.0, cursor_x - gap_mm)

        oy_row: Dict[int, float] = {}
        cursor_y = 0.0
        for r in rows:
            vmin_r, vmax_r = row_v_bounds[r]
            oy_row[r] = cursor_y - vmin_r * scale
            cursor_y = vmax_r * scale + oy_row[r] + gap_mm
        ortho_h = max(0.0, cursor_y - gap_mm)

        for k, pv in ortho_views.items():
            c, r = grid_pos[k]
            placed.append(PlacedView(view=pv, scale=scale, ox=ox_col[c], oy=oy_row[r]))
    else:
        ortho_w, ortho_h = 0.0, 0.0

    # 排布独立剖视图与自定义视图（置于正交视图组右侧区域，自上而下或网格排列，避让右下角标题栏）
    if extra_views:
        start_x = (ortho_w + gap_mm * 1.25) if ortho_w > 0 else 0.0
        # 若附加视图超过 2 个则分 2 列排布
        n_cols_extra = 2 if len(extra_views) >= 3 else 1
        col_items: List[List[ProjectedView]] = [[] for _ in range(n_cols_extra)]
        for i, ev in enumerate(extra_views):
            col_items[i % n_cols_extra].append(ev)

        cur_col_x = start_x
        max_extra_top = ortho_h
        for col_list in col_items:
            if not col_list:
                continue
            col_w = 0.0
            # 先算总高以决定自顶向下对齐
            col_heights = []
            for ev in col_list:
                u0, v0, u1, v1 = ev.geometry_bounds()
                w_mm = (u1 - u0) * scale
                h_mm = (v1 - v0) * scale + 10.0  # 底部留出视图标题空间
                col_w = max(col_w, w_mm)
                col_heights.append((ev, u0, v0, u1, v1, w_mm, h_mm))
            total_col_h = sum(x[6] for x in col_heights) + gap_mm * (len(col_heights) - 1)
            top_y = max(ortho_h, total_col_h)
            max_extra_top = max(max_extra_top, top_y)
            y_cursor = top_y
            for ev, u0, v0, u1, v1, w_mm, h_mm in col_heights:
                # 在该辅助列内水平居中
                ox = cur_col_x + 0.5 * (col_w - w_mm) - u0 * scale
                oy = y_cursor - (v1 - v0) * scale - v0 * scale
                placed.append(PlacedView(view=ev, scale=scale, ox=ox, oy=oy))
                y_cursor -= h_mm + gap_mm
            cur_col_x += col_w + gap_mm

        total_w = cur_col_x - gap_mm
        total_h = max_extra_top
    else:
        total_w, total_h = ortho_w, ortho_h

    return placed, total_w, total_h


def _compute_sheet_layout(
    ortho_views: Dict[str, ProjectedView],
    extra_views: Sequence[ProjectedView],
    cfg: Dict[str, Any],
    model_bbox: Tuple[Vec3, Vec3],
) -> SheetLayout:
    projection = str(cfg.get("projection", "first")).lower()
    grid_pos = _ortho_grid_positions(projection, list(ortho_views.keys()))

    paper_cfg = str(cfg.get("paper", "auto")).upper()
    scale_cfg = cfg.get("scale", "auto")

    # 标题栏高度预留 42mm（位于图框右下角）
    title_h_reserve = 46.0 if paper_cfg != "NONE" else 0.0

    def usable_area(p_name: str) -> Tuple[float, float]:
        W, H, ml, mo = PAPER_SIZES_MM[p_name]
        # 内框可用宽高，四周再留 14mm 呼吸余量，底部为标题栏避让预留空间
        return (W - ml - mo - 28.0, H - 2 * mo - 24.0 - title_h_reserve * 0.55)

    # 情形 1：无图框模式
    if paper_cfg == "NONE":
        sc = 1.0 if scale_cfg == "auto" else float(scale_cfg)
        gap = 25.0
        placed, tw, th = _evaluate_layout_at_scale(ortho_views, grid_pos, extra_views, sc, gap)
        pad = 20.0
        for pv in placed:
            pv.ox += pad
            pv.oy += pad
        return SheetLayout(
            paper_name="NONE",
            width=tw + 2 * pad,
            height=th + 2 * pad,
            margin_left=0.0,
            margin_other=0.0,
            scale=sc,
            projection=projection,
            placed_views=placed,
            title_block=dict(cfg.get("title_block") or {}),
            overall_dimensions=bool(cfg.get("overall_dimensions", False)),
            model_bbox=model_bbox,
        )

    # 情形 2：自动或指定图幅 + 自动或指定标准比例
    candidate_papers = ["A3", "A2", "A4", "A1", "A0"] if paper_cfg == "AUTO" else [paper_cfg]
    if paper_cfg != "AUTO" and paper_cfg not in PAPER_SIZES_MM:
        raise ValueError(f"未知图幅: {paper_cfg!r}，可选 auto/none/A4/A3/A2/A1/A0")

    chosen_paper = candidate_papers[0]
    chosen_scale = 1.0 if scale_cfg == "auto" else float(scale_cfg)

    if scale_cfg == "auto" and paper_cfg == "AUTO":
        # 优先尝试 1:1 放入 A4 / A3 / A2，否则在 A3/A2 下寻找最大可用标准比例
        found = False
        for pref_p in ("A4", "A3", "A2"):
            uw, uh = usable_area(pref_p)
            _, tw, th = _evaluate_layout_at_scale(ortho_views, grid_pos, extra_views, 1.0, 26.0)
            if tw <= uw and th <= uh and tw >= 0.25 * uw:
                chosen_paper, chosen_scale = pref_p, 1.0
                found = True
                break
        if not found:
            chosen_paper = "A3"
            uw, uh = usable_area("A3")
            for sc in GB_STANDARD_SCALES:
                _, tw, th = _evaluate_layout_at_scale(ortho_views, grid_pos, extra_views, sc, 26.0)
                if tw <= uw and th <= uh:
                    chosen_scale = sc
                    # 若比例过小则尝试升一档图幅到 A2
                    if sc < 0.4:
                        uw2, uh2 = usable_area("A2")
                        for sc2 in GB_STANDARD_SCALES:
                            _, tw2, th2 = _evaluate_layout_at_scale(ortho_views, grid_pos, extra_views, sc2, 30.0)
                            if tw2 <= uw2 and th2 <= uh2:
                                chosen_paper, chosen_scale = "A2", sc2
                                break
                    break
    elif scale_cfg == "auto":
        uw, uh = usable_area(chosen_paper)
        chosen_scale = GB_STANDARD_SCALES[-1]
        for sc in GB_STANDARD_SCALES:
            _, tw, th = _evaluate_layout_at_scale(ortho_views, grid_pos, extra_views, sc, 26.0)
            if tw <= uw and th <= uh:
                chosen_scale = sc
                break
    elif paper_cfg == "AUTO":
        for p in ("A4", "A3", "A2", "A1", "A0"):
            uw, uh = usable_area(p)
            _, tw, th = _evaluate_layout_at_scale(ortho_views, grid_pos, extra_views, chosen_scale, 26.0)
            if tw <= uw and th <= uh:
                chosen_paper = p
                break
        else:
            chosen_paper = "A0"

    W, H, ml, mo = PAPER_SIZES_MM[chosen_paper]
    gap = 24.0 if chosen_paper == "A4" else 30.0
    placed, tw, th = _evaluate_layout_at_scale(ortho_views, grid_pos, extra_views, chosen_scale, gap)

    # 将全部视图整体平移至图框有效绘图区居中偏上位置（底部避让右下角标题栏）
    inner_x0, inner_x1 = ml, W - mo
    inner_y0, inner_y1 = mo + 28.0, H - mo
    shift_x = inner_x0 + max(10.0, 0.5 * ((inner_x1 - inner_x0) - tw))
    shift_y = inner_y0 + max(10.0, 0.5 * ((inner_y1 - inner_y0) - th))
    for pv in placed:
        pv.ox += shift_x
        pv.oy += shift_y

    return SheetLayout(
        paper_name=chosen_paper,
        width=W,
        height=H,
        margin_left=ml,
        margin_other=mo,
        scale=chosen_scale,
        projection=projection,
        placed_views=placed,
        title_block=dict(cfg.get("title_block") or {}),
        overall_dimensions=bool(cfg.get("overall_dimensions", False)),
        model_bbox=model_bbox,
    )
