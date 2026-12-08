"""生成标准测试用三维机械零件 STEP 数模：
1. samples/flange_housing.step : 阶梯内孔法兰轴承座（含沉孔、通孔、横向油孔、螺栓孔，适合测试虚线、全剖、半剖、阶梯剖）
2. samples/slotted_bracket.step : 非对称底槽立板支座（含底部暗槽、偏置凸台通孔、单侧加强肋，适合测试主/俯/左/右视图正交对应及斜视图）
"""
from __future__ import annotations

import math
import os

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer


def _fuse(a, b):
    op = BRepAlgoAPI_Fuse(a, b)
    if hasattr(op, "Build"):
        op.Build()
    return op.Shape()


def _cut(a, b):
    op = BRepAlgoAPI_Cut(a, b)
    if hasattr(op, "Build"):
        op.Build()
    return op.Shape()


def save_step(shape, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    writer = STEPControl_Writer()
    writer.Transfer(shape, STEPControl_AsIs)
    status = writer.Write(path)
    if int(status) != 1:
        raise RuntimeError(f"写入 STEP 失败: {path}")
    return path


def make_flange_housing():
    """阶梯内孔法兰轴承座 (外径 Ø108, 总高 58mm)：
    - 底盘法兰 Ø108 × 14
    - 主体圆筒 Ø62 × 58
    - 内部阶梯沉孔：上部 Ø42 深 22，下部贯通内孔 Ø26
    - 底面环形减重暗槽 / 止口 Ø74 × 深 4
    - 法兰均布 4×Ø11 安装通孔（中心圆 Ø84，位于 X/Y 轴）
    - 右侧横向注油孔 Ø8（沿 +X 轴贯通筒壁）
    """
    ax_z = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))
    flange = BRepPrimAPI_MakeCylinder(ax_z, 54.0, 14.0).Shape()
    barrel = BRepPrimAPI_MakeCylinder(ax_z, 31.0, 58.0).Shape()
    body = _fuse(flange, barrel)

    # 贯通主内孔 Ø26
    through_bore = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -1), gp_Dir(0, 0, 1)), 13.0, 62.0).Shape()
    body = _cut(body, through_bore)

    # 上部轴承阶梯沉孔 Ø42（Z: 36 -> 59）
    upper_cbore = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 36.0), gp_Dir(0, 0, 1)), 21.0, 25.0).Shape()
    body = _cut(body, upper_cbore)

    # 底部止口暗槽 Ø68 深 4（在外部主/左视图中表现为典型内部虚线台阶！）
    bottom_recess = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -1.0), gp_Dir(0, 0, 1)), 34.0, 5.0).Shape()
    # 保留 Ø26 内孔外围止口
    body = _cut(body, bottom_recess)
    # 恢复主内孔在底部通透（已通透）

    # 4×Ø11 法兰螺栓孔（分别位于 0°, 90°, 180°, 270° 处 R=42，另外在 (28, -28) 增设 1 个 Ø8 定位销孔用于阶梯剖演示）
    for ang_deg in (0, 90, 180, 270):
        rad = math.radians(ang_deg)
        hx, hy = 42.0 * math.cos(rad), 42.0 * math.sin(rad)
        bolt = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(hx, hy, -1.0), gp_Dir(0, 0, 1)), 5.5, 18.0).Shape()
        body = _cut(body, bolt)

    pin_hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(29.0, 25.0, -1.0), gp_Dir(0, 0, 1)), 4.0, 18.0).Shape()
    body = _cut(body, pin_hole)

    # 横向注油孔 Ø8（Z=25 高度，从右侧 +X 向中心钻穿筒壁）
    oil_ax = gp_Ax2(gp_Pnt(0.0, 0.0, 25.0), gp_Dir(1, 0, 0))
    oil_hole = BRepPrimAPI_MakeCylinder(oil_ax, 4.0, 40.0).Shape()
    body = _cut(body, oil_hole)

    return body


def make_slotted_bracket():
    """非对称底槽立板支座 (总长 X: -50..50=100mm, 总宽 Y: -30..30=60mm, 总高 Z: 0..64mm)：
    - 底板: X[-50, 50], Y[-30, 30], Z[0, 14]
    - 底部纵向暗槽 (内部不可见构造!): X[-50, 50], Y[-12, 12], Z[0, 5]
    - 后部立板: X[-50, 50], Y[14, 30], Z[0, 64]
    - 偏置轴承圆筒凸台 (位于左侧 X=-16, Z=42, 沿 Y 方向突出至 Y=4, 外径 Ø34, 内通孔 Ø18)
    - 右侧三角形加强筋 (位于 X=+22..+32, 连接底板顶面 Z=14 与立板前侧面 Y=14)
    - 右前角安装阶梯沉孔 (位于 X=+30, Y=-12: 通孔 Ø10 + 沉孔 Ø18 深 5)
    由于左右、前后完全非对称，可直观检验主/俯/左/右视图的投影方位与虚线显隐！
    """
    base = BRepPrimAPI_MakeBox(gp_Pnt(-50.0, -30.0, 0.0), 100.0, 60.0, 14.0).Shape()
    wall = BRepPrimAPI_MakeBox(gp_Pnt(-50.0, 14.0, 0.0), 100.0, 16.0, 64.0).Shape()
    body = _fuse(base, wall)

    # 偏置轴承凸台 (X=-16, Z=42, Y 从 4 到 30)
    boss_ax = gp_Ax2(gp_Pnt(-16.0, 4.0, 42.0), gp_Dir(0, 1, 0))
    boss = BRepPrimAPI_MakeCylinder(boss_ax, 17.0, 26.0).Shape()
    body = _fuse(body, boss)

    # 右侧加强三角肋板 (X: 22..32，侧面三角形在 Y-Z 平面：(Y=-22, Z=14) - (Y=14, Z=14) - (Y=14, Z=54))
    poly = BRepBuilderAPI_MakePolygon()
    poly.Add(gp_Pnt(22.0, -22.0, 14.0))
    poly.Add(gp_Pnt(22.0, 14.0, 14.0))
    poly.Add(gp_Pnt(22.0, 14.0, 54.0))
    poly.Close()
    rib_face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    rib = BRepPrimAPI_MakePrism(rib_face, gp_Vec(10.0, 0.0, 0.0)).Shape()
    body = _fuse(body, rib)

    # 切出凸台贯通轴承孔 Ø18
    bore = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-16.0, 0.0, 42.0), gp_Dir(0, 1, 0)), 9.0, 35.0).Shape()
    body = _cut(body, bore)

    # 切出底板下方纵向导向暗槽 Y[-11, 11], Z[-1, 5]
    slot = BRepPrimAPI_MakeBox(gp_Pnt(-52.0, -11.0, -1.0), 104.0, 22.0, 6.0).Shape()
    body = _cut(body, slot)

    # 右前安装沉头孔 (X=+30, Y=-12) 与左前定位通孔 (X=-32, Y=-14)
    h1 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(30.0, -12.0, -1.0), gp_Dir(0, 0, 1)), 5.0, 20.0).Shape()
    cb1 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(30.0, -12.0, 9.0), gp_Dir(0, 0, 1)), 9.0, 7.0).Shape()
    h2 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-32.0, -14.0, -1.0), gp_Dir(0, 0, 1)), 5.0, 20.0).Shape()
    body = _cut(_cut(_cut(body, h1), cb1), h2)

    return body


def generate_all_samples(out_dir: str = "samples") -> dict[str, str]:
    p1 = save_step(make_flange_housing(), os.path.join(out_dir, "flange_housing.step"))
    p2 = save_step(make_slotted_bracket(), os.path.join(out_dir, "slotted_bracket.step"))
    return {"flange_housing": p1, "slotted_bracket": p2}


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    paths = generate_all_samples(os.path.join(here, "samples"))
    for k, p in paths.items():
        print(f"[OK] 已生成测试数模 {k}: {p}")
