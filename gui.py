"""3D 数模转 AutoCAD 2D 机械工程图 —— 交互式桌面 GUI 程序。

功能亮点:
- 支持直接将 Windows 资源管理器中的 STEP / STP / IGES / BREP / STL / JSON 文件拖入窗口打开（或拖到 EXE 图标上打开）
- 默认自动输出立体视图（正等轴测图/二等轴测图），并支持独立切换立体图视角与虚线显隐
- 遵循 GB/T 机械制图标准：第一角画法(默认)/第三角画法，主/俯/左/右/仰/后视图严格对齐
- 剖视图位置支持在 2D 视图上直接用鼠标左键可视化点选与拖动设置：
    * 全剖 / 半剖：直接拖动剖切线平移位置，自动磁吸孔圆心与对称中心
    * 阶梯剖：分段拖动第 1 阶平面、第 2 阶平面及中间阶梯转折线
    * 斜剖：拖动两端圆形手柄实时旋转剖切角度
    * 3D 视图同步配备剖切面实时拖动滑块
- 画布支持鼠标左键/中键/右键拖曳平移图纸、滚轮光标定点缩放，以及单视图自由拖曳移动排版
- 一键导出 AutoCAD DXF 及原生 DWG（自动调用本机 AutoCAD Core Console 或 ODA）
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
import matplotlib.patches as mpatches

from cad_proj import (
    SheetLayout,
    build_all_views_and_layout,
    enable_file_drop,
    export_drawing,
    find_autocad_core_console,
    find_oda_converter,
    format_scale_ratio,
    get_bounding_box,
    load_3d_model,
    merge_config,
    render_3d_wireframe_preview,
    render_sheet_to_axes,
    save_sheet_preview,
    sample_wireframe_3d,
)
from cad_proj.layout import PlacedView
from cad_proj import math3d as m3
from cad_proj.math3d import ModelFrame, Vec2, Vec3


def _get_app_dir() -> str:
    """返回可执行文件所在目录（打包后）或源码根目录（开发态）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _find_bundled_resource(*rel_parts: str) -> str:
    """依次在 EXE 同级目录、PyInstaller _MEIPASS 内置资源目录、源码目录中查找资源文件。"""
    candidates = [_get_app_dir()]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(meipass)
    candidates.append(os.path.dirname(os.path.abspath(__file__)))
    for base in candidates:
        p = os.path.join(base, *rel_parts)
        if os.path.exists(p):
            return p
    return os.path.join(_get_app_dir(), *rel_parts)


STD_VIEW_ITEMS = [
    ("front",  "主视图 (Front)"),
    ("top",    "俯视图 (Top)"),
    ("left",   "左视图 (Left)"),
    ("right",  "右视图 (Right)"),
    ("bottom", "仰视图 (Bottom)"),
    ("rear",   "后视图 (Rear)"),
]

ISO_PRESET_ITEMS = [
    ("iso",      "iso (右前上正等轴测)"),
    ("iso_fl",   "iso_fl (左前上正等轴测)"),
    ("iso_br",   "iso_br (右后上正等轴测)"),
    ("iso_bl",   "iso_bl (左后上正等轴测)"),
    ("dimetric", "dimetric (二等轴测图)"),
]

HIDDEN_CHOICES = ["跟随全局", "开启虚线", "关闭虚线"]


def _choice_to_bool(choice: str) -> Optional[bool]:
    if choice == "开启虚线":
        return True
    if choice == "关闭虚线":
        return False
    return None


def _bool_to_choice(val: Optional[bool]) -> str:
    if val is True:
        return "开启虚线"
    if val is False:
        return "关闭虚线"
    return "跟随全局"


def _dist_point_to_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    proj_x, proj_y = x1 + t * dx, y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)


class CAD3DTo2DApp:
    def __init__(self, root: tk.Tk, startup_file: Optional[str] = None):
        self.root = root
        self.root.title("3D 数模转 AutoCAD 2D 机械工程图系统 (支持文件拖入 · 鼠标拖动剖切线 · 默认立体图)")
        self.root.geometry("1500x920")
        self.root.minsize(1200, 760)

        self.project_dir = _get_app_dir()
        self.current_model_path: str = ""
        self.loaded_shape = None
        self.wireframe_3d = []
        self.model_bbox: Tuple[Vec3, Vec3] = ((-50.0, -50.0, 0.0), (50.0, 50.0, 50.0))
        self.current_layout: Optional[SheetLayout] = None

        self.custom_views_data: List[Dict[str, Any]] = []
        self.sections_data: List[Dict[str, Any]] = []
        self.view_offsets: Dict[str, List[float]] = {}
        self.active_section_idx: int = 0

        # 画布鼠标交互状态
        # mode: "pan_or_sec" (默认漫游+直接拖动剖切线) | "pick_section" (可视化点选/拖动剖切位置) | "move_view" (拖曳移动视图排版)
        self.var_canvas_mode = tk.StringVar(value="pan_or_sec")
        self.var_snap_centers = tk.BooleanVar(value=True)
        self._pan_start_px: Optional[Tuple[float, float, Tuple[float, float], Tuple[float, float]]] = None
        self._sec_drag_state: Optional[Dict[str, Any]] = None
        self._view_drag_state: Optional[Dict[str, Any]] = None
        self._overlay_artists: list = []
        self._section_handles_meta: List[Dict[str, Any]] = []
        self._busy = False
        self._suppress_slider_cb = False

        ico_path = _find_bundled_resource("assets", "app_icon.ico")
        if os.path.isfile(ico_path):
            try:
                self.root.iconbitmap(ico_path)
            except Exception:
                pass

        self._setup_styles()
        self._build_ui()
        self._detect_dwg_backend_badge()

        # 启用 Windows 原生文件拖放 (支持任意区域拖入 3D 数模或 JSON 配置)
        self.dnd_enabled = enable_file_drop(self.root, self._on_files_dropped)

        # 启动加载文件（命令行拖到 EXE 图标传入的文件优先，否则自动载入内置样件）
        init_target = startup_file if (startup_file and os.path.isfile(startup_file)) else _find_bundled_resource("samples", "slotted_bracket.step")
        if init_target and os.path.isfile(init_target):
            self.root.after(150, lambda p=init_target: self._handle_incoming_file(p, auto_preview=True))

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Header.TLabel", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Accent.TButton", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Status.TLabel", font=("Microsoft YaHei UI", 9))

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        top_bar = ttk.Frame(self.root, padding=(10, 6))
        top_bar.pack(side=tk.TOP, fill=tk.X)

        ttk.Button(top_bar, text="📂 打开/拖入 3D 数模...", command=self._on_open_model).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(top_bar, text="📦 样件1: 法兰轴承座", command=lambda: self._load_sample("flange_housing")).pack(side=tk.LEFT, padx=2)
        ttk.Button(top_bar, text="📦 样件2: 非对称支座", command=lambda: self._load_sample("slotted_bracket")).pack(side=tk.LEFT, padx=2)

        ttk.Separator(top_bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=7)

        self.btn_generate = ttk.Button(
            top_bar, text="⚡ 生成 / 刷新 2D 工程图", style="Accent.TButton", command=lambda: self.refresh_2d_preview(preserve_zoom=False)
        )
        self.btn_generate.pack(side=tk.LEFT, padx=3)

        ttk.Button(top_bar, text="💾 导出 AutoCAD DXF", command=lambda: self._on_export("dxf")).pack(side=tk.LEFT, padx=3)
        ttk.Button(top_bar, text="📐 导出原生 DWG", command=lambda: self._on_export("dwg")).pack(side=tk.LEFT, padx=3)
        ttk.Button(top_bar, text="🖼️ 导出高清图/PDF", command=self._on_export_image).pack(side=tk.LEFT, padx=3)

        ttk.Separator(top_bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=7)
        ttk.Button(top_bar, text="📄 导入配置", command=self._on_import_json).pack(side=tk.LEFT, padx=2)
        ttk.Button(top_bar, text="💾 保存配置", command=self._on_export_json).pack(side=tk.LEFT, padx=2)

        self.var_dark_theme = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            top_bar,
            text="深色 AutoCAD 预览风格",
            variable=self.var_dark_theme,
            command=lambda: self._redraw_existing_layout(preserve_zoom=True),
        ).pack(side=tk.RIGHT, padx=6)

        # 主分割窗口
        paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        paned.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(0, 4))

        left_frame = ttk.Frame(paned, width=480)
        right_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=0)
        paned.add(right_frame, weight=1)

        self._build_left_tabs(left_frame)
        self._build_right_canvases(right_frame)

        # 底部状态栏
        status_bar = ttk.Frame(self.root, padding=(10, 4))
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)
        self.var_status = tk.StringVar(
            value="就绪：支持直接将 STEP/IGES/BREP/STL 数模文件从文件夹拖入本窗口打开！"
        )
        ttk.Label(status_bar, textvariable=self.var_status, style="Status.TLabel").pack(side=tk.LEFT)
        self.var_dwg_badge = tk.StringVar(value="")
        ttk.Label(status_bar, textvariable=self.var_dwg_badge, foreground="#1677FF").pack(side=tk.RIGHT)

    def _build_left_tabs(self, parent: ttk.Frame) -> None:
        file_box = ttk.LabelFrame(parent, text="当前 3D 数模 (支持直接将文件拖入窗口任意位置打开)", padding=(8, 4))
        file_box.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(0, 6))
        self.var_model_info = tk.StringVar(value="未加载模型 —— 请拖入 3D 文件或点击上方样件")
        ttk.Label(file_box, textvariable=self.var_model_info, wraplength=440, foreground="#0958D9").pack(anchor=tk.W)

        self.left_nb = ttk.Notebook(parent)
        self.left_nb.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=4)

        tab_std = ttk.Frame(self.left_nb, padding=8)
        tab_sec = ttk.Frame(self.left_nb, padding=8)
        tab_cus = ttk.Frame(self.left_nb, padding=8)
        tab_sheet = ttk.Frame(self.left_nb, padding=8)

        self.left_nb.add(tab_std, text=" 1. 基本/立体视图与虚线 ")
        self.left_nb.add(tab_sec, text=" 2. 剖视图(鼠标拖动选位) ")
        self.left_nb.add(tab_cus, text=" 3. 自定义视图 ")
        self.left_nb.add(tab_sheet, text=" 4. 图框与基准参数 ")

        self._build_tab_standard(tab_std)
        self._build_tab_sections(tab_sec)
        self._build_tab_custom(tab_cus)
        self._build_tab_sheet(tab_sheet)

    def _build_tab_standard(self, tab: ttk.Frame) -> None:
        # 投影法
        proj_grp = ttk.LabelFrame(tab, text="机械制图投影原则 (长对正 · 高平齐 · 宽相等)", padding=7)
        proj_grp.pack(fill=tk.X, pady=(0, 6))
        self.var_projection = tk.StringVar(value="first")
        ttk.Radiobutton(
            proj_grp, text="第一角投影法 (中国国标 GB/T 默认：左视图在右，俯视图在下)",
            variable=self.var_projection, value="first",
        ).pack(anchor=tk.W, pady=1)
        ttk.Radiobutton(
            proj_grp, text="第三角投影法 (ISO / ASME 美标：左视图在左，俯视图在上)",
            variable=self.var_projection, value="third",
        ).pack(anchor=tk.W, pady=1)

        # 默认立体视图控制（新增核心功能 3）
        iso_grp = ttk.LabelFrame(tab, text="默认立体视图输出 (3D 轴测立体图)", padding=7)
        iso_grp.pack(fill=tk.X, pady=(0, 6))
        iso_r1 = ttk.Frame(iso_grp)
        iso_r1.pack(fill=tk.X, pady=1)
        self.var_include_iso = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            iso_r1, text="输出默认立体视图 (轴测图)", variable=self.var_include_iso
        ).pack(side=tk.LEFT)
        ttk.Label(iso_r1, text="虚线:").pack(side=tk.LEFT, padx=(12, 2))
        self.var_iso_hidden = tk.StringVar(value="关闭虚线")
        ttk.Combobox(iso_r1, textvariable=self.var_iso_hidden, values=HIDDEN_CHOICES, state="readonly", width=10).pack(side=tk.LEFT)

        iso_r2 = ttk.Frame(iso_grp)
        iso_r2.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(iso_r2, text="立体观察方位:").pack(side=tk.LEFT)
        self.var_iso_preset = tk.StringVar(value=ISO_PRESET_ITEMS[0][1])
        ttk.Combobox(
            iso_r2,
            textvariable=self.var_iso_preset,
            values=[label for _, label in ISO_PRESET_ITEMS],
            state="readonly",
            width=26,
        ).pack(side=tk.LEFT, padx=6)

        # 全局虚线控制
        hid_grp = ttk.LabelFrame(tab, text="内部不可见构造线（细虚线）全局开关", padding=7)
        hid_grp.pack(fill=tk.X, pady=(0, 6))
        self.var_global_hidden = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            hid_grp,
            text="全局默认开启细虚线表示内部构造 (暗孔、内槽、阶梯孔等)",
            variable=self.var_global_hidden,
        ).pack(anchor=tk.W)

        # 六基本视图勾选 + 单视图虚线独立覆盖
        views_grp = ttk.LabelFrame(tab, text="正交基本视图选择 & 单视图虚线独立定制", padding=7)
        views_grp.pack(fill=tk.X, pady=(0, 6))

        hdr = ttk.Frame(views_grp)
        hdr.pack(fill=tk.X, pady=(0, 3))
        ttk.Label(hdr, text="勾选输出视图", width=22, font=("Microsoft YaHei UI", 9, "bold")).pack(side=tk.LEFT)
        ttk.Label(hdr, text="该视图内部虚线策略", font=("Microsoft YaHei UI", 9, "bold")).pack(side=tk.LEFT, padx=8)

        self.std_view_vars: Dict[str, tk.BooleanVar] = {}
        self.std_hidden_vars: Dict[str, tk.StringVar] = {}
        defaults_checked = {"front", "top", "left", "right"}

        for vkey, vlabel in STD_VIEW_ITEMS:
            row = ttk.Frame(views_grp)
            row.pack(fill=tk.X, pady=1)
            bv = tk.BooleanVar(value=(vkey in defaults_checked))
            hv = tk.StringVar(value="跟随全局")
            self.std_view_vars[vkey] = bv
            self.std_hidden_vars[vkey] = hv
            ttk.Checkbutton(row, text=vlabel, variable=bv, width=22).pack(side=tk.LEFT)
            ttk.Combobox(row, textvariable=hv, values=HIDDEN_CHOICES, state="readonly", width=14).pack(side=tk.LEFT, padx=8)

        quick_row = ttk.Frame(views_grp)
        quick_row.pack(fill=tk.X, pady=(5, 0))
        ttk.Button(quick_row, text="三视图+立体图", command=lambda: self._set_std_views(["front", "top", "left"], True)).pack(side=tk.LEFT, padx=2)
        ttk.Button(quick_row, text="四视图+立体图", command=lambda: self._set_std_views(["front", "top", "left", "right"], True)).pack(side=tk.LEFT, padx=2)
        ttk.Button(quick_row, text="全六视图+立体图", command=lambda: self._set_std_views([k for k, _ in STD_VIEW_ITEMS], True)).pack(side=tk.LEFT, padx=2)

        # 工程图辅助特征
        feat_grp = ttk.LabelFrame(tab, text="机械图样辅助要素", padding=7)
        feat_grp.pack(fill=tk.X)
        self.var_centerlines = tk.BooleanVar(value=True)
        self.var_tangent = tk.BooleanVar(value=False)
        self.var_label_std = tk.BooleanVar(value=False)
        self.var_overall_dims = tk.BooleanVar(value=False)

        ttk.Checkbutton(feat_grp, text="自动提取孔圆心十字线与回转体轴线 (细点画线)", variable=self.var_centerlines).pack(anchor=tk.W)
        ttk.Checkbutton(feat_grp, text="自动附加长、宽、高总体外廓尺寸标注 (DIMENSION)", variable=self.var_overall_dims).pack(anchor=tk.W)
        ttk.Checkbutton(feat_grp, text="输出圆角/曲面光滑过渡细实线", variable=self.var_tangent).pack(anchor=tk.W)
        ttk.Checkbutton(feat_grp, text="为正交基本视图也强制标注文字名称", variable=self.var_label_std).pack(anchor=tk.W)

    def _build_tab_sections(self, tab: ttk.Frame) -> None:
        # 可视化拖动选取提示卡片
        vis_grp = ttk.LabelFrame(tab, text="🖱️ 鼠标可视化选取与拖动剖切位置 (推荐)", padding=7)
        vis_grp.pack(fill=tk.X, pady=(0, 7))
        ttk.Label(
            vis_grp,
            text="点击下方按钮后，可直接在右侧 2D 视图上【点击或按住鼠标左键拖动橙色剖切线】实时调整剖面位置（自动磁吸孔圆心；拖动两端圆点可旋转斜剖角度）！",
            wraplength=430,
            foreground="#D46B08",
        ).pack(anchor=tk.W, pady=(0, 5))

        vis_btns = ttk.Frame(vis_grp)
        vis_btns.pack(fill=tk.X)
        ttk.Button(
            vis_btns,
            text="✂️ 开启鼠标拖动剖切(俯视切主视)",
            style="Accent.TButton",
            command=lambda: self._start_interactive_section("front", "top"),
        ).pack(side=tk.LEFT, padx=2)
        ttk.Button(
            vis_btns,
            text="✂️ 在主视图竖切(切左视)",
            command=lambda: self._start_interactive_section("left", "front"),
        ).pack(side=tk.LEFT, padx=2)
        ttk.Button(
            vis_btns,
            text="✂️ 自由旋转斜剖",
            command=lambda: self._start_interactive_section("inclined", "top"),
        ).pack(side=tk.LEFT, padx=2)

        # 参数化详细编辑表单
        form = ttk.LabelFrame(tab, text="剖视图详细参数设置 (全剖 / 半剖 / 阶梯剖 / 斜剖)", padding=7)
        form.pack(fill=tk.X, pady=(0, 7))

        r1 = ttk.Frame(form)
        r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="剖面代号:").pack(side=tk.LEFT)
        self.sec_name = tk.StringVar(value="A")
        ttk.Entry(r1, textvariable=self.sec_name, width=5).pack(side=tk.LEFT, padx=(4, 10))
        ttk.Label(r1, text="剖视类型:").pack(side=tk.LEFT)
        self.sec_mode = tk.StringVar(value="full (全剖)")
        cb_mode = ttk.Combobox(
            r1,
            textvariable=self.sec_mode,
            values=["full (全剖)", "half (半剖)", "stepped (阶梯剖)"],
            state="readonly",
            width=16,
        )
        cb_mode.pack(side=tk.LEFT, padx=4)

        r2 = ttk.Frame(form)
        r2.pack(fill=tk.X, pady=2)
        ttk.Label(r2, text="剖切方向:").pack(side=tk.LEFT)
        self.sec_plane = tk.StringVar(value="front (平行主视图)")
        ttk.Combobox(
            r2,
            textvariable=self.sec_plane,
            values=[
                "front (平行主视图)",
                "left (平行左视图)",
                "right (平行右视图)",
                "top (平行俯视图)",
                "custom (自定义法向 nx,ny,nz)",
            ],
            state="readonly",
            width=25,
        ).pack(side=tk.LEFT, padx=4)

        r2b = ttk.Frame(form)
        r2b.pack(fill=tk.X, pady=2)
        ttk.Label(r2b, text="自定义法向:").pack(side=tk.LEFT)
        self.sec_custom_vec = tk.StringVar(value="0.707, 0.707, 0")
        ttk.Entry(r2b, textvariable=self.sec_custom_vec, width=15).pack(side=tk.LEFT, padx=4)
        ttk.Label(r2b, text="位置偏移(mm):").pack(side=tk.LEFT, padx=(4, 0))
        self.sec_offset = tk.StringVar(value="0.0")
        ttk.Entry(r2b, textvariable=self.sec_offset, width=8).pack(side=tk.LEFT, padx=4)

        r3 = ttk.Frame(form)
        r3.pack(fill=tk.X, pady=2)
        ttk.Label(r3, text="半剖方位:").pack(side=tk.LEFT)
        self.sec_half_side = tk.StringVar(value="right")
        ttk.Combobox(r3, textvariable=self.sec_half_side, values=["right", "left", "top", "bottom"], state="readonly", width=7).pack(side=tk.LEFT, padx=3)
        ttk.Label(r3, text="阶梯第2阶偏移:").pack(side=tk.LEFT, padx=(4, 0))
        self.sec_offset2 = tk.StringVar(value="25.0")
        ttk.Entry(r3, textvariable=self.sec_offset2, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Label(r3, text="转折u:").pack(side=tk.LEFT, padx=(4, 0))
        self.sec_split_u = tk.StringVar(value="10.0")
        ttk.Entry(r3, textvariable=self.sec_split_u, width=6).pack(side=tk.LEFT, padx=2)

        r4 = ttk.Frame(form)
        r4.pack(fill=tk.X, pady=2)
        ttk.Label(r4, text="排布位置:").pack(side=tk.LEFT)
        self.sec_replace = tk.StringVar(value="独立剖视图")
        ttk.Combobox(
            r4,
            textvariable=self.sec_replace,
            values=["独立剖视图", "替换 front (主视图)", "替换 left (左视图)", "替换 right (右视图)", "替换 top (俯视图)"],
            state="readonly",
            width=17,
        ).pack(side=tk.LEFT, padx=4)
        ttk.Label(r4, text="标注于:").pack(side=tk.LEFT, padx=(4, 0))
        self.sec_mark = tk.StringVar(value="auto")
        ttk.Combobox(
            r4, textvariable=self.sec_mark, values=["auto", "top", "front", "left", "right", "none"], state="readonly", width=7
        ).pack(side=tk.LEFT, padx=2)

        r5 = ttk.Frame(form)
        r5.pack(fill=tk.X, pady=2)
        self.sec_hidden = tk.BooleanVar(value=False)
        ttk.Checkbutton(r5, text="在该剖视图中显示内部不可见细虚线", variable=self.sec_hidden).pack(side=tk.LEFT)

        btn_row = ttk.Frame(form)
        btn_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(btn_row, text="➕ 新增剖视图", command=self._on_add_section).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_row, text="🔄 更新选中项", command=self._on_update_selected_section).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_row, text="⚡ 预设: 主视右半剖", command=self._preset_half_section).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_row, text="⚡ 预设: 阶梯剖", command=self._preset_stepped_section).pack(side=tk.LEFT, padx=2)

        # 已添加剖视图列表
        lst_grp = ttk.LabelFrame(tab, text="已启用剖视图列表 (选中后可在右侧画布直接拖动其橙色剖切线)", padding=6)
        lst_grp.pack(fill=tk.BOTH, expand=True)
        cols = ("name", "mode", "plane", "offset", "place", "hidden")
        self.tree_sec = ttk.Treeview(lst_grp, columns=cols, show="headings", height=5)
        for cid, txt, w in (
            ("name", "代号", 48),
            ("mode", "类型", 62),
            ("plane", "方向", 92),
            ("offset", "偏移(mm)", 68),
            ("place", "位置", 78),
            ("hidden", "虚线", 44),
        ):
            self.tree_sec.heading(cid, text=txt)
            self.tree_sec.column(cid, width=w, anchor=tk.CENTER)
        self.tree_sec.pack(fill=tk.BOTH, expand=True, pady=(0, 4))
        self.tree_sec.bind("<<TreeviewSelect>>", self._on_select_section_row)

        act_row = ttk.Frame(lst_grp)
        act_row.pack(fill=tk.X)
        ttk.Button(act_row, text="🗑️ 删除选中剖视图", command=self._on_del_section).pack(side=tk.LEFT, padx=2)
        ttk.Button(act_row, text="🧹 清空全部剖视图", command=self._on_clear_sections).pack(side=tk.LEFT, padx=2)

    def _build_tab_custom(self, tab: ttk.Frame) -> None:
        form = ttk.LabelFrame(tab, text="新增额外自定义视图 (向视图 / 斜视图 / 多角度轴测)", padding=8)
        form.pack(fill=tk.X, pady=(0, 8))

        r1 = ttk.Frame(form)
        r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="代号:").pack(side=tk.LEFT)
        self.cus_name = tk.StringVar(value="B")
        ttk.Entry(r1, textvariable=self.cus_name, width=7).pack(side=tk.LEFT, padx=(4, 10))
        ttk.Label(r1, text="标注标题:").pack(side=tk.LEFT)
        self.cus_label = tk.StringVar(value="")
        ttk.Entry(r1, textvariable=self.cus_label, width=20).pack(side=tk.LEFT, padx=4)

        r2 = ttk.Frame(form)
        r2.pack(fill=tk.X, pady=2)
        ttk.Label(r2, text="定义方式:").pack(side=tk.LEFT)
        self.cus_method = tk.StringVar(value="spherical")
        ttk.Radiobutton(r2, text="球面角(方位/仰角)", variable=self.cus_method, value="spherical").pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(r2, text="三维视线向量", variable=self.cus_method, value="vector").pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(r2, text="轴测预设", variable=self.cus_method, value="preset").pack(side=tk.LEFT, padx=4)

        r3 = ttk.Frame(form)
        r3.pack(fill=tk.X, pady=2)
        ttk.Label(r3, text="预设方向:").pack(side=tk.LEFT)
        self.cus_preset = tk.StringVar(value="iso_fl (左前上正等轴测)")
        ttk.Combobox(
            r3,
            textvariable=self.cus_preset,
            values=[label for _, label in ISO_PRESET_ITEMS],
            state="readonly",
            width=26,
        ).pack(side=tk.LEFT, padx=4)

        r4 = ttk.Frame(form)
        r4.pack(fill=tk.X, pady=2)
        ttk.Label(r4, text="方位角(°):").pack(side=tk.LEFT)
        self.cus_az = tk.StringVar(value="-38.0")
        ttk.Entry(r4, textvariable=self.cus_az, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Label(r4, text="仰角(°):").pack(side=tk.LEFT, padx=(4, 0))
        self.cus_el = tk.StringVar(value="24.0")
        ttk.Entry(r4, textvariable=self.cus_el, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Label(r4, text="旋转(°):").pack(side=tk.LEFT, padx=(4, 0))
        self.cus_roll = tk.StringVar(value="0.0")
        ttk.Entry(r4, textvariable=self.cus_roll, width=6).pack(side=tk.LEFT, padx=2)

        r5 = ttk.Frame(form)
        r5.pack(fill=tk.X, pady=2)
        ttk.Label(r5, text="视线向量(x,y,z):").pack(side=tk.LEFT)
        self.cus_vec = tk.StringVar(value="-1, 1, -0.6")
        ttk.Entry(r5, textvariable=self.cus_vec, width=16).pack(side=tk.LEFT, padx=4)
        ttk.Label(r5, text="箭头标于:").pack(side=tk.LEFT, padx=(4, 0))
        self.cus_arrow_on = tk.StringVar(value="front")
        ttk.Combobox(
            r5, textvariable=self.cus_arrow_on, values=["不标注", "front", "top", "left", "right"], state="readonly", width=8
        ).pack(side=tk.LEFT, padx=2)

        r6 = ttk.Frame(form)
        r6.pack(fill=tk.X, pady=3)
        ttk.Label(r6, text="内部虚线策略:").pack(side=tk.LEFT)
        self.cus_hidden = tk.StringVar(value="跟随全局")
        ttk.Combobox(r6, textvariable=self.cus_hidden, values=HIDDEN_CHOICES, state="readonly", width=13).pack(side=tk.LEFT, padx=6)

        btn_row = ttk.Frame(form)
        btn_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(btn_row, text="➕ 添加自定义视图", command=self._on_add_custom).pack(side=tk.LEFT, padx=2)

        lst_grp = ttk.LabelFrame(tab, text="额外自定义视图列表 (注：默认立体视图已在第 1 页开启)", padding=6)
        lst_grp.pack(fill=tk.BOTH, expand=True)
        cols = ("name", "label", "spec", "hidden")
        self.tree_cus = ttk.Treeview(lst_grp, columns=cols, show="headings", height=6)
        for cid, txt, w in (
            ("name", "代号", 60),
            ("label", "标题", 110),
            ("spec", "视线方向参数", 145),
            ("hidden", "内部虚线", 70),
        ):
            self.tree_cus.heading(cid, text=txt)
            self.tree_cus.column(cid, width=w, anchor=tk.CENTER)
        self.tree_cus.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        act_row = ttk.Frame(lst_grp)
        act_row.pack(fill=tk.X)
        ttk.Button(act_row, text="🗑️ 删除选中自定义视图", command=self._on_del_custom).pack(side=tk.LEFT, padx=2)
        ttk.Button(act_row, text="🧹 清空全部", command=self._on_clear_customs).pack(side=tk.LEFT, padx=2)

    def _build_tab_sheet(self, tab: ttk.Frame) -> None:
        s_grp = ttk.LabelFrame(tab, text="GB/T 图幅、比例与消隐精度", padding=8)
        s_grp.pack(fill=tk.X, pady=(0, 8))

        r1 = ttk.Frame(s_grp)
        r1.pack(fill=tk.X, pady=3)
        ttk.Label(r1, text="标准图幅:", width=12).pack(side=tk.LEFT)
        self.var_paper = tk.StringVar(value="auto")
        ttk.Combobox(
            r1, textvariable=self.var_paper, values=["auto", "A4", "A3", "A2", "A1", "A0", "none"], state="readonly", width=12
        ).pack(side=tk.LEFT, padx=4)
        ttk.Label(r1, text="绘图比例:", width=10).pack(side=tk.LEFT, padx=(8, 0))
        self.var_scale = tk.StringVar(value="auto")
        ttk.Combobox(
            r1, textvariable=self.var_scale, values=["auto", "1:1", "1:2", "1:2.5", "1:5", "2:1", "2.5:1", "5:1"], width=10
        ).pack(side=tk.LEFT, padx=4)

        r2 = ttk.Frame(s_grp)
        r2.pack(fill=tk.X, pady=3)
        ttk.Label(r2, text="消隐内核:", width=12).pack(side=tk.LEFT)
        self.var_hlr = tk.StringVar(value="exact")
        ttk.Combobox(r2, textvariable=self.var_hlr, values=["exact", "poly"], state="readonly", width=12).pack(side=tk.LEFT, padx=4)
        ttk.Label(r2, text="(exact 输出真实圆/圆弧/椭圆)").pack(side=tk.LEFT, padx=4)

        o_grp = ttk.LabelFrame(tab, text="三维模型主视图基准坐标重定向", padding=8)
        o_grp.pack(fill=tk.X, pady=(0, 8))
        ro1 = ttk.Frame(o_grp)
        ro1.pack(fill=tk.X, pady=2)
        ttk.Label(ro1, text="主视图视线向量 (X,Y,Z):", width=22).pack(side=tk.LEFT)
        self.var_front_sight = tk.StringVar(value="0, 1, 0")
        ttk.Entry(ro1, textvariable=self.var_front_sight, width=16).pack(side=tk.LEFT, padx=4)

        ro2 = ttk.Frame(o_grp)
        ro2.pack(fill=tk.X, pady=2)
        ttk.Label(ro2, text="主视图上方向量 (X,Y,Z):", width=22).pack(side=tk.LEFT)
        self.var_up_dir = tk.StringVar(value="0, 0, 1")
        ttk.Entry(ro2, textvariable=self.var_up_dir, width=16).pack(side=tk.LEFT, padx=4)

        tb_grp = ttk.LabelFrame(tab, text="GB/T 10609.1 标题栏信息", padding=8)
        tb_grp.pack(fill=tk.X)
        self.tb_vars: Dict[str, tk.StringVar] = {}
        fields = [
            ("part_name", "零件图名:", "机械零件工程图"),
            ("drawing_no", "图样代号:", "CAD-2D-001"),
            ("material", "零件材料:", "45钢"),
            ("company", "设计单位:", "机械制图自动转换系统"),
            ("designer", "设计人员:", "Engineer"),
        ]
        for key, lbl, default in fields:
            rf = ttk.Frame(tb_grp)
            rf.pack(fill=tk.X, pady=2)
            ttk.Label(rf, text=lbl, width=12).pack(side=tk.LEFT)
            sv = tk.StringVar(value=default)
            self.tb_vars[key] = sv
            ttk.Entry(rf, textvariable=sv).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

    def _build_right_canvases(self, parent: ttk.Frame) -> None:
        self.right_nb = ttk.Notebook(parent)
        self.right_nb.pack(fill=tk.BOTH, expand=True)

        tab_2d = ttk.Frame(self.right_nb)
        tab_3d = ttk.Frame(self.right_nb)
        self.right_nb.add(tab_2d, text=" 📐 2D 工程图交互画布 (左键拖曳漫游 · 拖动剖切线 · 拖曳移动视图) ")
        self.right_nb.add(tab_3d, text=" 🧊 3D 数模与剖切平面空间交互预览 ")

        # 2D 交互模式控制栏
        mode_bar = ttk.Frame(tab_2d, padding=(6, 4))
        mode_bar.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(mode_bar, text="鼠标操作模式:", font=("Microsoft YaHei UI", 9, "bold")).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Radiobutton(
            mode_bar,
            text="🔍 拖曳漫游图纸 / 直接拖动剖切线",
            variable=self.var_canvas_mode,
            value="pan_or_sec",
        ).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(
            mode_bar,
            text="✂️ 点选/拖动设置剖切面位置",
            variable=self.var_canvas_mode,
            value="pick_section",
            command=self._ensure_section_for_pick_mode,
        ).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(
            mode_bar,
            text="✋ 拖曳移动单个视图排版",
            variable=self.var_canvas_mode,
            value="move_view",
        ).pack(side=tk.LEFT, padx=4)

        ttk.Separator(mode_bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        ttk.Checkbutton(mode_bar, text="磁吸孔心/对称线", variable=self.var_snap_centers).pack(side=tk.LEFT, padx=2)
        ttk.Button(mode_bar, text="↺ 恢复视图标准对齐", command=self._reset_view_offsets).pack(side=tk.RIGHT, padx=4)
        ttk.Button(mode_bar, text="⛶ 适屏全览", command=lambda: self._redraw_existing_layout(preserve_zoom=False)).pack(side=tk.RIGHT, padx=2)

        # 2D 画布
        self.fig_2d = Figure(figsize=(9.2, 6.4), dpi=105)
        self.ax_2d = self.fig_2d.add_subplot(111)
        self.fig_2d.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
        self.canvas_2d = FigureCanvasTkAgg(self.fig_2d, master=tab_2d)
        toolbar_2d = NavigationToolbar2Tk(self.canvas_2d, tab_2d)
        toolbar_2d.update()
        self.canvas_2d.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self.canvas_2d.mpl_connect("scroll_event", self._on_2d_scroll)
        self.canvas_2d.mpl_connect("button_press_event", self._on_2d_press)
        self.canvas_2d.mpl_connect("button_release_event", self._on_2d_release)
        self.canvas_2d.mpl_connect("motion_notify_event", self._on_2d_motion)

        # 3D 画布 + 底部剖切面实时拖动滑块
        ctrl_3d = ttk.Frame(tab_3d, padding=(8, 5))
        ctrl_3d.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Label(ctrl_3d, text="3D 剖切平面位置拖动滑块 (mm):").pack(side=tk.LEFT)
        self.var_3d_sec_slider = tk.DoubleVar(value=0.0)
        self.scale_3d_sec = ttk.Scale(
            ctrl_3d,
            from_=-80.0,
            to=80.0,
            orient=tk.HORIZONTAL,
            variable=self.var_3d_sec_slider,
            command=self._on_3d_slider_move,
        )
        self.scale_3d_sec.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.var_3d_sec_lbl = tk.StringVar(value="0.0 mm")
        ttk.Label(ctrl_3d, textvariable=self.var_3d_sec_lbl, width=10).pack(side=tk.LEFT)
        ttk.Button(ctrl_3d, text="⚡ 按此剖面刷新 2D 图", command=lambda: self.refresh_2d_preview(preserve_zoom=True)).pack(side=tk.LEFT, padx=4)

        self.fig_3d = Figure(figsize=(8.0, 6.0), dpi=100)
        self.fig_3d.patch.set_facecolor("#181D27")
        self.ax_3d = self.fig_3d.add_subplot(111, projection="3d")
        self.fig_3d.subplots_adjust(left=0.02, right=0.98, top=0.98, bottom=0.02)
        self.canvas_3d = FigureCanvasTkAgg(self.fig_3d, master=tab_3d)
        self.canvas_3d.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    # ------------------------------------------------------------------
    # 功能 1：文件拖放打开 (Windows 资源管理器拖入 / 拖到 EXE 图标)
    # ------------------------------------------------------------------
    def _on_files_dropped(self, file_paths: List[str]) -> None:
        if not file_paths:
            return
        # 优先处理第一个有效 3D 数模或 JSON 配置文件
        supported_3d = (".step", ".stp", ".iges", ".igs", ".brep", ".brp", ".stl")
        for p in file_paths:
            ext = os.path.splitext(p)[1].lower()
            if ext in supported_3d or ext == ".json":
                self._handle_incoming_file(p, auto_preview=True)
                return
        messagebox.showwarning(
            "不支持的文件类型",
            f"拖入的文件格式不受支持：\n{os.path.basename(file_paths[0])}\n\n支持拖入: .step / .stp / .iges / .igs / .brep / .stl / .json",
        )

    def _handle_incoming_file(self, path: str, auto_preview: bool = True) -> None:
        ext = os.path.splitext(path)[1].lower()
        if ext == ".json":
            self._load_json_config_path(path)
        else:
            self.view_offsets.clear()
            stem = os.path.splitext(os.path.basename(path))[0]
            if stem not in ("flange_housing", "slotted_bracket"):
                self.tb_vars["part_name"].set(stem)
            self._load_model_file(path, auto_preview=auto_preview)

    # ------------------------------------------------------------------
    # 功能 2：2D 视图上交互式剖切平面控制柄计算、渲染与鼠标拖动
    # ------------------------------------------------------------------
    def _find_ref_placed_view_for_section(self, sec: Dict[str, Any]) -> Optional[PlacedView]:
        """定位用于可视化显示/拖动该剖视图剖切线的参考正交视图。"""
        if self.current_layout is None:
            return None
        frame = ModelFrame(
            self._parse_vec_str(self.var_front_sight.get()),
            self._parse_vec_str(self.var_up_dir.get()),
        )
        rep = (sec.get("replace") or "").strip().lower()
        plane_spec = rep if rep in ("front", "top", "left", "right", "bottom", "rear") else sec.get("normal", sec.get("plane", "front"))
        try:
            _, _, n = frame.resolve_view_axes(plane_spec)
        except Exception:
            return None

        by_key = {pv.view.key: pv for pv in self.current_layout.placed_views}
        mark = str(sec.get("mark_on") or "auto").lower()
        if mark in by_key and mark != rep:
            cand = by_key[mark]
            if abs(m3.dot(n, cand.view.sight_3d)) < 0.05:
                return cand

        for k in ("top", "front", "left", "right", "bottom", "rear"):
            if k in by_key and k != rep:
                cand = by_key[k]
                if abs(m3.dot(n, cand.view.sight_3d)) < 0.02:
                    return cand
        return None

    def _compute_section_handle_geometry(self, sec_idx: int, sec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """计算某个剖视图在 2D 图纸坐标下的交互式控制线、拖动手柄与法向投影关系。"""
        pv_ref = self._find_ref_placed_view_for_section(sec)
        if pv_ref is None:
            return None
        frame = ModelFrame(
            self._parse_vec_str(self.var_front_sight.get()),
            self._parse_vec_str(self.var_up_dir.get()),
        )
        rep = (sec.get("replace") or "").strip().lower()
        plane_spec = rep if rep in ("front", "top", "left", "right", "bottom", "rear") else sec.get("normal", sec.get("plane", "front"))
        sec_right, _, n = frame.resolve_view_axes(plane_spec)

        rv, uv = pv_ref.view.right_3d, pv_ref.view.up_3d
        nx, ny = m3.dot(n, rv), m3.dot(n, uv)
        nlen = math.hypot(nx, ny)
        if nlen < 1e-6:
            return None
        an: Vec2 = (nx / nlen, ny / nlen)
        at: Vec2 = (-an[1], an[0])

        bmin, bmax = self.model_bbox
        bbox_ctr = m3.scale(m3.add(bmin, bmax), 0.5)
        uc, vc = m3.dot(bbox_ctr, rv), m3.dot(bbox_ctr, uv)
        c_center = uc * an[0] + vc * an[1]

        offset = float(sec.get("offset", 0.0))
        c1 = c_center + offset * nlen

        u0, v0, u1, v1 = pv_ref.view.geometry_bounds()
        corners = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        ts = [c[0] * at[0] + c[1] * at[1] for c in corners]
        tmin, tmax = min(ts), max(ts)
        ext = max(7.0, 0.14 * (tmax - tmin)) + sec_idx * 9.0
        ta, tb = tmin - ext, tmax + ext

        sx, ox, oy = pv_ref.scale, pv_ref.ox, pv_ref.oy
        to_sheet = lambda c_val, t_val: (
            (an[0] * c_val + at[0] * t_val) * sx + ox,
            (an[1] * c_val + at[1] * t_val) * sx + oy,
        )

        mode = str(sec.get("mode", "full")).lower()
        if mode == "stepped":
            off2 = float(sec.get("step_offset2", 20.0))
            split_u = float(sec.get("step_split_u", m3.dot(bbox_ctr, sec_right)))
            origin1 = m3.add(bbox_ctr, m3.scale(n, offset))
            du = split_u - m3.dot(origin1, sec_right)
            p_turn = m3.add(origin1, m3.scale(sec_right, du))
            t_split = m3.dot(p_turn, rv) * at[0] + m3.dot(p_turn, uv) * at[1]
            c2 = c1 + off2 * nlen
            align_sign = m3.dot(sec_right, rv) * at[0] + m3.dot(sec_right, uv) * at[1]
            if align_sign >= 0:
                pts_sheet = [to_sheet(c1, ta), to_sheet(c1, t_split), to_sheet(c2, t_split), to_sheet(c2, tb)]
                seg_roles = ["offset1", "split", "offset2"]
            else:
                pts_sheet = [to_sheet(c2, ta), to_sheet(c2, t_split), to_sheet(c1, t_split), to_sheet(c1, tb)]
                seg_roles = ["offset2", "split", "offset1"]
        else:
            pts_sheet = [to_sheet(c1, ta), to_sheet(c1, tb)]
            seg_roles = ["offset1"]

        return {
            "sec_idx": sec_idx,
            "sec": sec,
            "pv_ref": pv_ref,
            "an": an,
            "at": at,
            "uc": uc,
            "vc": vc,
            "c_center": c_center,
            "nlen": nlen,
            "sec_right": sec_right,
            "pts_sheet": pts_sheet,
            "seg_roles": seg_roles,
            "can_rotate": not bool(rep),  # 独立剖视图支持拖动端点手柄任意旋转斜剖角度
        }

    def _clear_overlay_artists(self) -> None:
        for art in self._overlay_artists:
            try:
                art.remove()
            except Exception:
                pass
        self._overlay_artists.clear()

    def _draw_interactive_overlays(self, snap_point_sheet: Optional[Vec2] = None, banner_text: Optional[str] = None) -> None:
        """在 2D 工程图上绘制可鼠标拖动的剖切控制线、钻石滑块、旋转圆点及磁吸高亮环。"""
        self._clear_overlay_artists()
        self._section_handles_meta.clear()
        if self.current_layout is None:
            return

        for idx, sec in enumerate(self.sections_data):
            meta = self._compute_section_handle_geometry(idx, sec)
            if meta is None:
                continue
            self._section_handles_meta.append(meta)
            pts = meta["pts_sheet"]
            is_active = (idx == self.active_section_idx)
            color = "#FF7A00" if is_active else "#FAAD14"
            lw = 2.0 if is_active else 1.3

            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            (ln_art,) = self.ax_2d.plot(
                xs, ys, color=color, lw=lw, linestyle=(0, (6, 3)), alpha=0.92, zorder=12
            )
            self._overlay_artists.append(ln_art)

            # 每段中点绘制菱形平移手柄 ◆
            mid_xs, mid_ys = [], []
            for i in range(len(pts) - 1):
                mid_xs.append(0.5 * (pts[i][0] + pts[i + 1][0]))
                mid_ys.append(0.5 * (pts[i][1] + pts[i + 1][1]))
            (mid_art,) = self.ax_2d.plot(
                mid_xs, mid_ys, marker="D", markersize=7 if is_active else 5.5,
                linestyle="none", markerfacecolor=color, markeredgecolor="#FFFFFF", markeredgewidth=1.0, zorder=13
            )
            self._overlay_artists.append(mid_art)

            # 独立剖视图两端绘制可旋转圆点手柄 ●
            if meta["can_rotate"]:
                (end_art,) = self.ax_2d.plot(
                    [pts[0][0], pts[-1][0]], [pts[0][1], pts[-1][1]],
                    marker="o", markersize=6.5, linestyle="none",
                    markerfacecolor="#36CFC9", markeredgecolor="#FFFFFF", markeredgewidth=1.0, zorder=14
                )
                self._overlay_artists.append(end_art)

        # 若触发了孔圆心或对称轴磁吸，绘制醒目青色双环靶标
        if snap_point_sheet is not None:
            sx, sy = snap_point_sheet
            (snap_art,) = self.ax_2d.plot(
                [sx], [sy], marker="o", markersize=13, fillstyle="none",
                markeredgecolor="#00E5FF", markeredgewidth=2.0, zorder=15
            )
            self._overlay_artists.append(snap_art)

        # 浮动实时读数标签
        if banner_text:
            x0, x1 = self.ax_2d.get_xlim()
            y0, y1 = self.ax_2d.get_ylim()
            txt_art = self.ax_2d.text(
                x0 + 0.02 * (x1 - x0),
                y1 - 0.035 * (y1 - y0),
                banner_text,
                color="#FFFFFF",
                fontsize=9.5,
                fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.35", facecolor="#D46B08", edgecolor="#FFD591", alpha=0.92),
                zorder=20,
            )
            self._overlay_artists.append(txt_art)

    def _hit_test_section_handle(self, x_sheet: float, y_sheet: float) -> Optional[Dict[str, Any]]:
        """检测鼠标点击是否命中最邻近的剖切控制线或端点旋转手柄。"""
        if not self._section_handles_meta:
            return None
        # 根据当前视图缩放比例计算屏幕像素等效容差（约 12 像素对应的图纸毫米数）
        x0, x1 = self.ax_2d.get_xlim()
        tol_mm = max(2.5, 0.015 * abs(x1 - x0))

        for meta in self._section_handles_meta:
            pts = meta["pts_sheet"]
            # 1. 先测两端旋转圆点手柄
            if meta["can_rotate"]:
                for end_idx in (0, -1):
                    if math.hypot(x_sheet - pts[end_idx][0], y_sheet - pts[end_idx][1]) <= tol_mm * 1.15:
                        return {"meta": meta, "drag_kind": "rotate"}
            # 2. 再测各折线段平移手柄
            for seg_i, role in enumerate(meta["seg_roles"]):
                p1, p2 = pts[seg_i], pts[seg_i + 1]
                if _dist_point_to_seg(x_sheet, y_sheet, p1[0], p1[1], p2[0], p2[1]) <= tol_mm:
                    return {"meta": meta, "drag_kind": role}
        return None

    def _hit_test_placed_view(self, x_sheet: float, y_sheet: float) -> Optional[PlacedView]:
        if self.current_layout is None:
            return None
        for pv in reversed(self.current_layout.placed_views):
            bx0, by0, bx1, by1 = pv.sheet_bounds()
            pad = 4.0
            if (bx0 - pad) <= x_sheet <= (bx1 + pad) and (by0 - pad) <= y_sheet <= (by1 + pad):
                return pv
        return None

    def _apply_section_drag_motion(self, x_sheet: float, y_sheet: float) -> Tuple[Optional[Vec2], str]:
        """根据鼠标当前图纸坐标实时更新正在拖动的剖切面参数，返回 (吸附点图纸坐标, 状态提示文本)。"""
        st = self._sec_drag_state
        assert st is not None
        meta = st["meta"]
        sec_idx: int = meta["sec_idx"]
        sec = self.sections_data[sec_idx]
        pv_ref: PlacedView = meta["pv_ref"]
        an: Vec2 = meta["an"]
        at: Vec2 = meta["at"]
        uc, vc = meta["uc"], meta["vc"]
        sx, ox, oy = pv_ref.scale, pv_ref.ox, pv_ref.oy

        u_m = (x_sheet - ox) / sx
        v_m = (y_sheet - oy) / sx
        kind = st["drag_kind"]
        snap_pt_sheet: Optional[Vec2] = None
        sname = f"{sec.get('name', 'A')}-{sec.get('name', 'A')}"

        if kind == "rotate":
            # 绕参考视图模型中心 (uc, vc) 旋转剖切迹线切向 at -> 法向 an
            du, dv = u_m - uc, v_m - vc
            L = math.hypot(du, dv)
            if L > 2.0:
                tx, ty = du / L, dv / L
                # 旋转角度每 5° 轻度吸附（如 30°/45°/60°/90°）便于精确斜剖
                ang_deg = math.degrees(math.atan2(ty, tx))
                if self.var_snap_centers.get():
                    nearest5 = round(ang_deg / 5.0) * 5.0
                    if abs(ang_deg - nearest5) < 1.8:
                        ang_deg = nearest5
                        rad = math.radians(ang_deg)
                        tx, ty = math.cos(rad), math.sin(rad)
                # 法向 an 垂直于切向 (tx, ty)，保持与原法向同侧避免翻转观察方向
                cand_nx, cand_ny = -ty, tx
                if cand_nx * an[0] + cand_ny * an[1] < 0:
                    cand_nx, cand_ny = -cand_nx, -cand_ny
                rv, uv = pv_ref.view.right_3d, pv_ref.view.up_3d
                new_n3 = m3.norm(m3.add(m3.scale(rv, cand_nx), m3.scale(uv, cand_ny)))
                sec["normal"] = [round(new_n3[0], 5), round(new_n3[1], 5), round(new_n3[2], 5)]
                sec["replace"] = None
                self.sec_plane.set("custom (自定义法向 nx,ny,nz)")
                self.sec_custom_vec.set(", ".join(f"{x:.3f}" for x in sec["normal"]))
                return None, f"✂️ 旋转斜剖 {sname} | 倾角: {ang_deg:.1f}° | 法向: ({new_n3[0]:.2f}, {new_n3[1]:.2f}, {new_n3[2]:.2f})"

        # 计算孔圆心与模型中心吸附候选点
        def _snap_offset_val(raw_off: float) -> Tuple[float, Optional[Vec2], str]:
            if not self.var_snap_centers.get():
                return raw_off, None, ""
            snap_tol_model = max(1.8, 3.2 / max(sx, 0.1))
            best_off = raw_off
            best_dist = snap_tol_model
            best_pt: Optional[Vec2] = None
            tag = ""
            # 候选 1：模型几何中心 (offset = 0.0)
            if abs(raw_off) <= best_dist:
                best_dist = abs(raw_off)
                best_off = 0.0
                best_pt = (uc * sx + ox, vc * sx + oy)
                tag = " [已磁吸对称中心]"
            # 候选 2：参考视图中的全部圆孔中心十字
            for cm in pv_ref.view.center_marks:
                c_off = ((cm.cx - uc) * an[0] + (cm.cy - vc) * an[1]) / max(meta["nlen"], 1e-6)
                d = abs(raw_off - c_off)
                if d <= best_dist:
                    best_dist = d
                    best_off = c_off
                    best_pt = (cm.cx * sx + ox, cm.cy * sx + oy)
                    tag = " [已磁吸孔圆心 ◎]"
            return best_off, best_pt, tag

        raw_proj_off = ((u_m - uc) * an[0] + (v_m - vc) * an[1]) / max(meta["nlen"], 1e-6)

        if kind == "offset1":
            snapped_off, snap_pt_sheet, snap_tag = _snap_offset_val(raw_proj_off)
            sec["offset"] = round(snapped_off, 2)
            self.sec_offset.set(f"{sec['offset']:g}")
            self._suppress_slider_cb = True
            self.var_3d_sec_slider.set(sec["offset"])
            self.var_3d_sec_lbl.set(f"{sec['offset']:g} mm")
            self._suppress_slider_cb = False
            return snap_pt_sheet, f"✂️ 拖动 {sname} 剖切位置: {sec['offset']:+.1f} mm{snap_tag} (松开鼠标自动重算剖视图)"

        if kind == "offset2":
            snapped_abs2, snap_pt_sheet, snap_tag = _snap_offset_val(raw_proj_off)
            base_off = float(sec.get("offset", 0.0))
            sec["step_offset2"] = round(snapped_abs2 - base_off, 2)
            self.sec_offset2.set(f"{sec['step_offset2']:g}")
            return snap_pt_sheet, f"✂️ 拖动 {sname} 第2阶偏移: {sec['step_offset2']:+.1f} mm{snap_tag}"

        if kind == "split":
            # 将鼠标点还原到 3D 平面切向位置计算 step_split_u
            bmin, bmax = self.model_bbox
            bbox_ctr = m3.scale(m3.add(bmin, bmax), 0.5)
            rv, uv = pv_ref.view.right_3d, pv_ref.view.up_3d
            p3_approx = m3.add(
                bbox_ctr,
                m3.add(m3.scale(rv, u_m - uc), m3.scale(uv, v_m - vc)),
            )
            new_split = round(m3.dot(p3_approx, meta["sec_right"]), 2)
            sec["step_split_u"] = new_split
            self.sec_split_u.set(f"{new_split:g}")
            return None, f"✂️ 拖动 {sname} 阶梯转折位置 u = {new_split:+.1f} mm"

        return None, ""

    def _start_interactive_section(self, preset_kind: str, mark_view: str, auto_refresh: bool = True) -> None:
        """一键进入鼠标可视化拖动剖切位置模式；若尚无对应剖视图则自动创建并高亮显示控制线。"""
        # 确保参考视图已勾选显示
        if mark_view in self.std_view_vars and not self.std_view_vars[mark_view].get():
            self.std_view_vars[mark_view].set(True)

        name = self.sec_name.get().strip() or "A"
        if preset_kind == "inclined":
            new_sec = {
                "name": name,
                "mode": "full",
                "normal": [0.7071, 0.7071, 0.0],
                "offset": 0.0,
                "replace": None,
                "mark_on": "top",
                "hidden": False,
                "label": f"{name}-{name} (斜剖)",
            }
        elif preset_kind == "left":
            new_sec = {
                "name": name,
                "mode": "full",
                "normal": "left",
                "offset": 0.0,
                "replace": "left",
                "mark_on": "front",
                "hidden": False,
                "label": f"{name}-{name} (剖视左视图)",
            }
        else:
            new_sec = {
                "name": name,
                "mode": "full",
                "normal": "front",
                "offset": 0.0,
                "replace": None,
                "mark_on": "top",
                "hidden": False,
                "label": f"{name}-{name}",
            }

        self.sections_data.append(new_sec)
        self.active_section_idx = len(self.sections_data) - 1
        if len(name) == 1 and "A" <= name.upper() < "Z":
            self.sec_name.set(chr(ord(name.upper()) + 1))
        self._sync_section_tree()
        self.var_canvas_mode.set("pick_section")
        self.right_nb.select(0)
        if auto_refresh:
            self.refresh_2d_preview(preserve_zoom=False)

    def _ensure_section_for_pick_mode(self) -> None:
        if not self.sections_data:
            self._start_interactive_section("front", "top")
        else:
            self.var_status.set("✂️ 已进入剖切位置点选/拖动模式：请直接在 2D 参考视图上点击或拖动橙色剖切控制线！")
            self._draw_interactive_overlays(banner_text="✂️ 请直接点击或按住拖动视图上的橙色剖切控制线调整剖面位置")
            self.canvas_2d.draw_idle()

    # ------------------------------------------------------------------
    # 2D 画布统一鼠标事件：滚轮缩放 + 左/中/右键漫游 + 拖动剖切线 + 拖曳移动单个视图
    # ------------------------------------------------------------------
    def _on_2d_scroll(self, event) -> None:
        if event.inaxes != self.ax_2d or event.xdata is None or event.ydata is None:
            return
        factor = 0.82 if event.button == "up" else 1.22
        x0, x1 = self.ax_2d.get_xlim()
        y0, y1 = self.ax_2d.get_ylim()
        self.ax_2d.set_xlim(event.xdata - (event.xdata - x0) * factor, event.xdata + (x1 - event.xdata) * factor)
        self.ax_2d.set_ylim(event.ydata - (event.ydata - y0) * factor, event.ydata + (y1 - event.ydata) * factor)
        self.canvas_2d.draw_idle()

    def _on_2d_press(self, event) -> None:
        if event.inaxes != self.ax_2d or event.xdata is None or event.ydata is None:
            return
        mode = self.var_canvas_mode.get()
        ctrl_held = bool(event.key and "control" in str(event.key).lower())

        # 左键按下
        if event.button == 1:
            # 1. 优先检测是否点中了橙色剖切控制线或旋转手柄（在漫游模式和剖切选位模式下均直接响应！）
            if mode in ("pan_or_sec", "pick_section"):
                hit = self._hit_test_section_handle(event.xdata, event.ydata)
                if hit is not None:
                    self.active_section_idx = hit["meta"]["sec_idx"]
                    self._sec_drag_state = {"meta": hit["meta"], "drag_kind": hit["drag_kind"], "moved": False}
                    return

                # 在专门的 "pick_section" 模式下，直接点击参考视图内部任意点也会立即把当前剖切线吸附跳到鼠标点击处并开始拖动！
                if mode == "pick_section" and self._section_handles_meta:
                    idx = min(self.active_section_idx, len(self._section_handles_meta) - 1)
                    meta = self._section_handles_meta[idx]
                    pv_ref: PlacedView = meta["pv_ref"]
                    bx0, by0, bx1, by1 = pv_ref.sheet_bounds()
                    if (bx0 - 15) <= event.xdata <= (bx1 + 15) and (by0 - 15) <= event.ydata <= (by1 + 15):
                        self._sec_drag_state = {"meta": meta, "drag_kind": "offset1", "moved": True}
                        snap_pt, msg = self._apply_section_drag_motion(event.xdata, event.ydata)
                        self._sync_section_tree()
                        self._draw_interactive_overlays(snap_point_sheet=snap_pt, banner_text=msg)
                        self.canvas_2d.draw_idle()
                        return

            # 2. 单视图拖曳排版模式（或按住 Ctrl + 左键拖动任意视图）
            if mode == "move_view" or ctrl_held:
                pv_hit = self._hit_test_placed_view(event.xdata, event.ydata)
                if pv_hit is not None:
                    bx0, by0, bx1, by1 = pv_hit.sheet_bounds()
                    rect = mpatches.Rectangle(
                        (bx0, by0), bx1 - bx0, by1 - by0,
                        fill=False, edgecolor="#00E5FF", linewidth=1.8, linestyle="--", zorder=18
                    )
                    self.ax_2d.add_patch(rect)
                    self._view_drag_state = {
                        "pv": pv_hit,
                        "start_xy": (event.xdata, event.ydata),
                        "orig_ox_oy": (pv_hit.ox, pv_hit.oy),
                        "orig_bounds": (bx0, by0, bx1, by1),
                        "rect": rect,
                    }
                    self.canvas_2d.draw_idle()
                    return

        # 3. 其余左键/中键/右键拖动：使用屏幕像素坐标执行零抖动平滑漫游平移！
        if event.button in (1, 2, 3) and event.x is not None and event.y is not None:
            self._pan_start_px = (event.x, event.y, self.ax_2d.get_xlim(), self.ax_2d.get_ylim())

    def _on_2d_motion(self, event) -> None:
        # 1. 正在拖动剖切控制线
        if self._sec_drag_state is not None:
            if event.inaxes == self.ax_2d and event.xdata is not None and event.ydata is not None:
                self._sec_drag_state["moved"] = True
                snap_pt, msg = self._apply_section_drag_motion(event.xdata, event.ydata)
                self._draw_interactive_overlays(snap_point_sheet=snap_pt, banner_text=msg)
                self._refresh_3d_canvas()
                self.canvas_2d.draw_idle()
            return

        # 2. 正在拖曳移动单个视图排版位置
        if self._view_drag_state is not None:
            if event.inaxes == self.ax_2d and event.xdata is not None and event.ydata is not None:
                sx0, sy0 = self._view_drag_state["start_xy"]
                dx, dy = event.xdata - sx0, event.ydata - sy0
                bx0, by0, bx1, by1 = self._view_drag_state["orig_bounds"]
                rect: mpatches.Rectangle = self._view_drag_state["rect"]
                rect.set_xy((bx0 + dx, by0 + dy))
                self.var_status.set(f"✋ 正在拖曳视图 [{self._view_drag_state['pv'].view.title}] | 偏移: ΔX={dx:+.1f} mm, ΔY={dy:+.1f} mm")
                self.canvas_2d.draw_idle()
            return

        # 3. 正在漫游平移整张图纸（基于像素差计算，彻底杜绝数据坐标反馈抖动！）
        if self._pan_start_px is not None and event.x is not None and event.y is not None:
            px0, py0, (xl0, xl1), (yl0, yl1) = self._pan_start_px
            bbox = self.ax_2d.bbox
            if bbox.width > 1 and bbox.height > 1:
                dx_data = (event.x - px0) / bbox.width * (xl1 - xl0)
                dy_data = (event.y - py0) / bbox.height * (yl1 - yl0)
                self.ax_2d.set_xlim(xl0 - dx_data, xl1 - dx_data)
                self.ax_2d.set_ylim(yl0 - dy_data, yl1 - dy_data)
                self.canvas_2d.draw_idle()
            return

        # 4. 空闲悬停：动态切换鼠标光标提示可拖动的剖切线或视图
        if event.inaxes == self.ax_2d and event.xdata is not None and event.ydata is not None:
            tk_widget = self.canvas_2d.get_tk_widget()
            if self._hit_test_section_handle(event.xdata, event.ydata) is not None:
                tk_widget.configure(cursor="hand2")
            elif self.var_canvas_mode.get() == "move_view" and self._hit_test_placed_view(event.xdata, event.ydata) is not None:
                tk_widget.configure(cursor="fleur")
            else:
                tk_widget.configure(cursor="")

    def _on_2d_release(self, event) -> None:
        # 结束剖切线拖动 -> 自动触发后台 OpenCascade 重新剖切并保持当前缩放视野！
        if self._sec_drag_state is not None:
            was_moved = self._sec_drag_state.get("moved", False)
            self._sec_drag_state = None
            self._sync_section_tree()
            if was_moved:
                self.refresh_2d_preview(preserve_zoom=True)
            return

        # 结束单视图拖曳排版 -> 更新视图坐标并立即重绘
        if self._view_drag_state is not None:
            st = self._view_drag_state
            self._view_drag_state = None
            try:
                st["rect"].remove()
            except Exception:
                pass
            if event.xdata is not None and event.ydata is not None:
                dx = event.xdata - st["start_xy"][0]
                dy = event.ydata - st["start_xy"][1]
                pv: PlacedView = st["pv"]
                pv.ox = st["orig_ox_oy"][0] + dx
                pv.oy = st["orig_ox_oy"][1] + dy
                prev_off = self.view_offsets.get(pv.view.key, [0.0, 0.0])
                self.view_offsets[pv.view.key] = [round(prev_off[0] + dx, 2), round(prev_off[1] + dy, 2)]
                self._redraw_existing_layout(preserve_zoom=True)
                self.var_status.set(f"✅ 已移动视图 [{pv.view.title}]（导出 DXF/DWG 将保持该自定义排版位置）")
            return

        self._pan_start_px = None

    def _reset_view_offsets(self) -> None:
        self.view_offsets.clear()
        self.refresh_2d_preview(preserve_zoom=False)

    def _on_3d_slider_move(self, val_str: str) -> None:
        if self._suppress_slider_cb:
            return
        val = round(float(val_str), 1)
        self.var_3d_sec_lbl.set(f"{val:+.1f} mm")
        if self.sections_data:
            idx = min(self.active_section_idx, len(self.sections_data) - 1)
            self.sections_data[idx]["offset"] = val
            self.sec_offset.set(f"{val:g}")
            self._sync_section_tree()
            self._refresh_3d_canvas()
            self._draw_interactive_overlays()
            self.canvas_2d.draw_idle()

    # ------------------------------------------------------------------
    # 表单事件与数据收集
    # ------------------------------------------------------------------
    def _detect_dwg_backend_badge(self) -> None:
        ac = find_autocad_core_console()
        if ac:
            ver = os.path.basename(os.path.dirname(ac))
            self.var_dwg_badge.set(f"✅ 原生 DWG 转换内核就绪: {ver}")
            return
        oda = find_oda_converter()
        if oda:
            self.var_dwg_badge.set("✅ DWG 转换内核就绪: ODA File Converter")
        else:
            self.var_dwg_badge.set("ℹ️ 支持直接导出 AutoCAD 标准 DXF")

    def _set_std_views(self, keys: List[str], enable_iso: bool = True) -> None:
        s = set(keys)
        for k, bv in self.std_view_vars.items():
            bv.set(k in s)
        self.var_include_iso.set(enable_iso)

    @staticmethod
    def _parse_vec_str(txt: str) -> List[float]:
        parts = [float(x) for x in txt.replace(";", ",").split(",") if x.strip()]
        if len(parts) != 3:
            raise ValueError(f"向量格式需为 x,y,z，当前输入: {txt!r}")
        return parts

    def _build_sec_dict_from_form(self) -> Dict[str, Any]:
        name = self.sec_name.get().strip() or "A"
        mode = self.sec_mode.get().split()[0].strip()
        plane_choice = self.sec_plane.get().split()[0].strip()
        normal: Any = self._parse_vec_str(self.sec_custom_vec.get()) if plane_choice == "custom" else plane_choice
        offset = float(self.sec_offset.get().strip() or "0")
        rep_raw = self.sec_replace.get()
        replace = rep_raw.split()[1].strip() if rep_raw.startswith("替换 ") else None
        sec: Dict[str, Any] = {
            "name": name,
            "mode": mode,
            "normal": normal,
            "offset": offset,
            "half_side": self.sec_half_side.get().strip(),
            "replace": replace,
            "mark_on": self.sec_mark.get().strip(),
            "hidden": bool(self.sec_hidden.get()),
        }
        if mode == "stepped":
            sec["step_offset2"] = float(self.sec_offset2.get().strip() or "20")
            sec["step_split_u"] = float(self.sec_split_u.get().strip() or "0")
        return sec

    def _on_add_section(self) -> None:
        try:
            sec = self._build_sec_dict_from_form()
            self.sections_data.append(sec)
            self.active_section_idx = len(self.sections_data) - 1
            name = sec["name"]
            if len(name) == 1 and "A" <= name.upper() < "Z":
                self.sec_name.set(chr(ord(name.upper()) + 1))
            self._sync_section_tree()
            self._refresh_3d_canvas()
            self.refresh_2d_preview(preserve_zoom=True)
        except Exception as e:
            messagebox.showerror("剖视图参数错误", str(e))

    def _on_update_selected_section(self) -> None:
        if not self.sections_data:
            self._on_add_section()
            return
        try:
            idx = min(self.active_section_idx, len(self.sections_data) - 1)
            sec = self._build_sec_dict_from_form()
            self.sections_data[idx] = sec
            self._sync_section_tree()
            self._refresh_3d_canvas()
            self.refresh_2d_preview(preserve_zoom=True)
        except Exception as e:
            messagebox.showerror("更新剖视图失败", str(e))

    def _on_select_section_row(self, _event) -> None:
        sel = self.tree_sec.selection()
        if not sel:
            return
        idx = self.tree_sec.index(sel[0])
        if 0 <= idx < len(self.sections_data):
            self.active_section_idx = idx
            s = self.sections_data[idx]
            self.sec_name.set(s.get("name", "A"))
            m = s.get("mode", "full")
            self.sec_mode.set({"full": "full (全剖)", "half": "half (半剖)", "stepped": "stepped (阶梯剖)"}.get(m, "full (全剖)"))
            n = s.get("normal", "front")
            if isinstance(n, str) and n in ("front", "left", "right", "top"):
                lbl_map = {"front": "front (平行主视图)", "left": "left (平行左视图)", "right": "right (平行右视图)", "top": "top (平行俯视图)"}
                self.sec_plane.set(lbl_map[n])
            else:
                self.sec_plane.set("custom (自定义法向 nx,ny,nz)")
                if isinstance(n, (list, tuple)):
                    self.sec_custom_vec.set(", ".join(f"{x:g}" for x in n))
            self.sec_offset.set(f"{s.get('offset', 0.0):g}")
            self._suppress_slider_cb = True
            self.var_3d_sec_slider.set(float(s.get("offset", 0.0)))
            self.var_3d_sec_lbl.set(f"{float(s.get('offset', 0.0)):+.1f} mm")
            self._suppress_slider_cb = False
            self._draw_interactive_overlays()
            self.canvas_2d.draw_idle()

    def _preset_half_section(self) -> None:
        self.sections_data = [s for s in self.sections_data if s.get("replace") != "front"]
        self.sections_data.append({
            "name": "A",
            "mode": "half",
            "half_side": "right",
            "normal": "front",
            "offset": 0.0,
            "replace": "front",
            "mark_on": "top",
            "hidden": False,
            "label": "A-A (主视右半剖)",
        })
        self.active_section_idx = len(self.sections_data) - 1
        self._sync_section_tree()
        self._refresh_3d_canvas()
        self.refresh_2d_preview(preserve_zoom=False)

    def _preset_stepped_section(self) -> None:
        name = self.sec_name.get().strip() or "B"
        self.sections_data.append({
            "name": name,
            "mode": "stepped",
            "normal": "front",
            "offset": 0.0,
            "step_offset2": 25.0,
            "step_split_u": 12.0,
            "replace": None,
            "mark_on": "top",
            "hidden": False,
            "label": f"{name}-{name} (阶梯剖)",
        })
        self.active_section_idx = len(self.sections_data) - 1
        if len(name) == 1 and "A" <= name.upper() < "Z":
            self.sec_name.set(chr(ord(name.upper()) + 1))
        self._sync_section_tree()
        self._refresh_3d_canvas()
        self.refresh_2d_preview(preserve_zoom=False)

    def _on_del_section(self) -> None:
        sel = self.tree_sec.selection()
        if not sel:
            return
        indices = sorted([self.tree_sec.index(item) for item in sel], reverse=True)
        for idx in indices:
            if 0 <= idx < len(self.sections_data):
                self.sections_data.pop(idx)
        self.active_section_idx = max(0, len(self.sections_data) - 1)
        self._sync_section_tree()
        self._refresh_3d_canvas()
        self.refresh_2d_preview(preserve_zoom=True)

    def _on_clear_sections(self) -> None:
        self.sections_data.clear()
        self.active_section_idx = 0
        self._sync_section_tree()
        self._refresh_3d_canvas()
        self.refresh_2d_preview(preserve_zoom=True)

    def _sync_section_tree(self) -> None:
        for item in self.tree_sec.get_children():
            self.tree_sec.delete(item)
        for s in self.sections_data:
            n_val = s.get("normal", "front")
            n_str = n_val if isinstance(n_val, str) else ",".join(f"{x:.2f}" for x in n_val)
            place = f"替换 {s['replace']}" if s.get("replace") else "独立视图"
            self.tree_sec.insert(
                "",
                tk.END,
                values=(
                    f"{s.get('name', 'A')}-{s.get('name', 'A')}",
                    s.get("mode", "full"),
                    n_str,
                    f"{s.get('offset', 0):+.1f}",
                    place,
                    "开" if s.get("hidden") else "关",
                ),
            )

    def _on_add_custom(self) -> None:
        try:
            name = self.cus_name.get().strip() or f"V{len(self.custom_views_data) + 1}"
            label = self.cus_label.get().strip()
            method = self.cus_method.get()
            cv: Dict[str, Any] = {"name": name}
            if label:
                cv["label"] = label

            if method == "preset":
                cv["dir"] = self.cus_preset.get().split()[0].strip()
            elif method == "spherical":
                cv["azimuth_deg"] = float(self.cus_az.get().strip() or "-38")
                cv["elevation_deg"] = float(self.cus_el.get().strip() or "24")
                cv["roll_deg"] = float(self.cus_roll.get().strip() or "0")
            else:
                cv["dir"] = self._parse_vec_str(self.cus_vec.get())
                cv["roll_deg"] = float(self.cus_roll.get().strip() or "0")

            hid_bool = _choice_to_bool(self.cus_hidden.get())
            if hid_bool is not None:
                cv["hidden"] = hid_bool

            arrow_on = self.cus_arrow_on.get().strip()
            if arrow_on and arrow_on != "不标注":
                cv["mark_arrow_on"] = arrow_on

            self.custom_views_data.append(cv)
            self._sync_custom_tree()
            self._refresh_3d_canvas()
            self.refresh_2d_preview(preserve_zoom=False)
        except Exception as e:
            messagebox.showerror("自定义视图参数错误", str(e))

    def _on_del_custom(self) -> None:
        sel = self.tree_cus.selection()
        if not sel:
            return
        indices = sorted([self.tree_cus.index(item) for item in sel], reverse=True)
        for idx in indices:
            if 0 <= idx < len(self.custom_views_data):
                self.custom_views_data.pop(idx)
        self._sync_custom_tree()
        self._refresh_3d_canvas()
        self.refresh_2d_preview(preserve_zoom=True)

    def _on_clear_customs(self) -> None:
        self.custom_views_data.clear()
        self._sync_custom_tree()
        self._refresh_3d_canvas()
        self.refresh_2d_preview(preserve_zoom=True)

    def _sync_custom_tree(self) -> None:
        for item in self.tree_cus.get_children():
            self.tree_cus.delete(item)
        for c in self.custom_views_data:
            if "azimuth_deg" in c or "elevation_deg" in c:
                spec_s = f"方位{c.get('azimuth_deg', 0):g}°, 仰角{c.get('elevation_deg', 0):g}°"
            else:
                d = c.get("dir", "iso")
                spec_s = d if isinstance(d, str) else "(" + ",".join(f"{x:g}" for x in d) + ")"
            self.tree_cus.insert(
                "",
                tk.END,
                values=(
                    c.get("name", ""),
                    c.get("label") or "(自动)",
                    spec_s,
                    _bool_to_choice(c.get("hidden")),
                ),
            )

    def collect_config(self) -> Dict[str, Any]:
        views = [k for k, _ in STD_VIEW_ITEMS if self.std_view_vars[k].get()]
        hidden_per_view: Dict[str, bool] = {}
        for k, hv in self.std_hidden_vars.items():
            b = _choice_to_bool(hv.get())
            if b is not None:
                hidden_per_view[k] = b

        iso_hid_choice = _choice_to_bool(self.var_iso_hidden.get())
        iso_hidden_bool = bool(self.var_global_hidden.get()) if iso_hid_choice is None else iso_hid_choice
        iso_dir_key = self.var_iso_preset.get().split()[0].strip()

        sc_raw = self.var_scale.get().strip().lower()
        if sc_raw == "auto":
            sc_val: Any = "auto"
        elif ":" in sc_raw:
            a, b = sc_raw.split(":", 1)
            sc_val = float(a) / float(b)
        else:
            sc_val = float(sc_raw)

        cfg = merge_config({
            "input": self.current_model_path,
            "projection": self.var_projection.get(),
            "views": views,
            "include_isometric": bool(self.var_include_iso.get()),
            "iso_dir": iso_dir_key,
            "iso_hidden": iso_hidden_bool,
            "front_sight": self._parse_vec_str(self.var_front_sight.get()),
            "up_dir": self._parse_vec_str(self.var_up_dir.get()),
            "hidden_lines": bool(self.var_global_hidden.get()),
            "hidden_per_view": hidden_per_view,
            "center_lines": bool(self.var_centerlines.get()),
            "tangent_edges": bool(self.var_tangent.get()),
            "label_standard_views": bool(self.var_label_std.get()),
            "overall_dimensions": bool(self.var_overall_dims.get()),
            "paper": self.var_paper.get().strip(),
            "scale": sc_val,
            "hlr_mode": self.var_hlr.get().strip(),
            "sections": list(self.sections_data),
            "custom_views": list(self.custom_views_data),
            "view_offsets": dict(self.view_offsets),
            "title_block": {k: v.get().strip() for k, v in self.tb_vars.items()},
        })
        return cfg

    # ------------------------------------------------------------------
    # 模型加载、预览生成与导出
    # ------------------------------------------------------------------
    def _on_open_model(self) -> None:
        path = filedialog.askopenfilename(
            title="选择 3D 数模文件 (也支持直接从文件夹拖入窗口)",
            filetypes=[
                ("3D CAD 数模文件", "*.step *.stp *.iges *.igs *.brep *.brp *.stl"),
                ("STEP 文件", "*.step *.stp"),
                ("IGES 文件", "*.iges *.igs"),
                ("STL 网格", "*.stl"),
                ("JSON 配置文件", "*.json"),
                ("全部文件", "*.*"),
            ],
        )
        if path:
            self._handle_incoming_file(path, auto_preview=True)

    def _load_sample(self, sample_key: str) -> None:
        target = _find_bundled_resource("samples", f"{sample_key}.step")
        if not os.path.isfile(target):
            from generate_samples import generate_all_samples
            writable_samples = os.path.join(tempfile.gettempdir(), "cad3d2d_samples")
            generate_all_samples(writable_samples)
            target = os.path.join(writable_samples, f"{sample_key}.step")
        title_map = {
            "flange_housing": "阶梯法兰轴承座",
            "slotted_bracket": "非对称底槽支座",
        }
        self.view_offsets.clear()
        if sample_key in title_map:
            self.tb_vars["part_name"].set(title_map[sample_key])
        self._load_model_file(target, auto_preview=True)

    def _load_model_file(self, path: str, auto_preview: bool = True) -> None:
        try:
            self.var_status.set(f"正在读取 3D 数模: {os.path.basename(path)} ...")
            self.root.update_idletasks()
            shape = load_3d_model(path)
            bmin, bmax = get_bounding_box(shape)
            dx, dy, dz = bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2]
            diag = max(dx, dy, dz, 1.0)
            wf = sample_wireframe_3d(shape, deflection=max(0.25, diag * 0.008))

            self.current_model_path = path
            self.loaded_shape = shape
            self.model_bbox = (bmin, bmax)
            self.wireframe_3d = wf
            half_span = round(0.6 * diag, 1)
            self.scale_3d_sec.configure(from_=-half_span, to=half_span)

            self.var_model_info.set(
                f"📄 {os.path.basename(path)}   |   尺寸: {dx:.1f} × {dy:.1f} × {dz:.1f} mm"
            )
            self._refresh_3d_canvas()
            if auto_preview:
                self.refresh_2d_preview(preserve_zoom=False)
        except Exception as e:
            messagebox.showerror("模型读取失败", str(e))
            self.var_status.set(f"模型读取失败: {e}")

    def _refresh_3d_canvas(self) -> None:
        if not self.wireframe_3d:
            return
        try:
            frame = ModelFrame(
                self._parse_vec_str(self.var_front_sight.get()),
                self._parse_vec_str(self.var_up_dir.get()),
            )
            bmin, bmax = self.model_bbox
            ctr = m3.scale(m3.add(bmin, bmax), 0.5)

            sec_planes = []
            for s in self.sections_data:
                rep = s.get("replace")
                spec = rep if rep else s.get("normal", "front")
                _, _, n = frame.resolve_view_axes(spec)
                orig = m3.add(ctr, m3.scale(n, float(s.get("offset", 0.0))))
                sec_planes.append((s.get("name", "A"), orig, n))

            cus_sights = []
            if self.var_include_iso.get():
                iso_k = self.var_iso_preset.get().split()[0].strip()
                _, _, sd_iso = frame.resolve_view_axes(iso_k)
                cus_sights.append(("立体图", sd_iso))
            for c in self.custom_views_data:
                if "azimuth_deg" in c or "elevation_deg" in c:
                    sd, _ = frame.spherical_to_sight_up(
                        float(c.get("azimuth_deg", 35)), float(c.get("elevation_deg", 25))
                    )
                else:
                    _, _, sd = frame.resolve_view_axes(c.get("dir", "iso"))
                cus_sights.append((c.get("name", "V"), sd))

            render_3d_wireframe_preview(
                self.ax_3d,
                self.wireframe_3d,
                self.model_bbox,
                section_planes=sec_planes,
                custom_sights=cus_sights,
            )
            self.canvas_3d.draw_idle()
        except Exception:
            pass

    def refresh_2d_preview(self, preserve_zoom: bool = False) -> None:
        if self._busy:
            return
        if self.loaded_shape is None:
            messagebox.showwarning("提示", "请先拖入或打开一个 3D 数模文件。")
            return

        try:
            cfg = self.collect_config()
        except Exception as e:
            messagebox.showerror("配置参数有误", str(e))
            return

        if not cfg["views"] and not cfg["include_isometric"] and not cfg["sections"] and not cfg["custom_views"]:
            messagebox.showwarning("提示", "请至少勾选一个基本视图、立体视图或自定义视图/剖视图。")
            return

        saved_limits = None
        if preserve_zoom and self.current_layout is not None:
            saved_limits = (self.ax_2d.get_xlim(), self.ax_2d.get_ylim())

        self._busy = True
        self.btn_generate.configure(state=tk.DISABLED)
        self.var_status.set("正在执行 OpenCascade HLR 精确消隐投影与剖面计算...")

        def worker():
            try:
                layout = build_all_views_and_layout(cfg, preloaded_shape=self.loaded_shape)
                self.root.after(0, lambda: self._on_layout_ready(layout, saved_limits))
            except Exception as exc:
                err_msg = str(exc)
                self.root.after(0, lambda: self._on_layout_error(err_msg))

        threading.Thread(target=worker, daemon=True).start()

    def _on_layout_ready(
        self, layout: SheetLayout, saved_limits: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None
    ) -> None:
        self._busy = False
        self.btn_generate.configure(state=tk.NORMAL)
        self.current_layout = layout
        self._redraw_existing_layout(preserve_zoom=False, explicit_limits=saved_limits)
        self._refresh_3d_canvas()
        sec_tip = " | 提示: 可直接用鼠标拖动橙色剖切线调整剖面位置！" if self.sections_data else ""
        self.var_status.set(
            f"✅ 生成完成 | 图幅: {layout.paper_name} | 比例: {format_scale_ratio(layout.scale)} | "
            f"共 {len(layout.placed_views)} 个视图（含立体图）{sec_tip}"
        )

    def _on_layout_error(self, msg: str) -> None:
        self._busy = False
        self.btn_generate.configure(state=tk.NORMAL)
        self.var_status.set(f"❌ 转换出错: {msg}")
        messagebox.showerror("投影计算失败", msg)

    def _redraw_existing_layout(
        self,
        preserve_zoom: bool = False,
        explicit_limits: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None,
    ) -> None:
        if self.current_layout is None:
            return
        limits = explicit_limits
        if limits is None and preserve_zoom:
            limits = (self.ax_2d.get_xlim(), self.ax_2d.get_ylim())

        dark = bool(self.var_dark_theme.get())
        self.fig_2d.patch.set_facecolor("#141820" if dark else "#FFFFFF")
        self._overlay_artists.clear()
        render_sheet_to_axes(self.ax_2d, self.current_layout, dark_cad_theme=dark)
        if limits is not None:
            self.ax_2d.set_xlim(limits[0])
            self.ax_2d.set_ylim(limits[1])
        self._draw_interactive_overlays()
        self.canvas_2d.draw_idle()

    def _on_export(self, fmt: str) -> None:
        if self.current_layout is None:
            messagebox.showwarning("提示", "请先生成 2D 工程图后再导出。")
            return
        base_stem = os.path.splitext(os.path.basename(self.current_model_path or "drawing"))[0]
        ext = f".{fmt}"
        ft = [("AutoCAD DWG 图纸", "*.dwg")] if fmt == "dwg" else [("AutoCAD DXF 图纸", "*.dxf")]
        out_path = filedialog.asksaveasfilename(
            title=f"导出 AutoCAD {fmt.upper()} 工程图",
            initialfile=f"{base_stem}_2d{ext}",
            defaultextension=ext,
            filetypes=ft,
        )
        if not out_path:
            return
        try:
            self.var_status.set(f"正在导出 {out_path} ...")
            self.root.update_idletasks()
            info = export_drawing(self.current_layout, out_path)
            if fmt == "dwg" and "dwg" in info:
                msg = f"已成功导出原生 AutoCAD DWG 文件：\n{info['dwg']}\n\n转换引擎：{info.get('dwg_backend', '')}"
            else:
                msg = f"已成功导出 AutoCAD DXF 文件：\n{info['dxf']}"
            self.var_status.set(f"✅ 导出成功: {out_path}")
            messagebox.showinfo("导出成功", msg)
        except Exception as e:
            messagebox.showerror("导出提示", str(e))
            self.var_status.set(f"导出提示: {e}")

    def _on_export_image(self) -> None:
        if self.current_layout is None:
            messagebox.showwarning("提示", "请先生成 2D 工程图后再导出图像。")
            return
        base_stem = os.path.splitext(os.path.basename(self.current_model_path or "drawing"))[0]
        out_path = filedialog.asksaveasfilename(
            title="导出高清预览图 / PDF / SVG",
            initialfile=f"{base_stem}_sheet.png",
            defaultextension=".png",
            filetypes=[("PNG 高清图片", "*.png"), ("PDF 矢量工程图", "*.pdf"), ("SVG 矢量图", "*.svg")],
        )
        if not out_path:
            return
        save_sheet_preview(self.current_layout, out_path, dark_cad_theme=bool(self.var_dark_theme.get()))
        self.var_status.set(f"✅ 已保存预览: {out_path}")
        messagebox.showinfo("导出成功", f"已保存至：\n{out_path}")

    def _on_export_json(self) -> None:
        try:
            cfg = self.collect_config()
        except Exception as e:
            messagebox.showerror("配置错误", str(e))
            return
        path = filedialog.asksaveasfilename(
            title="保存 JSON 转换配置",
            initialfile="drawing_config.json",
            defaultextension=".json",
            filetypes=[("JSON 配置文件", "*.json")],
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            self.var_status.set(f"✅ 配置已保存: {path}")

    def _on_import_json(self) -> None:
        path = filedialog.askopenfilename(title="导入 JSON 配置文件", filetypes=[("JSON 配置文件", "*.json")])
        if path:
            self._load_json_config_path(path)

    def _load_json_config_path(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            cfg = merge_config(raw)
            self.var_projection.set(cfg.get("projection", "first"))
            self.var_global_hidden.set(bool(cfg.get("hidden_lines", True)))
            self.var_include_iso.set(bool(cfg.get("include_isometric", True)))
            iso_k = str(cfg.get("iso_dir", "iso"))
            for pk, plabel in ISO_PRESET_ITEMS:
                if pk == iso_k:
                    self.var_iso_preset.set(plabel)
                    break
            self.var_iso_hidden.set("开启虚线" if cfg.get("iso_hidden") else "关闭虚线")

            self._set_std_views(cfg.get("views", ["front", "top", "left"]), bool(cfg.get("include_isometric", True)))
            hpv = cfg.get("hidden_per_view") or {}
            for k, hv in self.std_hidden_vars.items():
                hv.set(_bool_to_choice(hpv.get(k)))

            self.var_centerlines.set(bool(cfg.get("center_lines", True)))
            self.var_tangent.set(bool(cfg.get("tangent_edges", False)))
            self.var_label_std.set(bool(cfg.get("label_standard_views", False)))
            self.var_overall_dims.set(bool(cfg.get("overall_dimensions", False)))
            self.var_paper.set(str(cfg.get("paper", "auto")))
            sc = cfg.get("scale", "auto")
            self.var_scale.set("auto" if sc == "auto" else format_scale_ratio(float(sc)))
            self.var_hlr.set(cfg.get("hlr_mode", "exact"))
            self.var_front_sight.set(", ".join(f"{x:g}" for x in cfg.get("front_sight", [0, 1, 0])))
            self.var_up_dir.set(", ".join(f"{x:g}" for x in cfg.get("up_dir", [0, 0, 1])))

            for k, sv in self.tb_vars.items():
                if k in cfg["title_block"]:
                    sv.set(cfg["title_block"][k])

            self.sections_data = list(cfg.get("sections") or [])
            self.custom_views_data = list(cfg.get("custom_views") or [])
            self.view_offsets = dict(cfg.get("view_offsets") or {})
            self._sync_section_tree()
            self._sync_custom_tree()

            inp = cfg.get("input", "")
            if inp:
                cand = inp if os.path.isabs(inp) else _find_bundled_resource(inp)
                if os.path.isfile(cand):
                    self._load_model_file(cand, auto_preview=True)
                    return
            if self.loaded_shape is not None:
                self.refresh_2d_preview(preserve_zoom=False)
        except Exception as e:
            messagebox.showerror("配置导入失败", str(e))


def launch_gui() -> None:
    # 支持自动化打包验收自检参数: CAD3DTo2D.exe --self-test <report_json_path>
    if len(sys.argv) >= 3 and sys.argv[1] == "--self-test":
        report_path = sys.argv[2]
        root = tk.Tk()
        root.withdraw()
        app = CAD3DTo2DApp(root)
        sample_p = _find_bundled_resource("samples", "flange_housing.step")
        app._load_model_file(sample_p, auto_preview=False)
        # 验证新增剖切控制线模拟拖动（磁吸到定位销孔 Y=+25mm 处！）
        app._start_interactive_section("front", "top", auto_refresh=False)
        cfg = app.collect_config()
        lay = build_all_views_and_layout(cfg, preloaded_shape=app.loaded_shape)
        app._on_layout_ready(lay)
        # 验证交互式剖切控制柄生成与模拟鼠标拖动偏移
        assert len(app._section_handles_meta) >= 1, "未生成可视化剖切拖动手柄"
        meta = app._section_handles_meta[0]
        pv_ref = meta["pv_ref"]
        app._sec_drag_state = {"meta": meta, "drag_kind": "offset1", "moved": True}
        target_y_sheet = (meta["vc"] + 25.0 * meta["an"][1]) * pv_ref.scale + pv_ref.oy
        target_x_sheet = meta["uc"] * pv_ref.scale + pv_ref.ox
        app._apply_section_drag_motion(target_x_sheet, target_y_sheet)
        app._sec_drag_state = None
        cfg2 = app.collect_config()
        lay2 = build_all_views_and_layout(cfg2, preloaded_shape=app.loaded_shape)
        app._on_layout_ready(lay2)
        app.canvas_2d.draw()
        app.canvas_3d.draw()

        test_dxf = os.path.splitext(report_path)[0] + "_selftest.dxf"
        export_drawing(lay2, test_dxf)
        has_iso = any("立体" in pv.view.title or "轴测" in pv.view.title for pv in lay2.placed_views)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "status": "ok",
                    "dnd_enabled": app.dnd_enabled,
                    "has_default_stereo_view": has_iso,
                    "dragged_section_offset_mm": app.sections_data[0]["offset"],
                    "views_rendered": len(lay2.placed_views),
                    "paper": lay2.paper_name,
                    "dxf_size": os.path.getsize(test_dxf),
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
        root.destroy()
        return

    startup_arg = sys.argv[1] if (len(sys.argv) >= 2 and os.path.isfile(sys.argv[1])) else None
    root = tk.Tk()
    CAD3DTo2DApp(root, startup_file=startup_arg)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
