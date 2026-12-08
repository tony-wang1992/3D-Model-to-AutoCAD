"""AutoCAD DXF / 原生 DWG 工程图导出器：
- 严格遵循 GB/T 4457.4 机械制图图线标准建立图层、颜色、线型与线宽
- 输出真实解析 CAD 图元：LINE, CIRCLE, ARC, ELLIPSE, LWPOLYLINE, HATCH(含内孔孤岛), DIMENSION
- 绘制 GB/T 14689 标准图框、GB/T 10609.1 标题栏与第一角/第三角投影识别符号
- 自动探测本机 AutoCAD (accoreconsole.exe) 或 ODA File Converter 直接导出原生 .dwg 文件
"""
from __future__ import annotations

import glob
import math
import os
import shutil
import subprocess
import tempfile
from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

from .entities import (
    LAYER_HIDDEN,
    LAYER_TANGENT_HID,
    LAYER_TANGENT_VIS,
    LAYER_VISIBLE,
    Arc2D,
    AxisLine2D,
    CenterMark2D,
    Circle2D,
    DirectionArrow2D,
    Ellipse2D,
    HatchRegion2D,
    Line2D,
    Polyline2D,
    SectionCallout2D,
)
from .layout import PlacedView, SheetLayout, format_scale_ratio
from .math3d import Vec2

# 图层名称定义（符合国内机械 CAD 图层规范）
LY_VISIBLE = "01_VISIBLE"         # 粗实线 0.50mm (白/黑 ACI 7)
LY_HIDDEN = "02_HIDDEN"           # 细虚线 0.25mm (青色 ACI 4)
LY_CENTER = "03_CENTER"           # 细点画线 0.25mm (红色 ACI 1)
LY_HATCH = "04_HATCH"             # 剖面线 0.25mm (灰色 ACI 8)
LY_TANGENT = "05_TANGENT"         # 过渡细实线 0.25mm (灰色 ACI 8)
LY_SECTION = "06_SECTION_SYM"     # 剖切符号粗短画 0.70mm (白/黑 ACI 7)
LY_ANNOT = "07_ANNOTATION"        # 标注与文字 0.25mm (绿色 ACI 3)
LY_FRAME = "08_FRAME"             # 图框与标题栏 0.50mm/0.25mm (白/黑 ACI 7)


def _setup_dxf_document(layout: SheetLayout) -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4        # 毫米 (mm)
    doc.header["$MEASUREMENT"] = 1     # 公制
    doc.header["$LWDISPLAY"] = 1       # 默认开启线宽显示
    # 根据图幅自适应全局线型比例，使细虚线与细点画线在 AutoCAD 中直接清晰美观
    lt_scale = 1.0 if layout.width <= 450 else (1.4 if layout.width <= 620 else 2.0)
    doc.header["$LTSCALE"] = lt_scale

    # 注册支持中文显示的 TrueType 字体样式（Windows 原生黑体/微软雅黑，绝不乱码）
    if "GB_STYLE" not in doc.styles:
        doc.styles.add("GB_STYLE", font="simhei.ttf")

    # 注册 GB 机械制图标准细虚线与细点画线线型
    if "GB_DASHED" not in doc.linetypes:
        doc.linetypes.add(
            "GB_DASHED",
            pattern=[5.5, 4.0, -1.5],
            description="GB Hidden line ____ ____ ____",
        )
    if "GB_CENTER" not in doc.linetypes:
        doc.linetypes.add(
            "GB_CENTER",
            pattern=[16.0, 11.0, -1.8, 1.4, -1.8],
            description="GB Center line ____ . ____ . ____",
        )

    layers = doc.layers
    spec_list = [
        (LY_VISIBLE, 7, "Continuous", 50),
        (LY_HIDDEN,  4, "GB_DASHED",  25),
        (LY_CENTER,  1, "GB_CENTER",  25),
        (LY_HATCH,   8, "Continuous", 25),
        (LY_TANGENT, 8, "Continuous", 25),
        (LY_SECTION, 7, "Continuous", 70),
        (LY_ANNOT,   3, "Continuous", 25),
        (LY_FRAME,   7, "Continuous", 50),
    ]
    for name, aci_color, ltype, lw in spec_list:
        if name not in layers:
            layers.add(name, color=aci_color, linetype=ltype, lineweight=lw)

    return doc


def _dxf_layer_for_prim_role(role: str) -> Tuple[str, Optional[str]]:
    if role == LAYER_VISIBLE:
        return LY_VISIBLE, None
    if role == LAYER_HIDDEN:
        return LY_HIDDEN, None
    if role == LAYER_TANGENT_VIS:
        return LY_TANGENT, None
    if role == LAYER_TANGENT_HID:
        return LY_HIDDEN, None
    return LY_VISIBLE, None


def _emit_primitive(msp, role: str, prim, sx: float, ox: float, oy: float) -> None:
    layer, _ = _dxf_layer_for_prim_role(role)
    attribs = {"layer": layer}
    t = prim.transformed(sx, ox, oy)

    if isinstance(t, Line2D):
        msp.add_line((t.x1, t.y1), (t.x2, t.y2), dxfattribs=attribs)
    elif isinstance(t, Circle2D):
        msp.add_circle((t.cx, t.cy), t.r, dxfattribs=attribs)
    elif isinstance(t, Arc2D):
        msp.add_arc((t.cx, t.cy), t.r, t.start_deg, t.end_deg, dxfattribs=attribs)
    elif isinstance(t, Ellipse2D):
        msp.add_ellipse(
            center=(t.cx, t.cy, 0.0),
            major_axis=(t.major_x, t.major_y, 0.0),
            ratio=max(min(t.ratio, 1.0), 1e-4),
            start_param=t.start_param,
            end_param=t.end_param,
            dxfattribs=attribs,
        )
    elif isinstance(t, Polyline2D):
        msp.add_lwpolyline(t.points, close=t.closed, dxfattribs=attribs)


def _emit_hatch_region(msp, region: HatchRegion2D, sx: float, ox: float, oy: float, hatch_scale: float) -> None:
    tr = region.transformed(sx, ox, oy)
    if len(tr.outer) < 3:
        return
    hatch = msp.add_hatch(dxfattribs={"layer": LY_HATCH})
    hatch.set_pattern_fill("ANSI31", scale=hatch_scale)
    c = ezdxf.lldxf.const
    hatch.paths.add_polyline_path(
        tr.outer,
        is_closed=True,
        flags=c.BOUNDARY_PATH_EXTERNAL,
    )
    for hole in tr.holes:
        if len(hole) >= 3:
            hatch.paths.add_polyline_path(
                hole,
                is_closed=True,
                flags=c.BOUNDARY_PATH_OUTERMOST,
            )


def _emit_centerlines(
    msp,
    marks: Sequence[CenterMark2D],
    axes: Sequence[AxisLine2D],
    sx: float,
    ox: float,
    oy: float,
) -> None:
    att = {"layer": LY_CENTER}
    for m in marks:
        cx, cy = m.cx * sx + ox, m.cy * sx + oy
        r_mm = m.r * sx
        arm = r_mm + max(2.0, min(5.0, 0.2 * r_mm))
        msp.add_line((cx - arm, cy), (cx + arm, cy), dxfattribs=att)
        msp.add_line((cx, cy - arm), (cx, cy + arm), dxfattribs=att)

    for ax in axes:
        x1, y1 = ax.x1 * sx + ox, ax.y1 * sx + oy
        x2, y2 = ax.x2 * sx + ox, ax.y2 * sx + oy
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy)
        if L < 0.5:
            continue
        ext = max(2.5, min(6.0, 0.1 * L))
        ux, uy = dx / L, dy / L
        msp.add_line((x1 - ux * ext, y1 - uy * ext), (x2 + ux * ext, y2 + uy * ext), dxfattribs=att)


def _draw_filled_arrow(msp, tip: Vec2, direction: Vec2, length_mm: float = 4.2, width_mm: float = 1.4, layer: str = LY_ANNOT) -> None:
    dx, dy = direction
    L = math.hypot(dx, dy)
    if L < 1e-9:
        return
    ux, uy = dx / L, dy / L
    px, py = -uy, ux
    bx, by = tip[0] - ux * length_mm, tip[1] - uy * length_mm
    p_left = (bx + px * 0.5 * width_mm, by + py * 0.5 * width_mm)
    p_right = (bx - px * 0.5 * width_mm, by - py * 0.5 * width_mm)
    # SOLID 实体在 DXF 中顶点顺序为 1-2-3-3
    msp.add_solid([tip, p_left, p_right], dxfattribs={"layer": layer})


def _emit_section_callout(msp, co: SectionCallout2D, sx: float, ox: float, oy: float) -> None:
    """绘制符合 GB/T 4458.1 的剖切符号：
    - 两端及阶梯转折处绘制 0.70mm 粗短画（不与图形轮廓相交）
    - 两端外侧绘制细实线投射方向箭头及大写字母（始终水平正立书写！）
    """
    pts = [(x * sx + ox, y * sx + oy) for x, y in co.polyline_pts]
    if len(pts) < 2:
        return
    an = co.arrow_dir
    thick_att = {"layer": LY_SECTION, "lineweight": 70}
    thin_att = {"layer": LY_ANNOT, "lineweight": 25}

    # 起止粗短画 (长约 6mm)
    for idx_a, idx_b in ((0, 1), (-1, -2)):
        p_end = pts[idx_a]
        p_in = pts[idx_b]
        vx, vy = p_in[0] - p_end[0], p_in[1] - p_end[1]
        seg_len = math.hypot(vx, vy)
        if seg_len > 1e-6:
            stroke = min(6.0, 0.35 * seg_len)
            q = (p_end[0] + vx / seg_len * stroke, p_end[1] + vy / seg_len * stroke)
            msp.add_line(p_end, q, dxfattribs=thick_att)

    # 阶梯剖中间转折点绘制 90° 粗短折角，并画细点画连线辅助识读
    if len(pts) > 2:
        msp.add_lwpolyline(pts, dxfattribs={"layer": LY_CENTER})
        for i in range(1, len(pts) - 1):
            p_cur = pts[i]
            for nb in (pts[i - 1], pts[i + 1]):
                vx, vy = nb[0] - p_cur[0], nb[1] - p_cur[1]
                sl = math.hypot(vx, vy)
                if sl > 1e-6:
                    st = min(4.5, 0.4 * sl)
                    msp.add_line(p_cur, (p_cur[0] + vx / sl * st, p_cur[1] + vy / sl * st), dxfattribs=thick_att)

    # 两端投射方向箭头与正立字母标注
    arrow_total = 7.5
    for p_end in (pts[0], pts[-1]):
        # 箭头尖端指向剖切线外端附近或由剖切线指向投射方向：
        # GB/T 4458.1：箭头画在剖切符号两端外侧，指向投射方向
        tail = p_end
        tip = (p_end[0] + an[0] * arrow_total, p_end[1] + an[1] * arrow_total)
        msp.add_line(tail, tip, dxfattribs=thin_att)
        _draw_filled_arrow(msp, tip, an, length_mm=3.8, width_mm=1.3, layer=LY_ANNOT)
        txt_pos = (tip[0] + an[0] * 3.5, tip[1] + an[1] * 3.5)
        msp.add_text(
            co.label,
            dxfattribs={"layer": LY_ANNOT, "style": "GB_STYLE", "height": 4.5},
        ).set_placement(txt_pos, align=TextEntityAlignment.MIDDLE_CENTER)


def _emit_direction_arrow(msp, va: DirectionArrow2D, sx: float, ox: float, oy: float) -> None:
    tip = (va.tip[0] * sx + ox, va.tip[1] * sx + oy)
    d = va.direction
    tail = (tip[0] - d[0] * 8.5, tip[1] - d[1] * 8.5)
    msp.add_line(tail, tip, dxfattribs={"layer": LY_ANNOT})
    _draw_filled_arrow(msp, tip, d, length_mm=4.0, width_mm=1.3, layer=LY_ANNOT)
    txt_pos = (tail[0] - d[0] * 3.5, tail[1] - d[1] * 3.5)
    msp.add_text(
        va.label,
        dxfattribs={"layer": LY_ANNOT, "style": "GB_STYLE", "height": 4.5},
    ).set_placement(txt_pos, align=TextEntityAlignment.MIDDLE_CENTER)


def _emit_overall_dimensions(msp, layout: SheetLayout) -> None:
    """在主视图/俯视图自动附加总体长、宽、高线性尺寸标注（AutoCAD 原生 DIMENSION）。"""
    by_key = {pv.view.key: pv for pv in layout.placed_views}
    dim_att = {"layer": LY_ANNOT}
    sc = layout.scale
    lfac = 1.0 / sc if sc > 1e-9 else 1.0

    if "front" in by_key:
        fv = by_key["front"]
        x0, y0, x1, y1 = fv.sheet_bounds()
        if x1 - x0 > 1.0:
            d1 = msp.add_linear_dim(
                base=(0.5 * (x0 + x1), y1 + 9.0),
                p1=(x0, y1),
                p2=(x1, y1),
                angle=0.0,
                override={"dimtxt": 3.5, "dimasz": 2.8, "dimlfac": lfac, "dimdec": 1},
                dxfattribs=dim_att,
            )
            d1.render()
        if y1 - y0 > 1.0:
            d2 = msp.add_linear_dim(
                base=(x0 - 9.0, 0.5 * (y0 + y1)),
                p1=(x0, y0),
                p2=(x0, y1),
                angle=90.0,
                override={"dimtxt": 3.5, "dimasz": 2.8, "dimlfac": lfac, "dimdec": 1},
                dxfattribs=dim_att,
            )
            d2.render()

    if "top" in by_key:
        tv = by_key["top"]
        x0, y0, x1, y1 = tv.sheet_bounds()
        if y1 - y0 > 1.0:
            d3 = msp.add_linear_dim(
                base=(x0 - 9.0, 0.5 * (y0 + y1)),
                p1=(x0, y0),
                p2=(x0, y1),
                angle=90.0,
                override={"dimtxt": 3.5, "dimasz": 2.8, "dimlfac": lfac, "dimdec": 1},
                dxfattribs=dim_att,
            )
            d3.render()


# ----------------------------------------------------------------------
# GB/T 14689 标准图框 + GB/T 10609.1 标题栏 + 第一角/第三角投影识别符号
# ----------------------------------------------------------------------
def _draw_projection_symbol(msp, cx: float, cy: float, projection: str) -> None:
    """绘制 ISO / GB 标准第一角或第三角投影识别符号（圆台 + 同心圆）。"""
    thin = {"layer": LY_FRAME, "lineweight": 25}
    center_att = {"layer": LY_CENTER, "lineweight": 18}
    r_small, r_big = 1.8, 3.4
    trap_len = 7.0

    if projection == "first":
        # 第一角画法：左为圆台侧视（左大右小），右为同心圆左视图
        tx0, tx1 = cx - 8.5, cx - 1.5
        ccx = cx + 4.8
        msp.add_lwpolyline(
            [(tx0, cy - r_big), (tx1, cy - r_small), (tx1, cy + r_small), (tx0, cy + r_big)],
            close=True,
            dxfattribs=thin,
        )
    else:
        # 第三角画法：左为同心圆，右为圆台侧视（左小右大）
        ccx = cx - 4.8
        tx0, tx1 = cx + 1.5, cx + 8.5
        msp.add_lwpolyline(
            [(tx0, cy - r_small), (tx1, cy - r_big), (tx1, cy + r_big), (tx0, cy + r_small)],
            close=True,
            dxfattribs=thin,
        )

    msp.add_circle((ccx, cy), r_small, dxfattribs=thin)
    msp.add_circle((ccx, cy), r_big, dxfattribs=thin)
    msp.add_line((cx - 10.5, cy), (cx + 10.5, cy), dxfattribs=center_att)
    msp.add_line((ccx, cy - 4.8), (ccx, cy + 4.8), dxfattribs=center_att)


def _emit_frame_and_title_block(msp, layout: SheetLayout) -> None:
    if layout.paper_name == "NONE":
        return
    W, H = layout.width, layout.height
    ml, mo = layout.margin_left, layout.margin_other

    # 外图框细实线 (0.25mm) 与内图框粗实线 (0.50mm)
    msp.add_lwpolyline(
        [(0, 0), (W, 0), (W, H), (0, H)],
        close=True,
        dxfattribs={"layer": LY_FRAME, "lineweight": 25},
    )
    ix0, iy0, ix1, iy1 = ml, mo, W - mo, H - mo
    msp.add_lwpolyline(
        [(ix0, iy0), (ix1, iy0), (ix1, iy1), (ix0, iy1)],
        close=True,
        dxfattribs={"layer": LY_FRAME, "lineweight": 50},
    )

    # 右下角标准紧凑机械标题栏 (宽 160mm × 高 32mm，适配 A4 横装~A0)
    tb_w = min(160.0, (ix1 - ix0) - 6.0)
    tb_h = 32.0
    tx0, ty0 = ix1 - tb_w, iy0
    tx1, ty1 = ix1, iy0 + tb_h

    msp.add_lwpolyline(
        [(tx0, ty0), (tx1, ty0), (tx1, ty1), (tx0, ty1)],
        close=True,
        dxfattribs={"layer": LY_FRAME, "lineweight": 50},
    )
    thin = {"layer": LY_FRAME, "lineweight": 25}
    # 水平分隔线：四行 每行 8mm
    for r in (1, 2, 3):
        yy = ty0 + r * 8.0
        if r == 2:
            # 右侧图名大格跨两行
            msp.add_line((tx0, yy), (tx0 + 82.0, yy), dxfattribs=thin)
        else:
            msp.add_line((tx0, yy), (tx1, yy), dxfattribs=thin)

    # 竖向分隔线
    msp.add_line((tx0 + 28.0, ty0), (tx0 + 28.0, ty1), dxfattribs=thin)
    msp.add_line((tx0 + 82.0, ty0), (tx0 + 82.0, ty1), dxfattribs=thin)
    msp.add_line((tx0 + 118.0, ty0), (tx0 + 118.0, ty0 + 8.0), dxfattribs=thin)

    tb = layout.title_block
    part_name = tb.get("part_name", "机械零件工程图")
    drawing_no = tb.get("drawing_no", "CAD-2D-001")
    material = tb.get("material", "45钢")
    company = tb.get("company", "机械制图自动转换系统")
    designer = tb.get("designer", "AutoCAD-Gen")
    scale_str = format_scale_ratio(layout.scale)
    proj_name = "第一角画法 (GB)" if layout.projection == "first" else "第三角画法 (ISO)"
    today_str = date.today().isoformat()

    def put_text(txt: str, x: float, y: float, h: float = 3.2) -> None:
        msp.add_text(
            txt,
            dxfattribs={"layer": LY_FRAME, "style": "GB_STYLE", "height": h},
        ).set_placement((x, y), align=TextEntityAlignment.MIDDLE_CENTER)

    # 左侧栏标签与内容
    put_text("设计", tx0 + 14.0, ty0 + 28.0, 2.8)
    put_text(designer, tx0 + 55.0, ty0 + 28.0, 2.8)

    put_text("日期", tx0 + 14.0, ty0 + 20.0, 2.8)
    put_text(today_str, tx0 + 55.0, ty0 + 20.0, 2.6)

    put_text("材料", tx0 + 14.0, ty0 + 12.0, 2.8)
    put_text(material, tx0 + 55.0, ty0 + 12.0, 2.8)

    put_text(f"比例 {scale_str}", tx0 + 14.0, ty0 + 4.0, 2.5)
    # 投影识别符号绘制在 (tx0+28..tx0+82, ty0..ty0+8) 格内
    _draw_projection_symbol(msp, tx0 + 44.0, ty0 + 4.0, layout.projection)
    put_text(proj_name.split()[0], tx0 + 69.0, ty0 + 4.0, 2.3)

    # 右侧大栏：单位名称、零件图名、图号、图幅
    put_text(company, 0.5 * (tx0 + 82.0 + tx1), ty0 + 28.0, 3.0)
    put_text(part_name, 0.5 * (tx0 + 82.0 + tx1), ty0 + 16.0, 4.5)
    put_text(drawing_no, 0.5 * (tx0 + 82.0 + tx0 + 118.0), ty0 + 4.0, 2.7)
    put_text(f"图幅 {layout.paper_name}", 0.5 * (tx0 + 118.0 + tx1), ty0 + 4.0, 2.7)


# ----------------------------------------------------------------------
# 主导出函数：DXF + 原生 DWG 自动转换
# ----------------------------------------------------------------------
def find_autocad_core_console() -> Optional[str]:
    """探测本机安装的 Autodesk AutoCAD accoreconsole.exe（无界面高速内核）。"""
    patterns = [
        r"C:\Program Files\Autodesk\AutoCAD *\accoreconsole.exe",
        r"D:\Program Files\Autodesk\AutoCAD *\accoreconsole.exe",
    ]
    candidates: List[str] = []
    for pat in patterns:
        candidates.extend(glob.glob(pat))
    if candidates:
        candidates.sort(reverse=True)  # 优先取最新版本
        return candidates[0]
    return shutil.which("accoreconsole.exe")


def find_oda_converter() -> Optional[str]:
    patterns = [
        r"C:\Program Files\ODA\ODAFileConverter*\ODAFileConverter.exe",
        r"C:\Program Files (x86)\ODA\ODAFileConverter*\ODAFileConverter.exe",
    ]
    for pat in patterns:
        hits = glob.glob(pat)
        if hits:
            return sorted(hits, reverse=True)[0]
    return shutil.which("ODAFileConverter.exe")


def convert_dxf_to_dwg(dxf_path: str, dwg_path: str) -> str:
    """将 DXF 转换为原生 AutoCAD DWG 文件：
    1. 优先调用本机安装的 Autodesk AutoCAD `accoreconsole.exe`
    2. 其次尝试 ODA File Converter
    """
    os.makedirs(os.path.dirname(os.path.abspath(dwg_path)) or ".", exist_ok=True)
    accore = find_autocad_core_console()
    if accore:
        # 使用纯英文临时目录规避 AutoCAD 脚本路径空格与编码转义问题
        with tempfile.TemporaryDirectory(prefix="cad2dwg_") as tmpdir:
            tmp_in = os.path.join(tmpdir, "input.dxf")
            tmp_out = os.path.join(tmpdir, "output.dwg")
            tmp_scr = os.path.join(tmpdir, "convert.scr")
            shutil.copy2(dxf_path, tmp_in)
            out_posix = tmp_out.replace("\\", "/")
            scr_content = f'(command "_.SAVEAS" "2018" "{out_posix}")\n_.QUIT\n'
            with open(tmp_scr, "w", encoding="ascii", newline="\r\n") as f:
                f.write(scr_content)

            cmd = [accore, "/i", tmp_in, "/s", tmp_scr]
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=90,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 100:
                shutil.copy2(tmp_out, dwg_path)
                return f"AutoCAD Core Console ({os.path.basename(os.path.dirname(accore))})"
            out_txt = proc.stdout.decode("utf-16le", errors="ignore") or proc.stdout.decode("utf-8", errors="ignore")
            raise RuntimeError(f"AutoCAD accoreconsole 转换未生成 DWG: {out_txt[-400:]}")

    oda = find_oda_converter()
    if oda:
        with tempfile.TemporaryDirectory(prefix="oda2dwg_") as tmp_in_dir, \
                tempfile.TemporaryDirectory(prefix="oda_out_") as tmp_out_dir:
            shutil.copy2(dxf_path, os.path.join(tmp_in_dir, "part.dxf"))
            subprocess.run(
                [oda, tmp_in_dir, tmp_out_dir, "ACAD2018", "DWG", "0", "1", "part.dxf"],
                check=True,
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            gen_dwg = os.path.join(tmp_out_dir, "part.dwg")
            if os.path.isfile(gen_dwg):
                shutil.copy2(gen_dwg, dwg_path)
                return "ODA File Converter"

    raise RuntimeError(
        "未检测到 AutoCAD (accoreconsole.exe) 或 ODA File Converter，已生成 AutoCAD 原生支持的 .dxf 文件。"
    )


def export_drawing(layout: SheetLayout, output_path: str) -> Dict[str, str]:
    """将排版完成的工程图导出为 .dxf 或 .dwg（导出 .dwg 时同时保留同名 .dxf 便于互操作）。"""
    doc = _setup_dxf_document(layout)
    msp = doc.modelspace()

    # ANSI31 默认行距约 3.175mm，根据图幅调整剖面线疏密
    hatch_scale = 0.85 if layout.width <= 320 else (1.15 if layout.width <= 450 else 1.5)

    for pv in layout.placed_views:
        v = pv.view
        sx, ox, oy = pv.scale, pv.ox, pv.oy

        # 1. 剖面线填充（含内孔孤岛）
        for hr in v.hatch_regions:
            _emit_hatch_region(msp, hr, sx, ox, oy, hatch_scale=hatch_scale)

        # 2. 图元（可见粗实线、不可见细虚线、过渡线）
        for role, prim in v.primitives:
            _emit_primitive(msp, role, prim, sx, ox, oy)

        # 3. 中心十字线与对称轴线（细点画线）
        _emit_centerlines(msp, v.center_marks, v.axis_lines, sx, ox, oy)

        # 4. 剖切符号 (A-A) 与向视图投射箭头
        for co in v.callouts:
            _emit_section_callout(msp, co, sx, ox, oy)
        for va in v.view_arrows:
            _emit_direction_arrow(msp, va, sx, ox, oy)

        # 5. 视图名称标注（剖视图、自定义视图、轴测图自动标注于正下方或正上方）
        if v.show_title and v.title:
            bx0, by0, bx1, _ = pv.sheet_bounds()
            msp.add_text(
                v.title,
                dxfattribs={"layer": LY_ANNOT, "style": "GB_STYLE", "height": 4.2},
            ).set_placement((0.5 * (bx0 + bx1), by0 - 6.0), align=TextEntityAlignment.MIDDLE_CENTER)

    if layout.overall_dimensions:
        _emit_overall_dimensions(msp, layout)

    _emit_frame_and_title_block(msp, layout)

    abs_out = os.path.abspath(output_path)
    os.makedirs(os.path.dirname(abs_out) or ".", exist_ok=True)
    ext = os.path.splitext(abs_out)[1].lower()

    info: Dict[str, str] = {}
    if ext == ".dwg":
        dxf_companion = os.path.splitext(abs_out)[0] + ".dxf"
        doc.saveas(dxf_companion)
        info["dxf"] = dxf_companion
        backend = convert_dxf_to_dwg(dxf_companion, abs_out)
        info["dwg"] = abs_out
        info["dwg_backend"] = backend
    else:
        if ext != ".dxf":
            abs_out = abs_out + ".dxf"
        doc.saveas(abs_out)
        info["dxf"] = abs_out
    return info
