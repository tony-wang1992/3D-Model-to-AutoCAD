"""Windows 原生文件拖放 (WM_DROPFILES) 纯 ctypes 封装：
零第三方二进制依赖，完美兼容 64 位 Windows 10/11 与 PyInstaller 单文件/目录版 EXE。
支持将资源管理器中的 .step/.stp/.iges/.igs/.brep/.stl/.json 文件直接拖入窗口任意区域打开。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import tkinter as tk
from typing import Callable, List

WM_DROPFILES = 0x0233
WM_COPYGLOBALDATA = 0x0049
GWL_WNDPROC = -4
MSGFLT_ALLOW = 1

# 保持全局回调引用，防止被 Python 垃圾回收导致窗口消息回调崩溃
_WNDPROC_REFS: list = []


def enable_file_drop(root: tk.Tk, on_drop_files: Callable[[List[str]], None]) -> bool:
    """为 Tkinter 主窗口启用 Windows 原生文件拖放。"""
    if sys.platform != "win32":
        return False
    try:
        root.update_idletasks()
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32

        LRESULT = ctypes.c_ssize_t
        WNDPROC_TYPE = ctypes.WINFUNCTYPE(
            LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )

        shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
        shell32.DragAcceptFiles.restype = None

        shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        shell32.DragQueryFileW.restype = wintypes.UINT

        shell32.DragFinish.argtypes = [wintypes.HANDLE]
        shell32.DragFinish.restype = None

        SetWindowLongPtrW = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, WNDPROC_TYPE]
        SetWindowLongPtrW.restype = ctypes.c_void_p

        CallWindowProcW = user32.CallWindowProcW
        CallWindowProcW.argtypes = [
            ctypes.c_void_p,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        CallWindowProcW.restype = LRESULT

        ChangeWindowMessageFilterEx = getattr(user32, "ChangeWindowMessageFilterEx", None)
        if ChangeWindowMessageFilterEx is not None:
            ChangeWindowMessageFilterEx.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.DWORD, ctypes.c_void_p]
            ChangeWindowMessageFilterEx.restype = wintypes.BOOL

        # 同时挂载外层顶层窗口 wm_frame 与内层客户区 winfo_id，确保拖到窗口任意控件上均生效
        hwnds: list[int] = []
        try:
            frame_str = root.wm_frame()
            if frame_str and frame_str != "0x0":
                hwnds.append(int(frame_str, 16))
        except Exception:
            pass
        inner_id = int(root.winfo_id())
        if inner_id and inner_id not in hwnds:
            hwnds.append(inner_id)

        for hwnd in hwnds:
            if ChangeWindowMessageFilterEx is not None:
                ChangeWindowMessageFilterEx(hwnd, WM_DROPFILES, MSGFLT_ALLOW, None)
                ChangeWindowMessageFilterEx(hwnd, WM_COPYGLOBALDATA, MSGFLT_ALLOW, None)

            shell32.DragAcceptFiles(hwnd, True)
            old_proc_holder: list[ctypes.c_void_p] = [ctypes.c_void_p(0)]

            def _make_proc(prev_holder):
                def _wnd_proc(h_wnd, msg, w_param, l_param):
                    if msg == WM_DROPFILES:
                        hdrop = wintypes.HANDLE(w_param)
                        count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                        paths: List[str] = []
                        for i in range(count):
                            ch_len = shell32.DragQueryFileW(hdrop, i, None, 0)
                            buf = ctypes.create_unicode_buffer(ch_len + 2)
                            shell32.DragQueryFileW(hdrop, i, buf, ch_len + 2)
                            if buf.value:
                                paths.append(buf.value)
                        shell32.DragFinish(hdrop)
                        if paths:
                            root.after(15, lambda p=paths: on_drop_files(p))
                        return 0
                    return CallWindowProcW(prev_holder[0], h_wnd, msg, w_param, l_param)

                return WNDPROC_TYPE(_wnd_proc)

            cb = _make_proc(old_proc_holder)
            prev = SetWindowLongPtrW(hwnd, GWL_WNDPROC, cb)
            old_proc_holder[0] = prev
            _WNDPROC_REFS.append((hwnd, cb, prev))

        return bool(hwnds)
    except Exception:
        return False
