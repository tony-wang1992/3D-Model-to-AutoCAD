"""3D与2D几何向量及机械制图参考系工具。"""
from __future__ import annotations

import math
from typing import Sequence, Tuple

Vec2 = Tuple[float, float]
Vec3 = Tuple[float, float, float]


def v3(x: Sequence[float]) -> Vec3:
    return (float(x[0]), float(x[1]), float(x[2]))


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a: Vec3, s: float) -> Vec3:
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def length(a: Vec3) -> float:
    return math.sqrt(dot(a, a))


def norm(a: Vec3) -> Vec3:
    L = length(a)
    if L < 1e-12:
        raise ValueError("零向量无法归一化")
    return (a[0] / L, a[1] / L, a[2] / L)


def any_perp(n: Vec3) -> Vec3:
    """给定单位向量 n，返回任意与之正交的单位向量。"""
    n = norm(n)
    ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.8 else (0.0, 1.0, 0.0)
    return norm(cross(n, ref))


def rotate_around_axis(v: Vec3, axis: Vec3, angle_deg: float) -> Vec3:
    """Rodrigues 旋转公式：向量 v 绕单位轴 axis 旋转 angle_deg 度。"""
    if abs(angle_deg) < 1e-9:
        return v
    k = norm(axis)
    th = math.radians(angle_deg)
    c, s = math.cos(th), math.sin(th)
    kv = cross(k, v)
    kd = dot(k, v)
    return (
        v[0] * c + kv[0] * s + k[0] * kd * (1.0 - c),
        v[1] * c + kv[1] * s + k[1] * kd * (1.0 - c),
        v[2] * c + kv[2] * s + k[2] * kd * (1.0 - c),
    )


# 规范机械制图三轴参考系：
#   R = (1, 0, 0) : 主视图向右 (+X)
#   D = (0, 1, 0) : 主视图视线方向（由前向后看，观察者在 -Y 处看向 +Y）
#   U = (0, 0, 1) : 主视图向上 (+Z)
# 满足右手关系: D × U = R，且 (-D) × R = U。
STANDARD_VIEW_SPECS = {
    "front":  {"sight": (0.0,  1.0,  0.0), "up": (0.0,  0.0, 1.0), "title": "主视图"},
    "top":    {"sight": (0.0,  0.0, -1.0), "up": (0.0,  1.0, 0.0), "title": "俯视图"},
    "left":   {"sight": (1.0,  0.0,  0.0), "up": (0.0,  0.0, 1.0), "title": "左视图"},
    "right":  {"sight": (-1.0, 0.0,  0.0), "up": (0.0,  0.0, 1.0), "title": "右视图"},
    "bottom": {"sight": (0.0,  0.0,  1.0), "up": (0.0, -1.0, 0.0), "title": "仰视图"},
    "rear":   {"sight": (0.0, -1.0,  0.0), "up": (0.0,  0.0, 1.0), "title": "后视图"},
}

PRESET_CUSTOM_SPECS = {
    "iso":      {"sight": (-1.0,  1.0, -1.0), "up": (0.0, 0.0, 1.0), "title": "正等轴测图"},
    "iso_fr":   {"sight": (-1.0,  1.0, -1.0), "up": (0.0, 0.0, 1.0), "title": "正等轴测(右前上)"},
    "iso_fl":   {"sight": ( 1.0,  1.0, -1.0), "up": (0.0, 0.0, 1.0), "title": "正等轴测(左前上)"},
    "iso_br":   {"sight": (-1.0, -1.0, -1.0), "up": (0.0, 0.0, 1.0), "title": "正等轴测(右后上)"},
    "iso_bl":   {"sight": ( 1.0, -1.0, -1.0), "up": (0.0, 0.0, 1.0), "title": "正等轴测(左后上)"},
    "dimetric": {"sight": (-0.5,  1.0, -0.4), "up": (0.0, 0.0, 1.0), "title": "二等轴测图"},
}


class ModelFrame:
    """将零件局部机械制图参考系 (R, D, U) 映射到模型世界坐标系。"""

    def __init__(self, front_sight: Sequence[float] = (0, 1, 0), up_dir: Sequence[float] = (0, 0, 1)):
        D = norm(v3(front_sight))
        u_raw = v3(up_dir)
        u_proj = sub(u_raw, scale(D, dot(u_raw, D)))
        if length(u_proj) < 1e-9:
            u_proj = any_perp(D)
        U = norm(u_proj)
        R = norm(cross(D, U))
        self.R: Vec3 = R
        self.D: Vec3 = D
        self.U: Vec3 = U

    def to_world(self, canonical_vec: Vec3) -> Vec3:
        return add(
            add(scale(self.R, canonical_vec[0]), scale(self.D, canonical_vec[1])),
            scale(self.U, canonical_vec[2]),
        )

    def to_canonical(self, world_vec: Vec3) -> Vec3:
        return (dot(world_vec, self.R), dot(world_vec, self.D), dot(world_vec, self.U))

    def spherical_to_sight_up(
        self, azimuth_deg: float, elevation_deg: float, roll_deg: float = 0.0
    ) -> Tuple[Vec3, Vec3]:
        """根据球面角计算视线向量 sight 与上方向 up：
        - azimuth=0°, elevation=0° 对应主视图（从前向后看，sight=+D）
        - azimuth=+90° 对应右视图（从右向左看，sight=-R）
        - azimuth=-90° 对应左视图（从左向右看，sight=+R）
        - elevation=+90° 对应俯视图（从上向下看，sight=-U）
        """
        az = math.radians(azimuth_deg)
        el = math.radians(elevation_deg)
        # 观察者相对零件的位置方向（由零件指向观察者）
        eye_c = (
            math.cos(el) * math.sin(az),
            -math.cos(el) * math.cos(az),
            math.sin(el),
        )
        sight_c = (-eye_c[0], -eye_c[1], -eye_c[2])
        # 参考上方向：当仰角接近 ±90° 时使用水平切向避免奇异
        up_c = (
            -math.sin(el) * math.sin(az),
            math.sin(el) * math.cos(az),
            math.cos(el),
        )
        sight = norm(self.to_world(sight_c))
        up = norm(self.to_world(up_c))
        if abs(roll_deg) > 1e-9:
            up = norm(rotate_around_axis(up, sight, roll_deg))
        return sight, up

    def resolve_view_axes(
        self,
        spec,
        up_override: Sequence[float] | None = None,
        roll_deg: float = 0.0,
    ) -> Tuple[Vec3, Vec3, Vec3]:
        """解析视图方向配置，返回正交单位基 (right, up, sight)。
        其中图纸右向 right = sight × up，投影平面法向（指向观察者）为 -sight。
        """
        if isinstance(spec, str):
            key = spec.strip().lower()
            table = {**STANDARD_VIEW_SPECS, **PRESET_CUSTOM_SPECS}
            if key not in table:
                raise ValueError(f"未知视图/方向名称: {spec!r}，可选: {', '.join(table)}")
            sight = norm(self.to_world(table[key]["sight"]))
            default_up = norm(self.to_world(table[key]["up"]))
        else:
            sight = norm(v3(spec))
            c = dot(sight, self.U)
            if abs(c) < 0.999:
                default_up = self.U
            else:
                # 竖直向下看(c < 0) → 图纸上方对应零件后方(+D)，与俯视图一致
                default_up = self.D if c < 0 else scale(self.D, -1.0)

        up_base = v3(up_override) if up_override is not None else default_up
        up_proj = sub(up_base, scale(sight, dot(up_base, sight)))
        if length(up_proj) < 1e-9:
            up_proj = sub(default_up, scale(sight, dot(default_up, sight)))
        if length(up_proj) < 1e-9:
            up_proj = any_perp(sight)
        up = norm(up_proj)
        if abs(roll_deg) > 1e-9:
            up = norm(rotate_around_axis(up, sight, roll_deg))
        right = norm(cross(sight, up))
        return right, up, sight
