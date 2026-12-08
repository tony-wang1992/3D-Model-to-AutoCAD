"""高保真 2D 工程图渲染器与 3D 模型/剖切面交互预览渲染器（基于 Matplotlib）：
- 支持导出高清 PNG / PDF / SVG 图纸预览
- 支持嵌入桌面 GUI 画布实现滚轮缩放、拖拽平移与剖切平面三维实时可视化
- 剖面填充采用带内孔孤岛的复合 Path（确保孔内绝不画剖面线）
"""
from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

import matplotlib
import matplotlib.patches as mpatches
import matplotlib.path as mpath
from matplotlib.collections import LineCollection

from . import math3d as m3
from .entities import (
    LAYER_HIDDEN,
    LAYER_TANGENT_HID,
    LAYER_TANGENT_VIS,
    LAYER_VISIBLE,
    Arc2D,
    Circle2D,
    Ellipse2D,
    HatchRegion2D,
    Line2D,
    Polyline2D,
)
from .layout import SheetLayout, format_scale_ratio
from .math3d import Vec2, Vec3

# 配置中文字体，避免中文乱码或缺失字形告警
matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False


def _hatch_region_to_compound_path(hr: HatchRegion2D) -> Optional[mpath.Path]:
    verts: List[Vec2] = []
    codes: List[int] = []

    def add_ring(ring: Sequence[Vec2]) -> None:
        if len(ring) < 3:
            return
        verts.append(ring[0])
        codes.append(mpath.Path.MOVETO)
        for p in ring[1:]:
            verts.append(p)
            codes.append(mpath.Path.LINETO)
        verts.append(ring[0])
        codes.append(mpath.Path.CLOSEPOLY)

    add_ring(hr.outer)
    for hole in hr.holes:
        add_ring(hole)
    if not verts:
        return None
    return mpath.Path(verts, codes)


def render_sheet_to_axes(
    ax,
    layout: SheetLayout,
    *,
    dark_cad_theme: bool = False,
) -> None:
    """将 SheetLayout 完整绘制到给定的 Matplotlib 2D Axes 上。"""
    ax.clear()
    bg = "#141820" if dark_cad_theme else "#FFFFFF"
    c_vis = "#F2F5FA" if dark_cad_theme else "#111111"
    c_hid = "#00C8E8" if dark_cad_theme else "#008B9E"
    c_ctr = "#FF4D4F" if dark_cad_theme else "#D62828"
    c_hat = "#8C98A8" if dark_cad_theme else "#555555"
    c_ann = "#52C41A" if dark_cad_theme else "#1B7A2B"
    c_frm = "#D0D7E2" if dark_cad_theme else "#222222"

    ax.set_facecolor(bg)
    ax.set_aspect("equal", adjustable="box")

    vis_segs: List[List[Vec2]] = []
    hid_segs: List[List[Vec2]] = []
    tan_segs: List[List[Vec2]] = []
    ctr_segs: List[List[Vec2]] = []
    sec_thick_segs: List[List[Vec2]] = []

    for pv in layout.placed_views:
        v = pv.view
        sx, ox, oy = pv.scale, pv.ox, pv.oy

        # 1. 带内孔孤岛的 45° 金属剖面线填充
        for hr in v.hatch_regions:
            tr = hr.transformed(sx, ox, oy)
            cpath = _hatch_region_to_compound_path(tr)
            if cpath is not None:
                patch = mpatches.PathPatch(
                    cpath,
                    facecolor="none",
                    edgecolor=c_hat,
                    hatch="////",
                    linewidth=0.35,
                    zorder=1,
                )
                ax.add_patch(patch)

        # 2. 图元采样
        for role, prim in v.primitives:
            t = prim.transformed(sx, ox, oy)
            if isinstance(t, Line2D):
                pts = [(t.x1, t.y1), (t.x2, t.y2)]
            elif isinstance(t, Circle2D):
                pts = [
                    (t.cx + t.r * math.cos(2 * math.pi * i / 72), t.cy + t.r * math.sin(2 * math.pi * i / 72))
                    for i in range(73)
                ]
            elif isinstance(t, Arc2D):
                pts = t.sample_points(48)
            elif isinstance(t, Ellipse2D):
                pts = t.sample_points(64)
            elif isinstance(t, Polyline2D):
                pts = list(t.points) + ([t.points[0]] if t.closed and t.points else [])
            else:
                continue

            if role == LAYER_VISIBLE:
                vis_segs.append(pts)
            elif role in (LAYER_HIDDEN, LAYER_TANGENT_HID):
                hid_segs.append(pts)
            else:
                tan_segs.append(pts)

        # 3. 中心十字与回转轴线
        for m in v.center_marks:
            cx, cy = m.cx * sx + ox, m.cy * sx + oy
            r_mm = m.r * sx
            arm = r_mm + max(2.0, min(5.0, 0.2 * r_mm))
            ctr_segs.append([(cx - arm, cy), (cx + arm, cy)])
            ctr_segs.append([(cx, cy - arm), (cx, cy + arm)])

        for al in v.axis_lines:
            x1, y1 = al.x1 * sx + ox, al.y1 * sx + oy
            x2, y2 = al.x2 * sx + ox, al.y2 * sx + oy
            dx, dy = x2 - x1, y2 - y1
            L = math.hypot(dx, dy)
            if L >= 0.5:
                ext = max(2.5, min(6.0, 0.1 * L))
                ux, uy = dx / L, dy / L
                ctr_segs.append([(x1 - ux * ext, y1 - uy * ext), (x2 + ux * ext, y2 + uy * ext)])

        # 4. 剖切符号 (A-A) 与向视图箭头
        for co in v.callouts:
            pts = [(x * sx + ox, y * sx + oy) for x, y in co.polyline_pts]
            if len(pts) < 2:
                continue
            an = co.arrow_dir
            for idx_a, idx_b in ((0, 1), (-1, -2)):
                p_end, p_in = pts[idx_a], pts[idx_b]
                vx, vy = p_in[0] - p_end[0], p_in[1] - p_end[1]
                sl = math.hypot(vx, vy)
                if sl > 1e-6:
                    st = min(6.0, 0.35 * sl)
                    sec_thick_segs.append([p_end, (p_end[0] + vx / sl * st, p_end[1] + vy / sl * st)])
            if len(pts) > 2:
                ctr_segs.append(pts)
                for i in range(1, len(pts) - 1):
                    pc = pts[i]
                    for nb in (pts[i - 1], pts[i + 1]):
                        vx, vy = nb[0] - pc[0], nb[1] - pc[1]
                        sl = math.hypot(vx, vy)
                        if sl > 1e-6:
                            st = min(4.5, 0.4 * sl)
                            sec_thick_segs.append([pc, (pc[0] + vx / sl * st, pc[1] + vy / sl * st)])

            for p_end in (pts[0], pts[-1]):
                tip = (p_end[0] + an[0] * 7.5, p_end[1] + an[1] * 7.5)
                ax.annotate(
                    "",
                    xy=tip,
                    xytext=p_end,
                    arrowprops=dict(arrowstyle="-|>", color=c_ann, lw=0.9, mutation_scale=9),
                    zorder=5,
                )
                ax.text(
                    tip[0] + an[0] * 3.5,
                    tip[1] + an[1] * 3.5,
                    co.label,
                    color=c_ann,
                    fontsize=8.5,
                    fontweight="bold",
                    ha="center",
                    va="center",
                    zorder=6,
                )

        for va in v.view_arrows:
            tip = (va.tip[0] * sx + ox, va.tip[1] * sx + oy)
            d = va.direction
            tail = (tip[0] - d[0] * 8.5, tip[1] - d[1] * 8.5)
            ax.annotate(
                "",
                xy=tip,
                xytext=tail,
                arrowprops=dict(arrowstyle="-|>", color=c_ann, lw=0.9, mutation_scale=9),
                zorder=5,
            )
            ax.text(
                tail[0] - d[0] * 3.5,
                tail[1] - d[1] * 3.5,
                va.label,
                color=c_ann,
                fontsize=8.5,
                ha="center",
                va="center",
                zorder=6,
            )

        # 5. 视图标题文字
        if v.show_title and v.title:
            bx0, by0, bx1, _ = pv.sheet_bounds()
            ax.text(
                0.5 * (bx0 + bx1),
                by0 - 6.0,
                v.title,
                color=c_ann,
                fontsize=8.5,
                ha="center",
                va="center",
                zorder=6,
            )

    if ctr_segs:
        ax.add_collection(
            LineCollection(ctr_segs, colors=c_ctr, linewidths=0.55, linestyles=(0, (10, 2.2, 1.6, 2.2)), zorder=2)
        )
    if tan_segs:
        ax.add_collection(LineCollection(tan_segs, colors=c_hat, linewidths=0.5, zorder=2))
    if hid_segs:
        ax.add_collection(
            LineCollection(hid_segs, colors=c_hid, linewidths=0.70, linestyles=(0, (4.5, 2.0)), zorder=3)
        )
    if vis_segs:
        ax.add_collection(LineCollection(vis_segs, colors=c_vis, linewidths=1.35, zorder=4))
    if sec_thick_segs:
        ax.add_collection(LineCollection(sec_thick_segs, colors=c_vis, linewidths=2.2, zorder=5))

    # 6. 图框与标题栏
    W, H = layout.width, layout.height
    if layout.paper_name != "NONE":
        ml, mo = layout.margin_left, layout.margin_other
        ax.plot([0, W, W, 0, 0], [0, 0, H, H, 0], color=c_frm, lw=0.6, zorder=1)
        ix0, iy0, ix1, iy1 = ml, mo, W - mo, H - mo
        ax.plot([ix0, ix1, ix1, ix0, ix0], [iy0, iy0, iy1, iy1, iy0], color=c_frm, lw=1.4, zorder=2)

        tb_w = min(160.0, (ix1 - ix0) - 6.0)
        tb_h = 32.0
        tx0, ty0, tx1, ty1 = ix1 - tb_w, iy0, ix1, iy0 + tb_h
        ax.plot([tx0, tx1, tx1, tx0, tx0], [ty0, ty0, ty1, ty1, ty0], color=c_frm, lw=1.2, zorder=2)
        for r in (1, 2, 3):
            yy = ty0 + r * 8.0
            ax.plot([tx0, tx0 + 82.0 if r == 2 else tx1], [yy, yy], color=c_frm, lw=0.5, zorder=2)
        ax.plot([tx0 + 28, tx0 + 28], [ty0, ty1], color=c_frm, lw=0.5, zorder=2)
        ax.plot([tx0 + 82, tx0 + 82], [ty0, ty1], color=c_frm, lw=0.5, zorder=2)
        ax.plot([tx0 + 118, tx0 + 118], [ty0, ty0 + 8], color=c_frm, lw=0.5, zorder=2)

        tb = layout.title_block
        from datetime import date as _date
        proj_tag = "第一角画法" if layout.projection == "first" else "第三角画法"
        ax.text(0.5 * (tx0 + 82 + tx1), ty0 + 28, tb.get("company", ""), color=c_frm, fontsize=6.5, ha="center", va="center")
        ax.text(0.5 * (tx0 + 82 + tx1), ty0 + 16, tb.get("part_name", ""), color=c_frm, fontsize=9.0, fontweight="bold", ha="center", va="center")
        ax.text(0.5 * (tx0 + 82 + tx0 + 118), ty0 + 4, tb.get("drawing_no", ""), color=c_frm, fontsize=6.0, ha="center", va="center")
        ax.text(0.5 * (tx0 + 118 + tx1), ty0 + 4, f"图幅 {layout.paper_name}", color=c_frm, fontsize=6.0, ha="center", va="center")
        ax.text(tx0 + 14, ty0 + 28, "设计", color=c_frm, fontsize=6.0, ha="center", va="center")
        ax.text(tx0 + 55, ty0 + 28, tb.get("designer", ""), color=c_frm, fontsize=6.0, ha="center", va="center")
        ax.text(tx0 + 14, ty0 + 20, "日期", color=c_frm, fontsize=6.0, ha="center", va="center")
        ax.text(tx0 + 55, ty0 + 20, _date.today().isoformat(), color=c_frm, fontsize=5.8, ha="center", va="center")
        ax.text(tx0 + 14, ty0 + 12, "材料", color=c_frm, fontsize=6.0, ha="center", va="center")
        ax.text(tx0 + 55, ty0 + 12, tb.get("material", ""), color=c_frm, fontsize=6.0, ha="center", va="center")
        ax.text(tx0 + 14, ty0 + 4, f"比例 {format_scale_ratio(layout.scale)}", color=c_frm, fontsize=5.8, ha="center", va="center")

        # 标题栏第一角/第三角投影识别符号绘制
        scx, scy = tx0 + 42.0, ty0 + 4.0
        rs, rb = 1.6, 3.0
        if layout.projection == "first":
            px0, px1, ccx = scx - 7.5, scx - 1.2, scx + 4.2
            ax.plot([px0, px1, px1, px0, px0], [scy - rb, scy - rs, scy + rs, scy + rb, scy - rb], color=c_frm, lw=0.65)
        else:
            ccx, px0, px1 = scx - 4.2, scx + 1.2, scx + 7.5
            ax.plot([px0, px1, px1, px0, px0], [scy - rs, scy - rb, scy + rb, scy + rs, scy - rs], color=c_frm, lw=0.65)
        ax.add_patch(mpatches.Circle((ccx, scy), rs, fill=False, edgecolor=c_frm, lw=0.65))
        ax.add_patch(mpatches.Circle((ccx, scy), rb, fill=False, edgecolor=c_frm, lw=0.65))
        ax.text(tx0 + 68.5, ty0 + 4, proj_tag, color=c_frm, fontsize=5.5, ha="center", va="center")

    # 7. 预览总体外廓尺寸标注
    if layout.overall_dimensions:
        by_key = {pv.view.key: pv for pv in layout.placed_views}
        inv_s = 1.0 / layout.scale if layout.scale > 1e-9 else 1.0

        def _draw_dim(p1: Vec2, p2: Vec2, offset_vec: Vec2, val_mm: float, vertical: bool = False):
            q1 = (p1[0] + offset_vec[0], p1[1] + offset_vec[1])
            q2 = (p2[0] + offset_vec[0], p2[1] + offset_vec[1])
            ax.plot([p1[0], q1[0]], [p1[1], q1[1]], color=c_ann, lw=0.45)
            ax.plot([p2[0], q2[0]], [p2[1], q2[1]], color=c_ann, lw=0.45)
            ax.annotate("", xy=q2, xytext=q1, arrowprops=dict(arrowstyle="<->", color=c_ann, lw=0.65, mutation_scale=7))
            mx, my = 0.5 * (q1[0] + q2[0]), 0.5 * (q1[1] + q2[1])
            lbl = f"{val_mm:g}"
            if vertical:
                ax.text(mx - 2.2, my, lbl, color=c_ann, fontsize=6.8, rotation=90, ha="center", va="center")
            else:
                ax.text(mx, my + 2.0, lbl, color=c_ann, fontsize=6.8, ha="center", va="center")

        if "front" in by_key:
            x0, y0, x1, y1 = by_key["front"].sheet_bounds()
            _draw_dim((x0, y1), (x1, y1), (0.0, 8.0), round((x1 - x0) * inv_s, 1), vertical=False)
            _draw_dim((x0, y0), (x0, y1), (-8.0, 0.0), round((y1 - y0) * inv_s, 1), vertical=True)
        if "top" in by_key:
            x0, y0, x1, y1 = by_key["top"].sheet_bounds()
            _draw_dim((x0, y0), (x0, y1), (-8.0, 0.0), round((y1 - y0) * inv_s, 1), vertical=True)

    pad = max(6.0, 0.02 * W)
    ax.set_xlim(-pad, W + pad)
    ax.set_ylim(-pad, H + pad)
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)


def save_sheet_preview(
    layout: SheetLayout,
    path: str,
    *,
    dpi: int = 220,
    dark_cad_theme: bool = False,
) -> str:
    """将工程图保存为 PNG / PDF / SVG 预览文件。"""
    import matplotlib.pyplot as plt

    aspect = layout.height / max(layout.width, 1.0)
    fig_w = 13.0
    fig_h = max(4.5, fig_w * aspect)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=dpi)
    fig.patch.set_facecolor("#141820" if dark_cad_theme else "#FFFFFF")
    render_sheet_to_axes(ax, layout, dark_cad_theme=dark_cad_theme)
    fig.tight_layout(pad=0.15)
    fig.savefig(path, dpi=dpi, facecolor=fig.get_facecolor())
    plt.close(fig)
    return path


def render_3d_wireframe_preview(
    ax3d,
    wireframe_polylines: Sequence[Sequence[Vec3]],
    bbox: Tuple[Vec3, Vec3],
    *,
    section_planes: Sequence[Tuple[str, Vec3, Vec3]] = (),
    custom_sights: Sequence[Tuple[str, Vec3]] = (),
) -> None:
    """在 Matplotlib 3D Axes 上绘制模型三维线框、半透明剖切平面与自定义视线箭头。"""
    from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection

    ax3d.clear()
    ax3d.set_facecolor("#181D27")
    bmin, bmax = bbox
    ctr = m3.scale(m3.add(bmin, bmax), 0.5)
    span = max(bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2], 10.0) * 0.62

    if wireframe_polylines:
        lc = Line3DCollection(wireframe_polylines, colors="#69B1FF", linewidths=0.75, alpha=0.88)
        ax3d.add_collection3d(lc)

    # 绘制剖切平面示意半透明切片与法向箭头
    for label, origin, normal in section_planes:
        try:
            n = m3.norm(normal)
            u = m3.any_perp(n)
            v = m3.norm(m3.cross(n, u))
            s = span * 0.95
            quad = [
                m3.add(origin, m3.add(m3.scale(u, -s), m3.scale(v, -s))),
                m3.add(origin, m3.add(m3.scale(u,  s), m3.scale(v, -s))),
                m3.add(origin, m3.add(m3.scale(u,  s), m3.scale(v,  s))),
                m3.add(origin, m3.add(m3.scale(u, -s), m3.scale(v,  s))),
            ]
            poly = Poly3DCollection([quad], alpha=0.25, facecolor="#FF7875", edgecolor="#FF4D4F", linewidths=1.2)
            ax3d.add_collection3d(poly)
            ax3d.quiver(
                origin[0], origin[1], origin[2],
                n[0] * s * 0.55, n[1] * s * 0.55, n[2] * s * 0.55,
                color="#FF4D4F", linewidth=1.6, arrow_length_ratio=0.25,
            )
            ax3d.text(quad[2][0], quad[2][1], quad[2][2], f" 剖面 {label}", color="#FF7875", fontsize=8)
        except Exception:
            continue

    # 绘制自定义视图观察方向箭头
    for label, sight in custom_sights:
        try:
            s_dir = m3.norm(sight)
            start = m3.sub(ctr, m3.scale(s_dir, span * 1.35))
            vec_len = span * 0.55
            ax3d.quiver(
                start[0], start[1], start[2],
                s_dir[0] * vec_len, s_dir[1] * vec_len, s_dir[2] * vec_len,
                color="#95DE64", linewidth=1.8, arrow_length_ratio=0.28,
            )
            ax3d.text(start[0], start[1], start[2], f" {label}", color="#95DE64", fontsize=8)
        except Exception:
            continue

    ax3d.set_xlim(ctr[0] - span, ctr[0] + span)
    ax3d.set_ylim(ctr[1] - span, ctr[1] + span)
    ax3d.set_zlim(ctr[2] - span, ctr[2] + span)
    ax3d.set_xlabel("X (右)", color="#A0AAB8", fontsize=7.5)
    ax3d.set_ylabel("Y (深/前→后)", color="#A0AAB8", fontsize=7.5)
    ax3d.set_zlabel("Z (上)", color="#A0AAB8", fontsize=7.5)
    ax3d.tick_params(colors="#788292", labelsize=6.5)
