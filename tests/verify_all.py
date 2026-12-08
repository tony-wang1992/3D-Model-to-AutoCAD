"""端到端自动化验证脚本：
验证正交四视图对齐原则（长对正/高平齐/宽相等）、第一角/第三角布局、全局与单视图虚线控制、
全剖/半剖/阶梯剖/斜剖与圆环内孔孤岛剖面线、DXF 图层实体完整性、原生 AutoCAD DWG 导出与 GUI 初始化。
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ezdxf

from cad_proj import (
    build_all_views_and_layout,
    convert_3d_to_2d,
    find_autocad_core_console,
    load_3d_model,
    load_config_file,
    save_sheet_preview,
)
from cad_proj.entities import LAYER_HIDDEN, LAYER_VISIBLE
import main as cli_main


def test_orthographic_alignment_and_hidden_controls():
    print("[1/5] 验证主/俯/左/右视图正交投影对齐原则与单视图虚线开关...")
    bracket_path = os.path.join(ROOT, "samples", "slotted_bracket.step")
    cfg = {
        "input": bracket_path,
        "projection": "first",
        "views": ["front", "top", "left", "right"],
        "hidden_lines": True,
        "hidden_per_view": {"right": False},
        "custom_views": [
            {"name": "B", "azimuth_deg": -38.0, "elevation_deg": 22.0, "hidden": True, "mark_arrow_on": "front", "label": "B向斜视图"},
            {"name": "ISO", "dir": "iso", "hidden": False, "label": "正等轴测图"},
        ],
        "overall_dimensions": True,
        "title_block": {"part_name": "非对称底槽立板支座", "drawing_no": "ZT-01"},
    }
    layout = build_all_views_and_layout(cfg)
    by_key = {pv.view.key: pv for pv in layout.placed_views}

    fv, tv, lv, rv = by_key["front"], by_key["top"], by_key["left"], by_key["right"]
    fx0, fy0, fx1, fy1 = fv.sheet_bounds()
    tx0, ty0, tx1, ty1 = tv.sheet_bounds()
    lx0, ly0, lx1, ly1 = lv.sheet_bounds()
    rx0, ry0, rx1, ry1 = rv.sheet_bounds()

    # 1. 长对正 (Front 与 Top 的 X 坐标范围严格一致)
    assert abs(fx0 - tx0) < 1e-3 and abs(fx1 - tx1) < 1e-3, f"长对正偏差: Front=({fx0},{fx1}), Top=({tx0},{tx1})"
    # 2. 高平齐 (Front、Left、Right 的 Y 坐标范围严格一致)
    assert abs(fy0 - ly0) < 1e-3 and abs(fy1 - ly1) < 1e-3, f"主左高平齐偏差: Front=({fy0},{fy1}), Left=({ly0},{ly1})"
    assert abs(fy0 - ry0) < 1e-3 and abs(fy1 - ry1) < 1e-3, f"主右高平齐偏差: Front=({fy0},{fy1}), Right=({ry0},{ry1})"
    # 3. 宽相等 (Top 的高度 == Left 的宽度 == Right 的宽度)
    w_top = ty1 - ty0
    w_left = lx1 - lx0
    w_right = rx1 - rx0
    assert abs(w_top - w_left) < 1e-3 and abs(w_top - w_right) < 1e-3, f"宽相等偏差: {w_top}, {w_left}, {w_right}"

    # 4. 第一角投影方位验证：左视图在主视图右侧，右视图在主视图左侧，俯视图在主视图下方
    assert lx0 > fx1, "第一角画法中左视图应位于主视图右侧"
    assert rx1 < fx0, "第一角画法中右视图应位于主视图左侧"
    assert ty1 < fy0, "第一角画法中俯视图应位于主视图下方"

    # 5. 单视图虚线控制验证：front/top/left/B 含虚线，right/ISO 不含虚线
    count_hid = lambda k: sum(1 for role, _ in by_key[k].view.primitives if role == LAYER_HIDDEN)
    assert count_hid("front") > 0 and count_hid("top") > 0 and count_hid("left") > 0, "开启虚线的视图应包含内部构造虚线"
    assert count_hid("right") == 0, "单独关闭虚线的右视图不应包含虚线"
    assert count_hid("ISO") == 0, "关闭虚线的正等轴测图不应包含虚线"
    assert count_hid("B") > 0, "开启虚线的自定义B向斜视图应包含虚线"

    # 6. 第三角投影验证
    cfg_third = dict(cfg, projection="third")
    layout_third = build_all_views_and_layout(cfg_third)
    bk3 = {pv.view.key: pv for pv in layout_third.placed_views}
    assert bk3["left"].sheet_bounds()[2] < bk3["front"].sheet_bounds()[0], "第三角画法左视图应在左侧"
    assert bk3["right"].sheet_bounds()[0] > bk3["front"].sheet_bounds()[2], "第三角画法右视图应在右侧"
    assert bk3["top"].sheet_bounds()[1] > bk3["front"].sheet_bounds()[3], "第三角画法俯视图应在上方"

    # 7. 全局关闭虚线验证 & 默认立体视图自动输出验证
    cfg_no_hid = {
        "input": bracket_path,
        "views": ["front", "top", "left"],
        "hidden_lines": False,
    }
    layout_nh = build_all_views_and_layout(cfg_no_hid)
    has_default_iso = any("立体" in pv.view.title or "轴测" in pv.view.title for pv in layout_nh.placed_views)
    assert has_default_iso, "未指定 custom_views 时应默认自动包含立体视图（正等轴测图）！"
    total_hid = sum(
        1 for pv in layout_nh.placed_views for role, _ in pv.view.primitives if role == LAYER_HIDDEN
    )
    assert total_hid == 0, f"全局关闭虚线后仍残留 {total_hid} 条虚线"
    print("  -> 正交投影对齐（长对正/高平齐/宽相等）、默认立体视图、第一/三角画法及虚线测试全部通过！")


def test_sections_and_island_hatching():
    print("[2/5] 验证全剖、半剖、阶梯剖、斜剖及圆环内孔孤岛剖面线避让...")
    housing_path = os.path.join(ROOT, "samples", "flange_housing.step")

    # 1. 横向水平全剖圆筒段 (Z 偏移 +15mm 切过 Ø62 外圆与 Ø42 内沉孔圆环)，检验外环+内孔孤岛！
    cfg_ring = {
        "input": housing_path,
        "views": ["front"],
        "sections": [
            {
                "name": "C",
                "mode": "full",
                "normal": [0.0, 0.0, -1.0],
                "origin": [0.0, 0.0, 44.0],
                "offset": 0.0,
                "mark_on": "front",
                "hidden": False,
            },
            {
                "name": "D",
                "mode": "full",
                "normal": [0.7071, 0.7071, 0.0],
                "offset": 0.0,
                "mark_on": "none",
                "hidden": True,
                "label": "D-D (45°斜剖含虚线)",
            },
        ],
    }
    lay_ring = build_all_views_and_layout(cfg_ring)
    sec_c = [pv.view for pv in lay_ring.placed_views if pv.view.title == "C-C"][0]
    assert len(sec_c.hatch_regions) >= 1, "圆环横剖面应提取到剖面填充区域"
    total_holes = sum(len(hr.holes) for hr in sec_c.hatch_regions)
    assert total_holes >= 1, "圆环横剖面必须识别出中心内孔孤岛，防止孔内误画剖面线！"

    sec_d = [pv.view for pv in lay_ring.placed_views if "D-D" in pv.view.title][0]
    assert len(sec_d.hatch_regions) >= 2, "45°斜剖轴承座应切出左右两侧壁断面"
    assert sum(1 for r, _ in sec_d.primitives if r == LAYER_HIDDEN) > 0, "显式开启虚线的斜剖视图应输出后方虚线"

    # 2. 使用 example_config.json 测试“半剖主视图 + 阶梯剖视图”
    ex_cfg = load_config_file(os.path.join(ROOT, "examples", "example_config.json"))
    ex_cfg["input"] = housing_path
    out_dxf = os.path.join(ROOT, "output", "flange_housing_full_sheet.dxf")
    out_png_light = os.path.join(ROOT, "output", "flange_housing_light.png")
    out_png_dark = os.path.join(ROOT, "output", "flange_housing_dark.png")
    ex_cfg["output"] = out_dxf

    info = convert_3d_to_2d(ex_cfg, preview_path=out_png_light, dark_preview=False)
    lay_ex = build_all_views_and_layout(ex_cfg)
    save_sheet_preview(lay_ex, out_png_dark, dark_cad_theme=True)

    # 校验生成的 DXF 实体与图层
    doc = ezdxf.readfile(out_dxf)
    msp = doc.modelspace()
    hatches = list(msp.query("HATCH"))
    circles = list(msp.query("CIRCLE"))
    arcs = list(msp.query("ARC"))
    ellipses = list(msp.query("ELLIPSE"))
    dims = list(msp.query("DIMENSION"))
    assert len(hatches) >= 4, f"半剖+阶梯剖应包含至少 4 个 HATCH 断面区域，实际 {len(hatches)}"
    assert len(circles) >= 8, f"精确 B-Rep HLR 应将完整圆孔合并输出为原生 AutoCAD CIRCLE，实际 {len(circles)}"
    assert len(ellipses) > 0, "正等轴测图圆孔投影应输出原生 AutoCAD ELLIPSE"
    assert len(dims) >= 3, "开启总体尺寸后应包含原生 AutoCAD DIMENSION 实体"
    print(f"  -> 剖视图与 DXF 实体校验通过: HATCH={len(hatches)}, CIRCLE={len(circles)}, ARC={len(arcs)}, ELLIPSE={len(ellipses)}, DIM={len(dims)}")


def test_cli_and_native_dwg_export():
    print("[3/5] 验证 CLI 命令行调用及原生 AutoCAD DWG 导出...")
    bracket_path = os.path.join(ROOT, "samples", "slotted_bracket.step")
    ac = find_autocad_core_console()
    out_target = os.path.join(ROOT, "output", "slotted_bracket_4views.dwg" if ac else "slotted_bracket_4views.dxf")
    out_png = os.path.join(ROOT, "output", "slotted_bracket_4views.png")

    rc = cli_main.main([
        bracket_path,
        "-o", out_target,
        "--preview", out_png,
        "--views", "front", "top", "left", "right",
        "--view-hidden", "right=off",
        "--custom", "B:az=-38,el=24:hidden=on:mark=front:label=B向斜视图",
        "--iso",
        "--overall-dims",
        "--part-name", "非对称底槽支座",
        "--drawing-no", "JX-2026-02",
    ])
    assert rc == 0, f"CLI 返回码异常: {rc}"
    assert os.path.isfile(out_target) and os.path.getsize(out_target) > 1000
    if out_target.endswith(".dwg"):
        with open(out_target, "rb") as f:
            magic = f.read(6).decode("ascii", errors="ignore")
        assert magic.startswith("AC10"), f"生成的 DWG 文件头签名异常: {magic!r}"
        print(f"  -> 原生 Autodesk AutoCAD DWG 导出成功！文件签名: {magic}, 大小: {os.path.getsize(out_target)} 字节")


def test_stl_mesh_support():
    print("[4/5] 验证 STL 三角网格 3D 模型兼容转换...")
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.StlAPI import StlAPI_Writer

    bracket_shape = load_3d_model(os.path.join(ROOT, "samples", "slotted_bracket.step"), unify=False)
    BRepMesh_IncrementalMesh(bracket_shape, 0.2, False, 0.3, True)
    stl_path = os.path.join(ROOT, "output", "test_part.stl")
    StlAPI_Writer().Write(bracket_shape, stl_path)
    out_stl_dxf = os.path.join(ROOT, "output", "test_part_from_stl.dxf")
    info = convert_3d_to_2d({
        "input": stl_path,
        "output": out_stl_dxf,
        "views": ["front", "top"],
        "hlr_mode": "poly",
    })
    assert os.path.isfile(info["dxf"])
    print("  -> STL 模型读取与消隐导出通过！")


def test_gui_smoke():
    print("[5/5] 验证桌面 GUI 界面组件构建与模型交互回调...")
    import tkinter as tk
    from gui import CAD3DTo2DApp

    root = tk.Tk()
    root.withdraw()
    app = CAD3DTo2DApp(root)
    sample_path = os.path.join(ROOT, "samples", "flange_housing.step")
    app._load_model_file(sample_path, auto_preview=False)
    cfg = app.collect_config()
    lay = build_all_views_and_layout(cfg, preloaded_shape=app.loaded_shape)
    app._on_layout_ready(lay)
    root.update_idletasks()
    root.destroy()
    print("  -> GUI 无异常通过！")


if __name__ == "__main__":
    test_orthographic_alignment_and_hidden_controls()
    test_sections_and_island_hatching()
    test_cli_and_native_dwg_export()
    test_stl_mesh_support()
    test_gui_smoke()
    print("\n🎉 全部 5 组核心工程测试 100% 通过！")
