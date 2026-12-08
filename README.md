<div align="center">

<img src="docs/images/app_icon.png" alt="3D数模转CAD" width="110" />

# 3D数模转CAD (3D-Model-to-AutoCAD)

**基于 OpenCascade 精确 B-Rep 消隐内核的三维数模转 AutoCAD 2D 机械工程图系统**

[![Release](https://img.shields.io/badge/Release-v1.0.0-blue?style=flat-square&logo=github)](https://github.com/tony-wang1992/3D-Model-to-AutoCAD/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6?style=flat-square&logo=windows)](https://github.com/tony-wang1992/3D-Model-to-AutoCAD/releases/latest)
[![3D Formats](https://img.shields.io/badge/3D%20Input-STEP%20%7C%20IGES%20%7C%20BREP%20%7C%20STL-0D9488?style=flat-square)](#核心功能特性)
[![2D Output](https://img.shields.io/badge/2D%20Output-AutoCAD%20DWG%20%7C%20DXF%20%7C%20PDF%20%7C%20SVG-D97706?style=flat-square)](#核心功能特性)
[![Standard](https://img.shields.io/badge/Standard-GB%2FT%204458.1%20%26%20ISO%20128-DC2626?style=flat-square)](#核心功能特性)
[![License](https://img.shields.io/badge/License-MIT-22C55E?style=flat-square)](LICENSE)

**支持文件直接拖入 · 默认输出立体视图 · 主/俯/左/右严格对齐 · 鼠标拖动可视化设置全剖/半剖/阶梯剖/斜剖 · 单视图独立控制细虚线**

[📥 **立即下载 Windows 免安装 EXE**](#-exe-成品下载与安装指南) · [🖼️ **效果预览**](#️-转换效果与可视化交互展示) · [✨ **功能特性**](#-核心功能特性) · [📖 **使用教程**](#-详细使用教程) · [🛠️ **源码开发**](#️-源码运行与二次打包指南)

</div>

---

> [!TIP]
> **零环境配置，开箱即用**：本项目已提供编译好的 **Windows 64 位免安装 `.exe` 成品程序**（内置测试三维机械零件 `.step` 数模），无需安装 Python 或任何第三方运行库，下载即可直接将 3D 数模转换为标准 AutoCAD `.dxf` / `.dwg` 工程图！

---

## 📥 EXE 成品下载与安装指南

请根据您的使用习惯从下方选择任一版本直接点击下载（也可前往 [**GitHub Releases 页面**](https://github.com/tony-wang1992/3D-Model-to-AutoCAD/releases/latest) 查看版本日志）：

| 版本类型 | 直接下载链接 | 文件体积 | 适用场景与特点 |
| :--- | :--- | :---: | :--- |
| **1. 单文件独立版 EXE**<br>*(推荐日常快速使用)* | [**⬇️ 点击下载 `CAD3DTo2D_SingleFile_v1.0.0.exe`**](https://github.com/tony-wang1992/3D-Model-to-AutoCAD/releases/download/v1.0.0/CAD3DTo2D_SingleFile_v1.0.0.exe) | `116.1 MB` | **单个 `.exe` 可执行文件**，已内嵌全部 OpenCascade 3D 内核与两套示例 `.step` 数模，复制到桌面或任意电脑**双击即用**，无需解压任何附属文件夹。 |
| **2. 绿色免安装秒开版 ZIP**<br>*(推荐高频制图 / 批量脚本)* | [**⬇️ 点击下载 `CAD3DTo2D_Portable_v1.0.0.zip`**](https://github.com/tony-wang1992/3D-Model-to-AutoCAD/releases/download/v1.0.0/CAD3DTo2D_Portable_v1.0.0.zip) | `127.5 MB` | 解压后无需每次释放临时文件，双击 `CAD3DTo2D.exe` **`< 1 秒` 极速秒开界面**；同时包含命令行批量转换工具 `CAD3DTo2D_CLI.exe`、示例 `.step` 数模与 JSON 配置模板。 |

### 安装与运行说明

1. **系统要求**：Windows 10 / Windows 11（64 位），无需安装 Python。
2. **启动方式**：
   - **单文件版**：下载 `CAD3DTo2D_SingleFile_v1.0.0.exe` 后直接双击运行（首次启动约需 3~5 秒初始化内置三维几何引擎）；您也可以直接把任意 `.step` / `.stp` / `.iges` / `.stl` 文件**拖到该 `.exe` 图标上**松开直接打开！
   - **绿色秒开版**：将 `CAD3DTo2D_Portable_v1.0.0.zip` 完整解压到任意目录（**切勿不解压直接在压缩包内双击**），双击目录内的 `CAD3DTo2D.exe` 即可秒开图形界面。
3. **Windows 安全提示放行**：由于开源独立 EXE 未附加商业代码签名证书，Windows 10/11 首次双击时若弹出蓝色 SmartScreen 提示框（*“Windows 已保护你的电脑”*），请点击 **“更多信息”** → **“仍要运行”** 即可正常启动。
4. **关于 `.dxf` 与原生 `.dwg` 导出**：
   - **AutoCAD 标准 `.dxf`（R2010）**：在**任何电脑**上均可 100% 原生直出，AutoCAD 全系列（2007~2026）、中望 CAD、浩辰 CAD、CAXA 等均可直接双击无损打开。
   - **原生二进制 `.dwg`**：程序会自动探测本机是否安装有 **Autodesk AutoCAD**（自动调用无界面高速内核 `accoreconsole.exe`）或 **ODA File Converter**；一经检测到，点击 **“📐 导出原生 DWG”** 即可在 1~2 秒内静默生成原生二进制 `.dwg` 图纸。

<details>
<summary>🔐 点击展开查看 v1.0.0 安装包 SHA256 完整性校验值</summary>

```text
CAD3DTo2D_SingleFile_v1.0.0.exe : 945c53bf8718dca42050ffbba32aa2773cf3d4703552eafcbb05eda548819e37
CAD3DTo2D_Portable_v1.0.0.zip   : c524a55ef54da987feae62e390b27c9ea28761ef11fee1bba6536be74fdc3682
```

可在 PowerShell 中运行 `Get-FileHash .\CAD3DTo2D_SingleFile_v1.0.0.exe -Algorithm SHA256` 进行核对。
</details>

---

## 🖼️ 转换效果与可视化交互展示

### 1. 鼠标拖动剖切线可视化选位（自动磁吸孔圆心）+ 3D 剖切面空间联动
直接在 2D 参考视图上点击或拖动橙色剖切控制线 `A—A`，靠近圆孔或对称轴自动磁吸锁定孔心 `◎`，拖动两端青色圆点可旋转斜剖角度，右侧 3D 线框实时同步显示半透明红色剖切平面：

![鼠标可视化拖动剖切线与3D联动](docs/images/interactive_section_3d_2d.png)

### 2. AutoCAD 深色模式：半剖主视图 + 阶梯剖视图 + 正等轴测立体图 + 标准国标题栏
自动按 GB/T 4458.1 处理半剖视图（细点画线分界、消除伪分界粗实线、外形侧自动省略冗余虚线）及阶梯剖视图（消除转折处伪实线、参考视图自动阶梯错开标注 `A-A` / `B-B`）：

![法兰轴承座半剖与阶梯剖工程图](docs/images/flange_housing_dark.png)

### 3. 白底打印图纸模式：主/俯/左/右四视图 + 单视图关虚线 + 自定义斜视图 + 立体图
非对称零件严格保证**主俯长对正、主左/主右高平齐、俯左/俯右宽相等**；演示主/俯/左视图与 `B向` 斜视图开启内部构造细虚线，右视图与正等轴测立体图单独关闭虚线：

![非对称支座四视图与斜视图工程图](docs/images/slotted_bracket_4views.png)

### 4. 开箱默认输出效果：主视图 + 俯视图 + 左视图 + 默认立体视图
导入任意 3D 数模后默认一键输出标准三视图及正等轴测立体视图，自动匹配标准图幅（`A0`~`A4`）与国标比例：

![默认三视图加立体图](docs/images/default_with_stereo.png)

---

## ✨ 核心功能特性

### 1. 严格遵循机械制图标准（GB/T & ISO）
- **第一角 / 第三角投影一键切换**：默认采用中国国家标准 **第一角投影法（GB/T 4458.1）**（左视图在右、右视图在左、俯视图在下），同时支持切换 **第三角投影法（ISO / ASME）**，标题栏自动绘制对应圆台同心圆投影识别符号。
- **三维锚点严格对齐**：摒弃简单的二维包围盒居中拼接，所有正交基本视图与原位剖视图均共享同一三维空间坐标投影基准，哪怕零件非对称或经半剖/局部切除，依然 **100% 满足“长对正、高平齐、宽相等”**。
- **默认输出立体视图**：默认自动输出 **正等轴测立体视图**，支持切换 5 种轴测视角（右前上、左前上、右后上、左后上正等轴测及二等轴测）。
- **自动中心线与圆心十字**：自动遍历识别三维模型中的圆柱孔、沉孔、轴颈与圆锥特征，正视生成贯通同心圆的十字中心线，侧视生成细点画线回转轴线（自动过滤小于 `150°` 的圆角过渡面）。

### 2. 全能拖曳交互体验
- **Windows 文件拖放打开**：支持从文件夹直接将 `.step` / `.stp`、`.iges` / `.igs`、`.brep`、`.stl` 或 `.json` 配置文件**拖入窗口任意位置**（或拖到 `.exe` 图标上）直接打开。
- **画布平滑拖曳漫游**：鼠标滚轮以光标为中心无级放大缩小；鼠标左键/中键/右键按住即可平滑漫游整张工程图。
- **单视图自由拖曳排版**：支持切换至 `✋ 拖曳移动单个视图排版`（或按住 `Ctrl + 左键拖动`），自由调整任意视图在图纸上的位置，导出 DXF/DWG 时完整保留自定义布局，并支持一键恢复标准对齐。

### 3. 可视化自定义剖视图（全剖 / 半剖 / 阶梯剖 / 斜剖）
- **鼠标直接拖动剖切线**：
  - **全剖 (`full`) / 半剖 (`half`)**：鼠标按住剖切线直接平移，自动磁吸孔圆心与零件对称中心。
  - **阶梯剖 (`stepped`)**：三段独立手柄，分别拖动第 1 阶剖切面、第 2 阶剖切面及中间转折位置。
  - **斜剖旋转**：拖动独立剖视图控制线两端的青色圆点手柄即可任意旋转斜剖倾角（含 `5°` 角度吸附）。
- **带内孔孤岛的 `ANSI31` 剖面线**：利用 OpenCascade `OuterWire` 拓扑分离断面外轮廓与内部通孔边界，生成带内孔孤岛的原生 AutoCAD `HATCH` 实体，**确保孔腔内部绝不误画剖面线**。

### 4. 全局 + 单视图精细虚线控制
- **自由定制内部不可见轮廓虚线**：既提供**全局细虚线总开关**，也支持对**每个基本视图、立体视图、自定义视图、剖视图单独指定**（`跟随全局` / `开启虚线` / `关闭虚线`）。
- **国标图线重合裁除**：严格按 GB/T 4458.1 图线优先级（**粗实线 > 细虚线 > 细点画线**），自动对共线重叠线段做区间布尔差集，彻底消除 AutoCAD 中虚线叠在实线下方造成的重影。

### 5. 原生解析几何与规范 AutoCAD 图层体系
- **绝非碎线网格**：精确 `exact` 消隐模式下，圆孔输出为原生 AutoCAD `CIRCLE` / `ARC`，轴测圆孔输出为原生 `ELLIPSE`，直线棱边输出为原生 `LINE`，在 AutoCAD 中可直接捕捉圆心、象限点、中点进行尺寸标注。
- **内置 GB/T 4457.4 标准图层表**：

| 图层名称 | 用途说明 | AutoCAD 颜色 (ACI) | 线型 | 线宽 |
| :--- | :--- | :---: | :---: | :---: |
| `01_VISIBLE` | 可见外轮廓线（粗实线） | 7（白/黑） | `Continuous` | `0.50 mm` |
| `02_HIDDEN` | 不可见内部构造线（细虚线） | 4（青色） | `GB_DASHED` | `0.25 mm` |
| `03_CENTER` | 对称中心线、孔十字线、轴线 | 1（红色） | `GB_CENTER` | `0.25 mm` |
| `04_HATCH` | 金属断面 45° 剖面线 (`ANSI31`) | 8（灰色） | `Continuous` | `0.25 mm` |
| `05_TANGENT` | 曲面光滑过渡细实线 | 8（灰色） | `Continuous` | `0.25 mm` |
| `06_SECTION_SYM` | 剖切位置与转折粗短画符号 | 7（白/黑） | `Continuous` | `0.70 mm` |
| `07_ANNOTATION` | 视图名称、剖切箭头字母与尺寸标注 | 3（绿色） | `Continuous` | `0.25 mm` |
| `08_FRAME` | GB/T 14689 标准图框与标题栏 | 7（白/黑） | `Continuous` | `0.50 / 0.25 mm` |

---

## 📖 详细使用教程

### 一、桌面图形界面 (GUI) 四步出图

1. **导入 3D 数模**：直接将 `.step` / `.iges` / `.brep` / `.stl` 文件**拖入窗口**（或点击顶部 `📂 打开/拖入 3D 数模...`，也可先点 `📦 样件1` / `📦 样件2` 体验）。
2. **选择视图与虚线策略**：在左侧 **“1. 基本/立体视图与虚线”** 页勾选所需的主/俯/左/右/仰/后视图及默认立体视图，设置投影制式（第一角/第三角）以及全局或单视图虚线开关。
3. **（可选）添加剖视图或自定义斜视图**：
   - 切换到 **“2. 剖视图(鼠标拖动选位)”** 页，点击 `✂️ 开启鼠标拖动剖切`，直接在右侧 2D 视图上拖动橙色剖切线对准需要剖开的孔槽结构，松开鼠标自动生成剖视图。
   - 切换到 **“3. 自定义视图”** 页，可通过方位角/仰角或三维向量添加任意方向的向视图/斜视图。
4. **微调排版与一键导出**：如需手工微调某视图位置，可点选画布上方 `✋ 拖曳移动单个视图排版` 拖动视图；确认无误后点击顶部 **`💾 导出 AutoCAD DXF`** 或 **`📐 导出原生 DWG`**（同时支持导出高清 `PNG` / 矢量 `PDF` / `SVG`）。

---

### 二、命令行批量转换 (CLI) 用法

绿色免安装版中的 `CAD3DTo2D_CLI.exe`（或源码 `python main.py`）支持全部参数化脚本调用：

```powershell
# 1. 开箱默认转换（自动输出：主视图 + 俯视图 + 左视图 + 正等轴测立体图，含内部虚线）
.\CAD3DTo2D_CLI.exe samples\slotted_bracket.step -o output\bracket.dxf --preview output\bracket.png

# 2. 输出主/俯/左/右四视图 + 立体图 + 自定义B向斜视图，单独关闭右视图虚线，直接导出原生 DWG
.\CAD3DTo2D_CLI.exe samples\slotted_bracket.step -o output\bracket_4views.dwg `
    --views front top left right `
    --view-hidden right=off `
    --custom "B:az=-38,el=24:hidden=on:mark=front:label=B向斜视图" `
    --overall-dims --part-name "非对称底槽支座"

# 3. 主视图改画右半剖 + 独立阶梯剖视图（在 Y=+25mm 销孔处阶梯转折）
.\CAD3DTo2D_CLI.exe samples\flange_housing.step -o output\housing_sec.dxf `
    --views front top left `
    --section "A:front:mode=half:half_side=right:replace=front:mark=top" `
    --section "B:front:mode=stepped:offset=0:offset2=25:split=12:mark=top"

# 4. 全局不画细虚线 + 关闭默认立体图
.\CAD3DTo2D_CLI.exe samples\flange_housing.step -o output\exterior_only.dxf --no-hidden --no-iso

# 5. 使用 JSON 配置文件一键批量出图
.\CAD3DTo2D_CLI.exe -c examples\example_config.json
```

<details>
<summary>📋 点击展开查看完整 CLI 命令行参数表</summary>

| 参数选项 | 说明 |
| :--- | :--- |
| `input` | 输入 3D 数模路径（支持 `.step/.stp/.iges/.igs/.brep/.stl`） |
| `--gui` | 启动桌面交互式可视化界面（无参数运行时默认启动 GUI） |
| `-o, --output` | 输出图纸路径（`.dxf` 或 `.dwg`） |
| `--preview` | 同步导出预览图（`.png` / `.pdf` / `.svg`），配合 `--dark-preview` 可选深色背景 |
| `--views ...` | 指定正交基本视图：`front` `top` `left` `right` `bottom` `rear` |
| `--projection` | `first`（第一角投影，国标默认）或 `third`（第三角投影） |
| `--iso` / `--no-iso` | 开启（默认）或关闭默认立体视图输出 |
| `--iso-dir` | 立体图视角预设：`iso` / `iso_fl` / `iso_br` / `iso_bl` / `dimetric` |
| `--hidden` / `--no-hidden` | 全局开启（默认）或关闭细虚线表达内部不可见构造 |
| `--view-hidden VIEW=on\|off` | 单视图独立虚线开关（可多次传入，如 `--view-hidden right=off`） |
| `--section SPEC` | 添加剖视图：`代号:法向[:mode=full\|half\|stepped][:offset=数值][:replace=视图名][:mark=视图名][:hidden=on\|off]` |
| `--custom SPEC` | 添加自定义视图：`代号:方向或az=..,el=..[:hidden=on\|off][:mark=视图名][:label=标题]` |
| `--paper` / `--scale` | 图幅（`auto` / `A0`~`A4` / `none`）与比例（`auto` / `1:1` / `1:2` / `2:1` 等） |
| `--hlr` | `exact`（精确 B-Rep 解析曲线消隐，默认）或 `poly`（快速三角网格消隐） |
| `--overall-dims` | 自动在主/俯视图附加长宽高总体线性尺寸标注 |
| `-c, --config` | 读取 JSON 配置文件（可用 `--save-config` 将命令行参数导出为 JSON 模板） |

</details>

---

## 🛠️ 源码运行与二次打包指南

### 项目目录结构

```text
3D-Model-to-AutoCAD/
├── cad_proj/                   # 核心三维几何消隐、排版与导出引擎包
│   ├── math3d.py               # 3D/2D 正交基变换、球面角与机械制图参考系
│   ├── entities.py             # 解析二维图元、带内孔孤岛填充域与共线虚线裁除算法
│   ├── occ_engine.py           # OpenCascade 模型加载、同域面合并、精确 HLR 消隐与全/半/阶梯/斜剖布尔引擎
│   ├── layout.py               # 第一角/第三角严格三维锚点对齐排版、剖切符号自动投射与标准图幅比例匹配
│   ├── dxf_exporter.py         # 国标图层/线宽/标题栏 DXF R2010 导出与 AutoCAD/ODA 原生 DWG 转换
│   ├── renderer.py             # Matplotlib 2D 高保真图纸渲染与 3D 剖切平面空间线框渲染
│   └── win_dnd.py              # 64 位 Windows 原生文件拖放 (WM_DROPFILES) 纯 ctypes 封装
├── gui.py                      # 桌面可视化交互主程序 (文件拖入 / 鼠标拖动剖切线 / 视图拖曳排版)
├── main.py                     # CLI 命令行主入口
├── generate_samples.py         # 参数化生成两套测试三维机械零件 STEP 数模脚本
├── build_tools/                # Windows EXE 自动化构建工具集
│   ├── build_exe.py            # PE 动态库精确闭包分析与单文件版 + 绿色目录版一键打包脚本
│   ├── make_icon.py            # 多尺寸高清工程制图 .ico 图标生成脚本
│   └── rthook_ocp.py           # PyInstaller 冻结态 OpenCascade 动态库预加载钩子
├── samples/                    # 内置标准三维测试零件 (flange_housing.step, slotted_bracket.step)
├── examples/                   # JSON 批量配置模板 (example_config.json)
└── tests/                      # 端到端几何对齐、剖面孤岛、DWG/DXF 实体与 GUI 自动化测试套件
```

### 从源码运行与重新打包 EXE

```powershell
# 1. 克隆仓库并创建虚拟环境 (推荐 Python 3.11 / 3.12 x64)
git clone https://github.com/tony-wang1992/3D-Model-to-AutoCAD.git
cd 3D-Model-to-AutoCAD
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 2. 启动图形界面
.\.venv\Scripts\python gui.py

# 3. 运行全套自动化验证测试
.\.venv\Scripts\python tests\verify_all.py

# 4. 一键重新编译生成单文件版与绿色免安装版 EXE 成品（输出至 release/ 目录）
.\.venv\Scripts\python build_tools\build_exe.py
```

---

## 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源发布，欢迎自由使用、修改与提交 Issue / PR！
