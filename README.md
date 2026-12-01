<details>
<summary><b>📖 点击展开简体中文介绍 (Click to expand Simplified Chinese)</b></summary>

# WorksDownloader v2.0.0（作品鉴赏downloader）

面向创作者与个人学习者的 Windows 本地公开作品归档桌面工具，支持 **抖音、小红书（国内版 `xiaohongshu.com` 与海外版 `rednote.com`）、微博、X（Twitter）、哔哩哔哩（B站）** 五个平台的作品盘点、原画质核验保存与本地分类管理。

> **新手上手**：完整的安装、首次路径设置、5 平台登录同步、盘点下载、常看作者管理与常见问题排查，请查看 [**《详细使用指南 (USAGE.md)》**](./USAGE.md)；完整迭代记录请查看 [**《v1.8.8 – v2.0.0 更新日志》**](./CHANGELOG-v1.8.8-v2.0.0.md)。

---

## 免责声明（使用前必读）

> **重要提示：**
> 1. **仅限合规用途**：本软件仅用于**个人学习、技术研究与创作者备份自有公开作品**，**绝不绕过任何平台的付费、会员或私密权限**。
> 2. **尊重原创版权**：请严格遵守所在地区法律法规与各平台用户协议，尊重原作者的著作权、肖像权与隐私权，严禁用于任何商业用途、公开二次分发或侵权行为。
> 3. **24 小时侵权删除**：如所保存的内容涉及侵权、违约或版权方提出异议，请使用者于 **24 小时内** 自行彻底删除相关文件。
> 4. **责任自负**：因使用本软件或所保存内容产生的一切法律责任与风险均由使用者自行承担，软件作者不承担任何连带责任。

软件每次启动均会弹出 **5 秒强制阅读倒计时免责声明弹窗**，须勾选同意后方可进入使用；选择不同意将立即安全退出。

---

## v2.0.0 核心亮点与功能

- **五大平台原画质归档（抖音 / 小红书 & RedNote / 微博 / X / B站）**
  - **抖音 / 小红书**：支持作者主页与单作品链接解析、实况图（Live Photo）无损下载；公开内容支持免登录优先尝试。
  - **小红书双域名独立共存 & v2.0.0 常看秒级更新**：国内 `www.xiaohongshu.com` 与海外 `www.rednote.com` 拥有完全独立的 Cookie 通道与按域名自动路由；v2.0.0 重写批量常看超时调度，并新增已登录主页 HTML `__INITIAL_STATE__` 快速通道、`read-daemon` 批量复用、HTTP 429 重试与非鉴权 HTML 自动兜底，彻底解决国内域名批量检查更新超时/失败问题。
  - **微博**：通过 `is_own_original_status` 严格只抓取作者本人原创图片、实况动图与视频，自动过滤点赞/转发/非本人动态。
  - **X（Twitter）**：支持原图（`name=orig`）与视频盘点下载、过滤转推、每分钟 10 件速率保护、「继续盘点」续扫及 `queryId` 自动刷新。
  - **哔哩哔哩（B站）**：采用「免登录优先 + 可选登录解锁 1080P」策略，支持空间主页与 `BV`/`b23.tv` 单视频、WBI 签名与访客合集兜底。
  - **原画质严格核验**：自动校验源站最高规格并在卡片与历史记录中准确标注「**原画质**」（区别于云端二次转码「已下载」）。
- **5 平台统一登录同步体系**
  - 支持 **Firefox 火狐浏览器（推荐）**、**内置应用窗口登录（WebView2）**、**内置 5 平台 Chrome/Edge Manifest V3 一键同步插件（`browser-extension/`）** 以及 **手动导入 `cookies.txt` / 请求头**。
  - 所有登录态仅保存在你自己的本机数据目录（`%LOCALAPPDATA%\WorksAppreciationDownloader`），绝不上传外部服务器。
- **常看作者管理与历史档案**
  - 支持无限名额图钉置顶、长按卡片 / 拖动左侧手柄自定义排序、添加备注与一键检查更新。
  - 支持点击作者头像查看 **作者历史档案**（本地快照缓存历史头像、历史昵称、账号与 ID）。
  - 支持单字符起模糊搜索（按昵称 / ID / 账号 / 备注快速滚动定位），内置 `/api/author-avatar` 防盗链头像本地缓存。
- **暂停续传、作品检索与统一保存路径**
  - 支持 **「暂停下载」** 与关闭软件/重启电脑后的 **「继续未完成下载」**，内置「建议每 3 小时一次性下载不超 120 条作品」防风控提示。
  - 支持文案关键词实时搜索高亮定位，以及年 / 月 / 日日历选择器按发布日期跳转。
  - **首次干净初始化**：默认自动探测本机非系统固定盘并初始化为 `<盘符>\WorksDownloader`（如 `D:\WorksDownloader`，若仅系统盘则使用 `C:\WorksDownloader`），按 `<根目录>\<平台>\<作者昵称（账号）>` 分类归档；本地 SQLite 完整记忆历史。

---

## 安全与透明构建说明（关于 Windows SmartScreen）

由于个人开源项目未购买商业 EV 代码签名证书，首次在 Windows 上运行安装包或便携版 EXE 时，系统可能会弹出 **Windows Defender SmartScreen「未知发布者」** 提示。

为确保公开透明、可独立验证，本仓库采取以下措施：

1. **完整开源**：全部前后端源码与打包脚本均在本仓库公开，无任何闭源模块或个人隐私数据。
2. **GitHub Actions 自动构建**：GitHub Releases 发布的 `WorksDownloader-v2.0.0-Setup.exe` 安装包与 `WorksDownloader-v2.0.0-Portable.exe` 便携版均由 GitHub 官方 `windows-latest` 托管环境通过 [`.github/workflows/release.yml`](./.github/workflows/release.yml) 自动构建并生成 `SHA256SUMS.txt` 校验文件。
3. **可本地自行复现与隐私审计**：克隆本仓库后可直接运行 `scripts/privacy_audit.py` 与 `build_exe.bat` 本地构建。

下载后可通过 PowerShell 核对校验值：

```powershell
Get-FileHash .\WorksDownloader-v2.0.0-Portable.exe -Algorithm SHA256
```

---

## 从源码运行与本地打包

### 环境要求

- Windows 10 / 11（64 位，系统已内置 Microsoft Edge WebView2）
- Python 3.11+（推荐 3.13）
- Node.js 20+（用于准备小红书解析运行库）

### 开发模式运行

```powershell
python -m pip install -r requirements.txt
python scripts/prepare_runtime.py
python server.py
```

### 一键构建单文件 EXE

```powershell
.\build_exe.bat
```

构建完成后输出位于 `dist\WorksDownloader-v2.0.0-Public.exe`。若本地已安装 Inno Setup 6，可执行 `iscc installer\setup.iss` 生成 `WorksDownloader-v2.0.0-Setup.exe` 安装包。

### 运行测试与隐私审计

```powershell
python scripts/privacy_audit.py
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 开源协议

本项目基于 **GNU General Public License v3.0 (GPL-3.0)** 协议开源，详见 [LICENSE](./LICENSE) 与 [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md)。

</details>

---

# WorksDownloader v2.0.0

A Windows desktop tool for locally archiving public creator works, built for creators and individual learners. It supports cataloging, original-quality verification, and categorized local management for **Douyin, Xiaohongshu (`xiaohongshu.com` & `rednote.com`), Weibo, X (Twitter), and Bilibili**.

> **Getting Started**: For complete installation, initial path setup, 5-platform cookie sync, cataloging & downloading, favorite creator management, and troubleshooting, see [**USAGE.md**](./USAGE.md). For full release notes, see [**CHANGELOG-v1.8.8-v2.0.0.md**](./CHANGELOG-v1.8.8-v2.0.0.md).

---

## Disclaimer (Must Read Before Use)

> **Important Notice:**
> 1. **Compliant Use Only**: This software is strictly for **personal learning, technical research, and creators backing up their own public works**. It **never bypasses any platform's paywalls, memberships, or privacy permissions**.
> 2. **Respect Copyright**: Please strictly comply with local laws, regulations, and each platform's Terms of Service. Respect the original authors' copyrights, portrait rights, and privacy rights. Commercial use, public redistribution, or any infringing behavior is strictly prohibited.
> 3. **24-Hour Infringement Deletion**: If any saved content involves infringement, breach of contract, or an objection from the copyright holder, the user must permanently delete the relevant files within **24 hours**.
> 4. **Use at Your Own Risk**: Users assume all legal responsibilities and risks arising from the use of this software or the saved content. The software author bears no joint or several liability.

Every time the software launches, a mandatory 5-second countdown disclaimer pop-up appears. You must check "Agree" to proceed; selecting "Disagree" immediately and safely exits the program.

---

## What's New & Core Features in v2.0.0

- **Five-Platform Original-Quality Archiving (Douyin / Xiaohongshu & RedNote / Weibo / X / Bilibili)**
  - **Douyin / Xiaohongshu**: Profile & single-post cataloging, Live Photo support, and login-free public attempts.
  - **Dual-Domain Xiaohongshu & v2.0.0 Update Fix**: Independent cookie channels and automatic domain routing for mainland `www.xiaohongshu.com` and international `www.rednote.com`. v2.0.0 fixes batch update check timeouts (`60s` shared deadline starvation) with a sliding per-author watchdog, logged-in profile HTML `__INITIAL_STATE__` fast path, persistent `read-daemon` `user-posts` reuse, HTTP 429 retries, `v2 -> v1` endpoint fallback, and non-auth HTML fallback.
  - **Weibo**: Strictly catalogs only original images, Live Photos, and videos posted by the author (`is_own_original_status`), filtering out likes and reposts.
  - **X (Twitter)**: Supports original images (`name=orig`) and videos, filters retweets, enforces a 10 items/min pagination guard with manual "Continue" and automatic `queryId` refresh.
  - **Bilibili**: Guest-first cataloging with WBI signing and `412` public seasons/series fallback, plus optional login to unlock 1080P.
  - **Verified Original Quality**: Distinguishes verified source originals ("原画质") from re-encoded CDN derivatives ("已下载") in work cards and history.
- **5-Platform Login & Cookie Sync**
  - Supports **Firefox (Recommended)**, **In-App WebView2 Window Login**, the bundled **Chrome/Edge Manifest V3 One-Click Sync Extension (`browser-extension/`)**, and **manual `cookies.txt` / header import**.
  - All sessions are stored strictly locally in `%LOCALAPPDATA%\WorksAppreciationDownloader` and never uploaded externally.
- **Favorite Creators & Profile History**
  - Unlimited pinning, drag-and-drop reordering, custom notes, one-character fuzzy search, local `/api/author-avatar` hotlink proxy cache, and per-author **profile history snapshots** (archived avatars, nicknames, handles, and IDs).
- **Pause/Resume, Work Search & Unified Save Path**
  - Supports **Pause Download** and cross-restart **Resume Last Task**, keyword search highlighting, and Year/Month/Day calendar jump.
  - Clean public initialization automatically selects `<Drive>:\WorksDownloader` (first non-system fixed drive on Windows, e.g., `D:\WorksDownloader`, falling back to `C:\WorksDownloader`) and organizes into `<Root>\<Platform>\<Creator (Account)>` with persistent SQLite history.

---

## Security & Transparent Build (Regarding Windows SmartScreen)

Because this is an independent open-source project without a commercial EV code signing certificate, Windows may display a **Windows Defender SmartScreen "Unknown Publisher"** warning the first time you run the installer or portable EXE.

1. **Fully Open Source**: All frontend/backend source code and packaging scripts are publicly available in this repository, with zero personal data (`scripts/privacy_audit.py` verified).
2. **Automated GitHub Actions Builds**: GitHub Releases builds (`WorksDownloader-v2.0.0-Setup.exe` & `WorksDownloader-v2.0.0-Portable.exe`) are compiled on `windows-latest` via [`.github/workflows/release.yml`](./.github/workflows/release.yml) alongside `SHA256SUMS.txt`.
3. **Reproducible Local Builds**: Clone the repository and run `build_exe.bat` locally.

```powershell
Get-FileHash .\WorksDownloader-v2.0.0-Portable.exe -Algorithm SHA256
```

---

## Running from Source & Local Packaging

### Requirements

- Windows 10 / 11 (64-bit, with built-in Microsoft Edge WebView2)
- Python 3.11+ (3.13 recommended)
- Node.js 20+ (to prepare the Xiaohongshu runtime)

### Development Mode

```powershell
python -m pip install -r requirements.txt
python scripts/prepare_runtime.py
python server.py
```

### One-Click Single-File EXE Build

```powershell
.\build_exe.bat
```

Output will be located at `dist\WorksDownloader-v2.0.0-Public.exe`. If Inno Setup 6 is installed locally, run `iscc installer\setup.iss` to generate `WorksDownloader-v2.0.0-Setup.exe`.

### Running Tests & Privacy Audit

```powershell
python scripts/privacy_audit.py
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## License

This project is open-sourced under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](./LICENSE) and [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md) for details.
