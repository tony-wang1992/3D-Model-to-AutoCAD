"""PyInstaller 运行时预加载钩子：
确保冻结 EXE 环境下 OpenCascade (OCP) 所需的 cadquery_ocp.libs、vtk.libs、numpy.libs
目录均已存在并注册到 Windows DLL 搜索路径中，防止 OCP/__init__.py 中无条件 os.add_dll_directory 报错。
"""
import multiprocessing
import os
import sys

multiprocessing.freeze_support()

base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(sys.executable))
for sub in ("", "cadquery_ocp.libs", "vtk.libs", "numpy.libs", "OCP"):
    d = os.path.join(base, sub) if sub else base
    if sub in ("cadquery_ocp.libs", "vtk.libs"):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
    if os.path.isdir(d) and hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(d)
        except Exception:
            pass
