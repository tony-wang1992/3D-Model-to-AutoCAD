"""自动化编译打包脚本：
生成两套开箱即用的 Windows EXE 成品至 release/ 目录：
  1. release/CAD3DTo2D_单文件版.exe          : 独立单文件 EXE（内置测试数模，复制到任意位置双击即用）
  2. release/CAD3DTo2D_绿色免安装版/         : 秒开目录版（含 GUI 窗口版 CAD3DTo2D.exe 与命令行版 CAD3DTo2D_CLI.exe）
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import OCP
import pefile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from build_tools.make_icon import generate_cad_icon


def collect_exact_ocp_dlls() -> list[tuple[str, str]]:
    """通过 PE 导入表递归闭包分析，精确收集 OCP.pyd 所需的全部 cadquery_ocp.libs 与 vtk.libs 动态库，
    剔除未使用的近 185MB 冗余 VTK 模块，既保证 100% 零缺库又显著减小 EXE 体积。
    """
    ocp_dir = os.path.dirname(OCP.__file__)
    site_pkgs = os.path.dirname(ocp_dir)
    ocp_libs_dir = os.path.join(site_pkgs, "cadquery_ocp.libs")
    vtk_libs_dir = os.path.join(site_pkgs, "vtk.libs")
    np_libs_dir = os.path.join(site_pkgs, "numpy.libs")

    dll_index: dict[str, tuple[str, str]] = {}
    for folder, target_sub in (
        (ocp_libs_dir, "cadquery_ocp.libs"),
        (vtk_libs_dir, "vtk.libs"),
    ):
        if os.path.isdir(folder):
            for fn in os.listdir(folder):
                if fn.lower().endswith(".dll"):
                    dll_index[fn.lower()] = (os.path.join(folder, fn), target_sub)

    pyd_files = [os.path.join(ocp_dir, f) for f in os.listdir(ocp_dir) if f.lower().endswith(".pyd")]
    visited: dict[str, tuple[str, str]] = {}
    queue = list(pyd_files)

    # cadquery_ocp.libs 体积较小，全部纳入确保 STEP/IGES 全部数据交换组件齐备
    if os.path.isdir(ocp_libs_dir):
        for fn in os.listdir(ocp_libs_dir):
            if fn.lower().endswith(".dll"):
                full = os.path.join(ocp_libs_dir, fn)
                visited[full] = (full, "cadquery_ocp.libs")
                queue.append(full)

    while queue:
        cur = queue.pop()
        try:
            pe = pefile.PE(cur, fast_load=True)
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
            if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
                for entry in pe.DIRECTORY_ENTRY_IMPORT:
                    dname = entry.dll.decode("utf-8", errors="ignore").lower()
                    if dname in dll_index:
                        full_p, sub_name = dll_index[dname]
                        if full_p not in visited:
                            visited[full_p] = (full_p, sub_name)
                            queue.append(full_p)
        except Exception:
            continue

    items = list(visited.values())
    if os.path.isdir(np_libs_dir):
        for fn in os.listdir(np_libs_dir):
            if fn.lower().endswith(".dll"):
                items.append((os.path.join(np_libs_dir, fn), "numpy.libs"))
    return items


def write_spec_file(spec_path: str, dll_datas: list[tuple[str, str]], ico_path: str) -> None:
    hidden = [
        "OCP",
        "OCP.OCP",
        "OCP.Bnd",
        "OCP.BRep",
        "OCP.BRepAdaptor",
        "OCP.BRepAlgoAPI",
        "OCP.BRepBndLib",
        "OCP.BRepBuilderAPI",
        "OCP.BRepLib",
        "OCP.BRepMesh",
        "OCP.BRepPrimAPI",
        "OCP.BRepTools",
        "OCP.GCPnts",
        "OCP.GeomAbs",
        "OCP.gp",
        "OCP.HLRAlgo",
        "OCP.HLRBRep",
        "OCP.IFSelect",
        "OCP.IGESControl",
        "OCP.ShapeUpgrade",
        "OCP.STEPControl",
        "OCP.StlAPI",
        "OCP.TopAbs",
        "OCP.TopExp",
        "OCP.TopoDS",
        "ezdxf",
        "matplotlib.backends.backend_tkagg",
        "matplotlib.backends.backend_agg",
        "matplotlib.backends.backend_pdf",
        "matplotlib.backends.backend_svg",
        "mpl_toolkits.mplot3d",
        "cad_proj.win_dnd",
        "generate_samples",
        "gui",
    ]
    excludes = [
        "vtk",
        "vtkmodules",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "wx",
        "IPython",
        "pytest",
    ]

    rthook = os.path.join(ROOT, "build_tools", "rthook_ocp.py")
    gui_entry = os.path.join(ROOT, "gui.py")
    cli_entry = os.path.join(ROOT, "main.py")

    app_datas = list(dll_datas) + [
        (os.path.join(ROOT, "samples", "flange_housing.step"), "samples"),
        (os.path.join(ROOT, "samples", "slotted_bracket.step"), "samples"),
        (os.path.join(ROOT, "examples", "example_config.json"), "examples"),
        (ico_path, "assets"),
    ]

    spec_code = f"""# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ezdxf_datas = collect_data_files("ezdxf")
ocp_bins = collect_dynamic_libs("OCP")

common_datas = {app_datas!r} + ezdxf_datas
common_hidden = {hidden!r}
common_excludes = {excludes!r}

a_gui = Analysis(
    [{gui_entry!r}],
    pathex=[{ROOT!r}],
    binaries=ocp_bins,
    datas=common_datas,
    hiddenimports=common_hidden,
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[{rthook!r}],
    excludes=common_excludes,
    noarchive=False,
    optimize=0,
)
pyz_gui = PYZ(a_gui.pure)

a_cli = Analysis(
    [{cli_entry!r}],
    pathex=[{ROOT!r}],
    binaries=ocp_bins,
    datas=common_datas,
    hiddenimports=common_hidden,
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[{rthook!r}],
    excludes=common_excludes,
    noarchive=False,
    optimize=0,
)
pyz_cli = PYZ(a_cli.pure)

# 1. 绿色免安装目录版（秒开 GUI + 共享底层引擎的 CLI 命令行工具）
exe_gui_dir = EXE(
    pyz_gui,
    a_gui.scripts,
    [],
    exclude_binaries=True,
    name="CAD3DTo2D",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon={ico_path!r},
)

exe_cli_dir = EXE(
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="CAD3DTo2D_CLI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    icon={ico_path!r},
)

coll = COLLECT(
    exe_gui_dir,
    a_gui.binaries,
    a_gui.datas,
    exe_cli_dir,
    a_cli.binaries,
    a_cli.datas,
    strip=False,
    upx=False,
    name="CAD3DTo2D_绿色免安装版",
)

# 2. 独立单文件版 EXE（单文件内置全部引擎与测试样件，随处双击即用）
exe_onefile = EXE(
    pyz_gui,
    a_gui.scripts,
    a_gui.binaries,
    a_gui.datas,
    [],
    name="CAD3DTo2D_单文件版",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon={ico_path!r},
)
"""
    with open(spec_path, "w", encoding="utf-8") as f:
        f.write(spec_code)


def main() -> None:
    t0 = time.time()
    ico_path = generate_cad_icon(os.path.join(ROOT, "assets", "app_icon.ico"))
    print(f"[1/4] 图标已生成: {ico_path}")

    dll_datas = collect_exact_ocp_dlls()
    print(f"[2/4] 已收集精确动态库闭包: 共 {len(dll_datas)} 个 DLL 文件")

    spec_path = os.path.join(ROOT, "CAD3DTo2D.spec")
    write_spec_file(spec_path, dll_datas, ico_path)

    release_dir = os.path.join(ROOT, "release")
    build_dir = os.path.join(ROOT, "build", "pyi_work")
    if os.path.isdir(release_dir):
        shutil.rmtree(release_dir)
    os.makedirs(release_dir, exist_ok=True)

    pyinstaller_exe = os.path.join(ROOT, ".venv", "Scripts", "pyinstaller.exe")
    print("[3/4] 正在调用 PyInstaller 编译绿色目录版与独立单文件版 EXE ...")
    subprocess.run(
        [
            pyinstaller_exe,
            "--noconfirm",
            "--clean",
            "--distpath",
            release_dir,
            "--workpath",
            build_dir,
            spec_path,
        ],
        check=True,
        cwd=ROOT,
    )

    # 在绿色免安装版根目录同步放置 samples / examples / 使用说明，方便用户直接查看与命令行调用
    portable_dir = os.path.join(release_dir, "CAD3DTo2D_绿色免安装版")
    shutil.copytree(os.path.join(ROOT, "samples"), os.path.join(portable_dir, "samples"), dirs_exist_ok=True)
    shutil.copytree(os.path.join(ROOT, "examples"), os.path.join(portable_dir, "examples"), dirs_exist_ok=True)
    shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(portable_dir, "使用说明_README.md"))

    onefile_exe = os.path.join(release_dir, "CAD3DTo2D_单文件版.exe")
    gui_exe = os.path.join(portable_dir, "CAD3DTo2D.exe")
    cli_exe = os.path.join(portable_dir, "CAD3DTo2D_CLI.exe")

    dt = time.time() - t0
    print(f"[4/4] 打包全部完成！耗时 {dt:.1f}s")
    print(f"  - 单文件版 EXE : {onefile_exe} ({os.path.getsize(onefile_exe)/(1024*1024):.1f} MB)")
    print(f"  - 绿色版 GUI   : {gui_exe}")
    print(f"  - 绿色版 CLI   : {cli_exe}")


if __name__ == "__main__":
    main()
