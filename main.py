"""3D 数模转换 AutoCAD 2D 工程图程序 —— 命令行与程序主入口。

用法示例:
  1. 启动可视化交互桌面界面 (GUI):
     python main.py --gui

  2. 默认机械制图三视图 (主视图、俯视图、左视图，第一角画法，带内部虚线):
     python main.py samples/slotted_bracket.step -o output/bracket.dxf --preview output/bracket.png

  3. 输出主、俯、左、右四视图 + 正等轴测图，直接导出原生 AutoCAD .dwg，并关闭右视图虚线:
     python main.py samples/slotted_bracket.step -o output/bracket_4view.dwg ^
         --views front top left right --iso --view-hidden right=off

  4. 自定义半剖主视图 + 阶梯剖视图 + 自定义斜向视图:
     python main.py samples/flange_housing.step -o output/housing_sec.dxf ^
         --views front top left ^
         --section "A:front:mode=half:half_side=right:replace=front:mark=top" ^
         --custom "ISO:iso:hidden=off"

  5. 使用完整 JSON 配置文件批量生成:
     python main.py -c examples/example_config.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List

from cad_proj import (
    convert_3d_to_2d,
    find_autocad_core_console,
    load_config_file,
    merge_config,
)


def _parse_bool(val: str) -> bool:
    v = val.strip().lower()
    if v in ("1", "true", "yes", "on", "y", "是"):
        return True
    if v in ("0", "false", "no", "off", "n", "否"):
        return False
    raise argparse.ArgumentTypeError(f"布尔值无效: {val!r}（请用 on/off 或 true/false）")


def _parse_vec3(s: str) -> List[float]:
    parts = [float(x) for x in s.replace(";", ",").split(",") if x.strip()]
    if len(parts) != 3:
        raise argparse.ArgumentTypeError(f"三维向量需包含 3 个数值 (x,y,z)，收到: {s!r}")
    return parts


def _parse_custom_arg(spec: str) -> Dict[str, Any]:
    """解析 --custom 参数:
    格式 1 (预设/向量): NAME:DIR[:key=val...]
      例: ISO:iso:hidden=off  或  B:1,-1,0.5:up=0,0,1:hidden=on:mark=front:label=B向斜视图
    格式 2 (球面角):    NAME:az=35,el=25[:roll=0][:hidden=off][:label=...]
    """
    tokens = spec.split(":")
    if not tokens or not tokens[0].strip():
        raise argparse.ArgumentTypeError(f"无效的自定义视图定义: {spec!r}")
    cv: Dict[str, Any] = {"name": tokens[0].strip()}
    rest = tokens[1:]
    if rest and "=" not in rest[0]:
        d_raw = rest[0].strip()
        if "," in d_raw or ";" in d_raw:
            cv["dir"] = _parse_vec3(d_raw)
        else:
            cv["dir"] = d_raw
        rest = rest[1:]

    for item in rest:
        for sub_kv in item.split(";"):
            if "=" not in sub_kv:
                continue
            # 支持 az=35,el=25 简写
            if sub_kv.startswith(("az=", "el=")) and "," in sub_kv:
                for pair in sub_kv.split(","):
                    pk, _, pv = pair.partition("=")
                    pk = pk.strip().lower()
                    if pk in ("az", "azimuth"):
                        cv["azimuth_deg"] = float(pv)
                    elif pk in ("el", "elevation"):
                        cv["elevation_deg"] = float(pv)
                    elif pk == "roll":
                        cv["roll_deg"] = float(pv)
                continue
            k, _, v = sub_kv.partition("=")
            k = k.strip().lower()
            v = v.strip()
            if k in ("dir", "sight"):
                cv["dir"] = _parse_vec3(v) if ("," in v) else v
            elif k == "up":
                cv["up"] = _parse_vec3(v)
            elif k in ("az", "azimuth"):
                cv["azimuth_deg"] = float(v)
            elif k in ("el", "elevation"):
                cv["elevation_deg"] = float(v)
            elif k == "roll":
                cv["roll_deg"] = float(v)
            elif k == "hidden":
                cv["hidden"] = _parse_bool(v)
            elif k in ("label", "title"):
                cv["label"] = v
            elif k in ("mark", "mark_arrow_on"):
                cv["mark_arrow_on"] = v
    return cv


def _parse_section_arg(spec: str) -> Dict[str, Any]:
    """解析 --section 参数:
    格式: NAME:PLANE_OR_NORMAL[:key=val...]
      key 支持:
        mode=full|half|stepped
        half_side=right|left|top|bottom
        origin=x,y,z
        offset=浮点数 (沿法向相对中心的偏移 mm)
        offset2=浮点数 (阶梯剖第二阶平面偏移 mm)
        split=浮点数 (阶梯剖转折横坐标 u)
        replace=front|top|left|right (原位替换某个基本视图)
        mark=auto|none|top|front|left|right (剖切符号画在哪个参考视图上)
        hidden=on|off (该剖视图是否画不可见虚线)
        label=文字
    """
    tokens = spec.split(":")
    if not tokens or not tokens[0].strip():
        raise argparse.ArgumentTypeError(f"无效的剖视图定义: {spec!r}")
    sec: Dict[str, Any] = {"name": tokens[0].strip()}
    rest = tokens[1:]
    if rest and "=" not in rest[0]:
        p_raw = rest[0].strip()
        sec["normal"] = _parse_vec3(p_raw) if ("," in p_raw or ";" in p_raw) else p_raw
        rest = rest[1:]

    for item in rest:
        if "=" not in item:
            continue
        k, _, v = item.partition("=")
        k = k.strip().lower()
        v = v.strip()
        if k == "mode":
            sec["mode"] = v.lower()
        elif k == "half_side":
            sec["half_side"] = v.lower()
        elif k == "origin":
            sec["origin"] = _parse_vec3(v)
        elif k == "offset":
            sec["offset"] = float(v)
        elif k in ("offset2", "step_offset2"):
            sec["step_offset2"] = float(v)
        elif k in ("split", "step_split_u"):
            sec["step_split_u"] = float(v)
        elif k == "replace":
            sec["replace"] = v.lower()
        elif k in ("mark", "mark_on"):
            sec["mark_on"] = v.lower()
        elif k == "hidden":
            sec["hidden"] = _parse_bool(v)
        elif k in ("label", "title"):
            sec["label"] = v
        elif k in ("az", "azimuth"):
            sec["azimuth_deg"] = float(v)
        elif k in ("el", "elevation"):
            sec["elevation_deg"] = float(v)
    return sec


def _parse_scale(s: str) -> str | float:
    s = s.strip().lower()
    if s == "auto":
        return "auto"
    if ":" in s:
        a, b = s.split(":", 1)
        return float(a) / float(b)
    return float(s)


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="3D 数模转换 AutoCAD 2D 工程图程序（遵循 GB/ISO 机械制图标准）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("input", nargs="?", help="输入 3D 数模文件 (.step/.stp/.iges/.igs/.brep/.stl)")
    ap.add_argument("--gui", action="store_true", help="启动交互式桌面可视化界面")
    ap.add_argument("-c", "--config", help="读取 JSON 配置文件")
    ap.add_argument("--save-config", help="将当前合并配置保存为 JSON 文件")
    ap.add_argument("-o", "--output", help="输出 CAD 图纸路径 (.dxf 或 .dwg)")
    ap.add_argument("--preview", help="同步输出图纸高清预览图 (.png / .pdf / .svg)")
    ap.add_argument("--dark-preview", action="store_true", help="预览图使用深色 AutoCAD 背景主题")

    ap.add_argument(
        "--views",
        nargs="+",
        choices=["front", "top", "left", "right", "bottom", "rear"],
        help="输出基本视图列表（默认: front top left；支持主/俯/左/右/仰/后视图）",
    )
    ap.add_argument(
        "--projection",
        choices=["first", "third"],
        help="投影画法: first=第一角投影(中国国标GB默认), third=第三角投影(ISO/ASME)",
    )

    hg = ap.add_mutually_exclusive_group()
    hg.add_argument("--hidden", dest="hidden", action="store_true", default=None, help="全局开启细虚线表达内部不可见构造（默认开启）")
    hg.add_argument("--no-hidden", dest="hidden", action="store_false", help="全局关闭细虚线（仅画可见实线）")
    ap.add_argument(
        "--view-hidden",
        action="append",
        default=[],
        metavar="VIEW=on|off",
        help="按单个视图独立控制是否需要虚线，例如: --view-hidden right=off --view-hidden front=on",
    )

    isog = ap.add_mutually_exclusive_group()
    isog.add_argument("--iso", dest="include_iso", action="store_true", default=None, help="包含立体视图/正等轴测图（默认已开启）")
    isog.add_argument("--no-iso", dest="include_iso", action="store_false", help="关闭默认立体视图输出")
    ap.add_argument(
        "--iso-dir",
        choices=["iso", "iso_fl", "iso_br", "iso_bl", "dimetric"],
        help="默认立体视图观察方位预设（默认: iso 右前上正等轴测）",
    )
    ap.add_argument("--custom", action="append", default=[], help="添加自定义视图 (支持预设/三维向量/球面角)")
    ap.add_argument("--section", action="append", default=[], help="添加自定义剖视图 (支持全剖 full / 半剖 half / 阶梯剖 stepped / 斜剖)")

    ap.add_argument("--front-sight", type=_parse_vec3, help="自定义主视图视线向量 x,y,z (默认 0,1,0)")
    ap.add_argument("--up-dir", type=_parse_vec3, help="自定义主视图上方向 x,y,z (默认 0,0,1)")
    ap.add_argument("--paper", help="图幅: auto(默认) / A4 / A3 / A2 / A1 / A0 / none")
    ap.add_argument("--scale", help="绘图比例: auto(默认) 或 1:1 / 1:2 / 2:1 / 0.5")
    ap.add_argument("--hlr", choices=["exact", "poly"], help="消隐内核: exact(精确解析曲线,默认) 或 poly(快速网格)")
    ap.add_argument("--tangent-edges", action="store_true", help="输出光滑曲面过渡细实线")
    ap.add_argument("--no-center-lines", action="store_true", help="关闭自动中心线与圆心十字")
    ap.add_argument("--label-views", action="store_true", help="为基本主/俯/左/右视图也强制标注视图名")
    ap.add_argument("--overall-dims", action="store_true", help="在主/俯视图自动附加长宽高总体尺寸标注")
    ap.add_argument("--part-name", help="标题栏零件图名")
    ap.add_argument("--drawing-no", help="标题栏图号")
    ap.add_argument("--material", help="标题栏材料名称")
    return ap


def main(argv: List[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    # 无参数或显式指定 --gui 时直接打开桌面 GUI
    if args.gui or (
        len(sys.argv if argv is None else argv) == 0
        and not args.input
        and not args.config
    ):
        from gui import launch_gui
        launch_gui()
        return 0

    cfg = load_config_file(args.config) if args.config else merge_config({})

    if args.input:
        cfg["input"] = args.input
    if args.output:
        cfg["output"] = args.output
    if args.views:
        cfg["views"] = args.views
    if args.projection:
        cfg["projection"] = args.projection
    if args.hidden is not None:
        cfg["hidden_lines"] = args.hidden

    for item in args.view_hidden:
        if "=" not in item:
            parser.error(f"--view-hidden 需为 VIEW=on|off 格式，收到: {item!r}")
        vk, _, vv = item.partition("=")
        cfg["hidden_per_view"][vk.strip()] = _parse_bool(vv)

    if args.include_iso is not None:
        cfg["include_isometric"] = args.include_iso
    if args.iso_dir:
        cfg["iso_dir"] = args.iso_dir
    for c_str in args.custom:
        cfg["custom_views"].append(_parse_custom_arg(c_str))
    for s_str in args.section:
        cfg["sections"].append(_parse_section_arg(s_str))

    if args.front_sight:
        cfg["front_sight"] = args.front_sight
    if args.up_dir:
        cfg["up_dir"] = args.up_dir
    if args.paper:
        cfg["paper"] = args.paper
    if args.scale:
        cfg["scale"] = _parse_scale(args.scale)
    if args.hlr:
        cfg["hlr_mode"] = args.hlr
    if args.tangent_edges:
        cfg["tangent_edges"] = True
    if args.no_center_lines:
        cfg["center_lines"] = False
    if args.label_views:
        cfg["label_standard_views"] = True
    if args.overall_dims:
        cfg["overall_dimensions"] = True
    if args.part_name:
        cfg["title_block"]["part_name"] = args.part_name
    if args.drawing_no:
        cfg["title_block"]["drawing_no"] = args.drawing_no
    if args.material:
        cfg["title_block"]["material"] = args.material

    if args.save_config:
        os.makedirs(os.path.dirname(os.path.abspath(args.save_config)) or ".", exist_ok=True)
        with open(args.save_config, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        print(f"[OK] 配置已保存至: {args.save_config}")

    if not cfg.get("input"):
        parser.print_help()
        return 1

    info = convert_3d_to_2d(cfg, preview_path=args.preview, dark_preview=args.dark_preview)
    print("=" * 62)
    print("  3D 数模 → AutoCAD 2D 工程图转换完成！")
    print(f"  图幅规格 : {info['paper']}   绘图比例 : {info['scale']}   视图数量 : {info['view_count']}")
    if "dxf" in info:
        print(f"  DXF 文件 : {info['dxf']}")
    if "dwg" in info:
        print(f"  DWG 文件 : {info['dwg']}  (引擎: {info.get('dwg_backend', '')})")
    else:
        ac = find_autocad_core_console()
        if ac:
            print("  提示     : 已检测到本机安装 AutoCAD，将输出后缀设为 .dwg 即可直接导出原生 DWG！")
    if "preview" in info:
        print(f"  预览图像 : {info['preview']}")
    print("=" * 62)
    return 0


if __name__ == "__main__":
    sys.exit(main())
