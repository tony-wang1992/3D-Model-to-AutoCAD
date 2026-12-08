"""生成高清多尺寸工程制图 Windows .ico 应用程序图标 (256/128/64/48/32/16)。"""
from __future__ import annotations

import math
import os
from PIL import Image, ImageDraw


def generate_cad_icon(out_ico_path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out_ico_path)) or ".", exist_ok=True)
    S = 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 深蓝工程图圆角底座
    draw.rounded_rectangle([12, 12, S - 12, S - 12], radius=44, fill=(18, 34, 62, 255), outline=(56, 158, 255, 255), width=6)

    # 细点画线十字中心基准线 (红色机械制图风格)
    cx, cy = 128, 132
    for seg_start in range(32, 224, 24):
        draw.line([(seg_start, cy), (min(seg_start + 14, 224), cy)], fill=(255, 77, 79, 200), width=3)
        draw.line([(cx, seg_start), (cx, min(seg_start + 14, 224))], fill=(255, 77, 79, 200), width=3)

    # 正等轴测 3D 立方块线框 (亮青蓝 + 白色粗实线)
    R = 68
    pts_hex = []
    for i in range(6):
        ang = math.radians(-90 + i * 60)
        pts_hex.append((cx + R * math.cos(ang), cy + R * math.sin(ang)))

    # 顶面、左前侧面、右前侧面半透明着色
    draw.polygon([pts_hex[5], pts_hex[0], pts_hex[1], (cx, cy)], fill=(64, 169, 255, 95))
    draw.polygon([pts_hex[5], (cx, cy), pts_hex[3], pts_hex[4]], fill=(24, 144, 255, 65))
    draw.polygon([(cx, cy), pts_hex[1], pts_hex[2], pts_hex[3]], fill=(0, 210, 210, 85))

    # 内部不可见细虚线 (后方三条棱)
    for p_back in (pts_hex[0], pts_hex[2], pts_hex[4]):
        for t in (0.15, 0.45, 0.75):
            t2 = min(t + 0.18, 1.0)
            p1 = (cx + (p_back[0] - cx) * t, cy + (p_back[1] - cy) * t)
            p2 = (cx + (p_back[0] - cx) * t2, cy + (p_back[1] - cy) * t2)
            draw.line([p1, p2], fill=(0, 230, 255, 220), width=4)

    # 外轮廓与可见前棱 (白色粗实线)
    draw.polygon(pts_hex, outline=(245, 250, 255, 255), width=6)
    for idx in (1, 5, 3):
        draw.line([(cx, cy), pts_hex[idx]], fill=(245, 250, 255, 255), width=6)

    # 右下角 2D CAD 角标框
    draw.rounded_rectangle([148, 178, 228, 226], radius=10, fill=(13, 148, 136, 255), outline=(255, 255, 255, 240), width=3)
    # 绘制 "2D" 矢量几何字形
    # '2'
    draw.line([(160, 191), (180, 191), (180, 202), (160, 202), (160, 214), (182, 214)], fill=(255, 255, 255, 255), width=4)
    # 'D'
    draw.polygon([(192, 190), (208, 190), (215, 197), (215, 207), (208, 214), (192, 214)], outline=(255, 255, 255, 255), width=4)

    img.save(out_ico_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    return out_ico_path


if __name__ == "__main__":
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = generate_cad_icon(os.path.join(here, "assets", "app_icon.ico"))
    print(f"[OK] Icon generated: {out}")
