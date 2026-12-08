"""3D 数模转 AutoCAD 2D 机械工程图核心包。"""
from .dxf_exporter import (
    convert_dxf_to_dwg,
    export_drawing,
    find_autocad_core_console,
    find_oda_converter,
)
from .layout import (
    DEFAULT_CONFIG,
    SheetLayout,
    build_all_views_and_layout,
    format_scale_ratio,
    load_config_file,
    merge_config,
)
from .occ_engine import get_bounding_box, load_3d_model, sample_wireframe_3d
from .renderer import render_3d_wireframe_preview, render_sheet_to_axes, save_sheet_preview
from .win_dnd import enable_file_drop


def convert_3d_to_2d(cfg: dict, preview_path: str | None = None, dark_preview: bool = False) -> dict:
    """一站式执行 3D 数模 → 机械制图多视图/剖视图排版 → 导出 DXF/DWG（及可选预览图）。"""
    merged = merge_config(cfg)
    if not merged.get("input"):
        raise ValueError("未指定输入 3D 模型路径 (input)")
    out_path = merged.get("output")
    if not out_path:
        import os
        base = os.path.splitext(merged["input"])[0]
        out_path = base + "_2d.dxf"
        merged["output"] = out_path

    layout = build_all_views_and_layout(merged)
    export_info = export_drawing(layout, out_path)
    if preview_path:
        save_sheet_preview(layout, preview_path, dark_cad_theme=dark_preview)
        export_info["preview"] = preview_path
    export_info["paper"] = layout.paper_name
    export_info["scale"] = format_scale_ratio(layout.scale)
    export_info["view_count"] = str(len(layout.placed_views))
    return export_info


__all__ = [
    "DEFAULT_CONFIG",
    "SheetLayout",
    "build_all_views_and_layout",
    "convert_3d_to_2d",
    "convert_dxf_to_dwg",
    "export_drawing",
    "find_autocad_core_console",
    "find_oda_converter",
    "format_scale_ratio",
    "get_bounding_box",
    "load_3d_model",
    "load_config_file",
    "merge_config",
    "render_3d_wireframe_preview",
    "render_sheet_to_axes",
    "save_sheet_preview",
    "sample_wireframe_3d",
]
