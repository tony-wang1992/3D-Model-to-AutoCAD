"""将 EXE 成品发布至 GitHub Releases (v1.0.0)：
自动创建详细中文 Release 发布说明页面，并流式上传：
  1. CAD3DTo2D_SingleFile_v1.0.0.exe  (单文件独立版 EXE)
  2. CAD3DTo2D_Portable_v1.0.0.zip    (绿色免安装秒开版 ZIP，含 GUI 与 CLI)
"""
from __future__ import annotations

import http.client
import json
import os
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

OWNER = "tony-wang1992"
REPO = "3D-Model-to-AutoCAD"
TAG = "v1.0.0"

RELEASE_TITLE = "3D数模转CAD v1.0.0 正式版 —— 免安装单文件 EXE & 绿色秒开版发布"

RELEASE_BODY = """## 🎉 3D数模转CAD (3D-Model-to-AutoCAD) v1.0.0 正式发布

将三维机械数模（**STEP / STP / IGES / IGS / BREP / STL**）一键转换为符合 **GB/T 4458.1 & ISO 128 机械制图标准** 的 AutoCAD 2D 工程图（**原生 `.dwg` / 标准 `.dxf` / `PDF` / `SVG` / `PNG`**）。

---

### 📥 Windows 免安装成品下载说明（无需安装 Python）

请在下方 **Assets（资产）** 栏中根据需求任选其一下载：

1. 🔹 **`CAD3DTo2D_SingleFile_v1.0.0.exe`**（`116.1 MB` —— **单文件独立版，推荐日常快速使用**）
   - 单个 `.exe` 可执行文件，已内置全部三维消隐内核与两套测试机械零件 `.step` 数模。
   - 下载后**直接双击即可运行**；也支持将任意 `.step/.iges/.brep/.stl` 文件**直接拖入软件窗口**或**拖到该 `.exe` 图标上**打开。

2. 🔹 **`CAD3DTo2D_Portable_v1.0.0.zip`**（`127.5 MB` —— **绿色免安装秒开版，推荐高频使用与脚本批处理**）
   - 下载后**完整解压**到任意文件夹，双击目录内的 **`CAD3DTo2D.exe`** 即可 **`< 1 秒` 极速秒开界面**。
   - 同目录附带 **`CAD3DTo2D_CLI.exe`** 命令行批量转换程序、`samples/` 示例 3D 数模与 `examples/` JSON 配置模板。

> **💡 Windows 首次运行提示**：若 Windows SmartScreen 弹出蓝色提示框（*“Windows 已保护你的电脑”*），请点击 **“更多信息” → “仍要运行”** 即可启动。

---

### ✨ v1.0.0 核心特性

- **机械制图正交投影严格对齐**：支持第一角画法（国标默认）与第三角画法；主、俯、左、右、仰、后视图采用统一三维坐标锚点排版，严格满足**主俯长对正、主左/主右高平齐、俯左/俯右宽相等**。
- **默认自动输出立体视图**：开箱默认包含正等轴测立体图（支持切换 5 种轴测视角及独立虚线开关）。
- **全能拖曳交互**：支持从 Windows 文件夹直接拖入 3D 数模/JSON 配置、画布左键平滑拖曳漫游、滚轮定点缩放，以及单视图自由拖曳移动排版。
- **鼠标拖动可视化选取剖切位置**：在 2D 视图上直接拖动橙色剖切线调整全剖/半剖/阶梯剖位置（靠近圆孔自动磁吸孔心 `◎`），拖动两端圆点可自由旋转斜剖角度，3D 视图实时同步显示半透明红色剖切面；剖面线 (`ANSI31`) 自动识别内孔孤岛，孔内绝不误画剖面线。
- **全局 + 单视图独立细虚线控制**：自由控制每个视图是否用细虚线表达内部不可见构造，自动按国标优先级裁除被粗实线遮挡的共线虚线。
- **原生解析几何与原生 DWG 直出**：输出真实 `LINE`、`CIRCLE`、`ARC`、`ELLIPSE`、`HATCH`、`DIMENSION` 及 GB 图层/线宽/标题栏；自动探测本机 AutoCAD (`accoreconsole.exe`) 或 ODA 直出原生二进制 `.dwg`。

---

### 🔐 SHA256 文件完整性校验

```text
CAD3DTo2D_SingleFile_v1.0.0.exe : 945c53bf8718dca42050ffbba32aa2773cf3d4703552eafcbb05eda548819e37
CAD3DTo2D_Portable_v1.0.0.zip   : c524a55ef54da987feae62e390b27c9ea28761ef11fee1bba6536be74fdc3682
```
"""


def get_token() -> str:
    out = subprocess.check_output(
        ["git", "credential-manager", "get"],
        input=b"protocol=https\nhost=github.com\n",
    ).decode("utf-8")
    for line in out.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("未从 Git Credential Manager 获取到令牌")


def gh_json_req(token: str, method: str, url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "3D-Model-to-AutoCAD-Release-Uploader")
    if data is not None:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        return e.code, (json.loads(body) if body.startswith("{") else {"raw": body})


def create_or_update_release(token: str) -> dict:
    code, existing = gh_json_req(
        token, "GET", f"https://api.github.com/repos/{OWNER}/{REPO}/releases/tags/{TAG}"
    )
    payload = {
        "tag_name": TAG,
        "target_commitish": "main",
        "name": RELEASE_TITLE,
        "body": RELEASE_BODY,
        "draft": False,
        "prerelease": False,
    }
    if code == 200 and "id" in existing:
        rel_id = existing["id"]
        _, updated = gh_json_req(
            token, "PATCH", f"https://api.github.com/repos/{OWNER}/{REPO}/releases/{rel_id}", payload
        )
        return updated
    code, created = gh_json_req(
        token, "POST", f"https://api.github.com/repos/{OWNER}/{REPO}/releases", payload
    )
    if code not in (200, 201):
        raise RuntimeError(f"创建 Release 失败 ({code}): {created}")
    return created


def upload_asset_streaming(
    token: str,
    release_obj: dict,
    file_path: str,
    asset_name: str,
    asset_label: str,
    content_type: str,
) -> str:
    # 若存在同名旧资产先删除以便干净覆盖
    for a in release_obj.get("assets", []):
        if a.get("name") == asset_name:
            gh_json_req(
                token,
                "DELETE",
                f"https://api.github.com/repos/{OWNER}/{REPO}/releases/assets/{a['id']}",
            )

    file_size = os.path.getsize(file_path)
    qs = urllib.parse.urlencode({"name": asset_name, "label": asset_label})
    path_query = f"/repos/{OWNER}/{REPO}/releases/{release_obj['id']}/assets?{qs}"

    for attempt in range(1, 4):
        t0 = time.time()
        print(f"  [上传尝试 {attempt}/3] {asset_name} ({file_size / (1024*1024):.1f} MB) ...")
        ctx = ssl.create_default_context()
        conn = http.client.HTTPSConnection("uploads.github.com", timeout=300, context=ctx)
        try:
            conn.putrequest("POST", path_query)
            conn.putheader("Authorization", f"Bearer {token}")
            conn.putheader("Accept", "application/vnd.github+json")
            conn.putheader("User-Agent", "3D-Model-to-AutoCAD-Release-Uploader")
            conn.putheader("Content-Type", content_type)
            conn.putheader("Content-Length", str(file_size))
            conn.endheaders()

            sent = 0
            chunk_sz = 1024 * 1024  # 1 MB chunks
            last_pct = -1
            with open(file_path, "rb") as f:
                while True:
                    buf = f.read(chunk_sz)
                    if not buf:
                        break
                    conn.send(buf)
                    sent += len(buf)
                    pct = int(sent * 100 / file_size)
                    if pct // 20 > last_pct // 20:
                        last_pct = pct
                        print(f"    进度: {pct}% ({sent / (1024*1024):.1f} / {file_size / (1024*1024):.1f} MB)")

            resp = conn.getresponse()
            resp_body = resp.read().decode("utf-8", errors="ignore")
            if resp.status in (200, 201):
                data = json.loads(resp_body)
                dt = time.time() - t0
                print(f"  [OK] 上传完成 ({dt:.1f}s): {data['browser_download_url']}")
                return data["browser_download_url"]
            print(f"  [WARN] HTTP {resp.status}: {resp_body[:300]}")
        except Exception as exc:
            print(f"  [WARN] 上传异常: {exc}")
        finally:
            conn.close()
        time.sleep(3)

    raise RuntimeError(f"上传资产失败: {asset_name}")


def main() -> None:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assets_dir = os.path.join(here, "release", "github_assets")
    token = get_token()

    rel = create_or_update_release(token)
    print(f"[Release Ready] {rel['html_url']}")

    u1 = upload_asset_streaming(
        token,
        rel,
        os.path.join(assets_dir, "CAD3DTo2D_SingleFile_v1.0.0.exe"),
        "CAD3DTo2D_SingleFile_v1.0.0.exe",
        "3D数模转CAD 单文件独立版 EXE (v1.0.0 双击即用)",
        "application/vnd.microsoft.portable-executable",
    )
    # 刷新 release 对象后上传第二个资产
    _, rel = gh_json_req(token, "GET", f"https://api.github.com/repos/{OWNER}/{REPO}/releases/{rel['id']}")
    u2 = upload_asset_streaming(
        token,
        rel,
        os.path.join(assets_dir, "CAD3DTo2D_Portable_v1.0.0.zip"),
        "CAD3DTo2D_Portable_v1.0.0.zip",
        "3D数模转CAD 绿色免安装秒开版 ZIP (含GUI秒开版+CLI命令行+示例STEP)",
        "application/zip",
    )
    print("ALL_RELEASE_ASSETS_UPLOADED_OK")
    print("URL1:", u1)
    print("URL2:", u2)


if __name__ == "__main__":
    main()
