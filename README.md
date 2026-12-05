# 作品下载助手 / WorksDownloader v2.1.2

| 平台 | 下载 | 实测体积 | 系统要求 |
| --- | --- | --- | --- |
| Windows（便携版） | [下载 Portable EXE](https://github.com/imaikemen/worksDownloader/releases/download/v2.1.2/WorksDownloader-v2.1.2-Portable.exe) | 47.1 MB | Windows 10 / 11，64 位 |
| Windows（安装版） | [下载 Setup EXE](https://github.com/imaikemen/worksDownloader/releases/download/v2.1.2/WorksDownloader-v2.1.2-Setup.exe) | 48.8 MB | Windows 10 / 11，64 位 |
| Android | [下载 APK](https://github.com/imaikemen/worksDownloader/releases/download/v2.1.2/WorksDownloader-v2.1.2-Android.apk) | 16.0 MB | Android 10 及以上，64 位 ARM64 |
| iOS | [下载无签名 IPA](https://github.com/imaikemen/worksDownloader/releases/download/v2.1.2/WorksDownloader-v2.1.2-iOS-Unsigned.ipa) | 24.0 MB | iOS 16.0 及以上，ARM64（Sideloadly / SideStore 自签） |

**v2.1.2 三端统一发布**：新增 **iOS 无签名 IPA**（支持后台防墓碑保活、全屏应用内登录、移动短链识别与灵动岛适配）；**Windows 与 Android 深度瘦身**（Windows 242.8 MB → 47.1 MB，Android 132.4 MB → 16.0 MB，100% 保留五大平台全部功能）；三端顶栏统一新增 **设置（`⚙️`）面板**（预览图缓存清理、6 通道登录账号查看与国内直连可用更新检查）。[安卓版使用与构建](./android/使用与构建.md) ｜ [iOS 版使用与自签指南](./ios/使用与构建.md)

**v2.1.2** brings unified **Windows, Android, and iOS** builds together in the [v2.1.2 release](https://github.com/imaikemen/worksDownloader/releases/tag/v2.1.2): a brand-new 24 MB iOS unsigned IPA with background keep-alive, 5x–8x smaller Windows (47.1 MB) and Android (16.0 MB) packages powered by native in-process media bridges, and a unified Settings (`⚙️`) panel across all three platforms.

## 🖼️ 三端界面预览（v2.1.2 实景渲染）

**Windows 桌面端**（输入链接、常看作者追踪、五平台登录态与作品原画质预览一屏直达）：

<p align="center">
  <img src="./docs/screenshots/windows-main.png" alt="WorksDownloader v2.1.2 Windows 桌面端界面" width="880" />
</p>

**Android 与 iOS 移动端**（原生移动排版、分享短链一键粘贴、常看作者横滑、作品选品与 `⚙️` 设置中心）：

<table>
  <tr>
    <td align="center" valign="top" width="33%">
      <img src="./docs/screenshots/android-main.png" alt="WorksDownloader v2.1.2 Android 主界面" width="255" /><br/>
      <sub><b>Android 主界面</b><br/>一键粘贴 · 常看作者横滑 · 应用内登录 · 目录选择</sub>
    </td>
    <td align="center" valign="top" width="33%">
      <img src="./docs/screenshots/ios-main.png" alt="WorksDownloader v2.1.2 iOS 盘点与作品预览" width="255" /><br/>
      <sub><b>iOS 盘点与选品界面</b><br/>移动端分享文案直贴 · 多类型筛选 · 批量勾选下载</sub>
    </td>
    <td align="center" valign="top" width="33%">
      <img src="./docs/screenshots/ios-settings.png" alt="WorksDownloader v2.1.2 设置中心与 iOS 后台保活" width="255" /><br/>
      <sub><b>三端通用「⚙️ 设置中心」</b><br/>iOS 后台防杀保活 · 缓存清理 · 6 通道账号 · 检查更新</sub>
    </td>
  </tr>
</table>

---

## 📖 软件内使用教程（Windows / Android / iOS 通用）

### 1. 登录与同步账号（强烈推荐「应用内登录」）
> 公开内容可直接尝试「免登录盘点」（B站默认免登录优先），但抖音/小红书/微博/X 完整主页列表与高画质通常需要登录态。所有登录信息**仅保存在你的本机设备**，绝不上传至任何服务器。

- **Windows 端（最省心）**：
  1. 在 **「2. 登录态 (Cookie)」** 下拉框选择平台（注意：**小红书（国内）** 与 **RedNote（海外）** 为独立通道，按需分别登录）。
  2. 点击 **「应用内窗口登录」**，在弹出的桌面网页窗口中扫码或验证码登录，完成后点 **「同步已登录 Cookie」** 即可生效（看到绿色 `已同步` 标签即成功）。
  3. *备选方式*：也可在 Firefox 浏览器登录对应网站后下拉选择 `Firefox`，或使用仓库内置的 Chrome/Edge 插件、手动导入 `cookies.txt`。
- **Android 端（强烈推荐应用内登录）**：
  1. 在 **「2. 登录态 (Cookie)」** 选择平台，直接点击 **「应用内登录」**（自动以电脑版网页打开，避免手机网页强制跳转 App）。
  2. 完成登录后，点左上角 **「登录工具 → 同步登录」** 即可自动写入并切回主界面。
- **iOS 端（强烈推荐应用内登录）**：
  1. 在 **「2. 登录态 (Cookie)」** 选择平台，直接点击 **「应用内登录」**（内置全屏桌面版视图，自动拦截跳转外部 App）。
  2. 完成登录后，点击顶部工具栏右侧的 **「同步登录」**，看到成功提示后点左上角 **「‹ 返回」** 即可直接盘点。

### 2. 粘贴链接并盘点作品
- **Windows**：在浏览器复制创作者主页链接或单个作品链接，粘贴到顶部输入框，点击 **「盘点作品」**。
- **Android / iOS**：在抖音、小红书、微博、B站或 X App 中点「分享 → 复制链接」，切回助手点击 **「一键粘贴」**（直接支持整段带中文的分享文案及 `v.douyin.com`、`iesdouyin.com`、`xhslink.com`、`b23.tv` 等手机短链自动解析），再点 **「盘点作品」**。

### 3. 筛选、查看原画质与批量下载
- 盘点完成后可按 **视频 / 图集 / 动图（实况图）** 分类筛选，支持输入关键词搜索文案或通过 **「按日期跳转」** 快速定位。
- 点击卡片勾选作品（已下载且通过源站画质核验的作品会显示绿色 **「原画质」** 徽章；图集/视频也可点 **「查看媒体」** 单独挑图或选清晰度），再点 **「下载选中作品」**。
- 下载途中可随时点 **「暂停下载」**，退出或重启后可点 **「继续未完成下载」** 断点续传。

### 4. 常看作者管理与本地保存位置
- 盘点作者主页后可点 **「加入常看作者」**，支持无限图钉置顶、自定义备注、拖动排序（手机端左右滑动浏览）、一键 **「检查更新」** 及勾选 **「自动下载更新」**。
- **本地保存目录**（均按 `<根目录>/<平台>/<作者昵称（账号）>` 自动归档）：
  - **Windows**：默认 `<非系统可用盘>\WorksDownloader`（首次启动可确认或随时在「下载路径」更改）。
  - **Android**：默认系统文件管理器的 **「下载 / 作品下载助手」**，可点 **「选择文件夹」** 自定义保存目录。
  - **iOS**：自动保存在系统 **「文件」App →「我的 iPhone」→「WorksDownloader」**，点 **「查看保存位置」** 即可直达。

### 5. 使用顶栏「⚙️ 设置中心」
点击右上角 `?` 旁的齿轮 **`⚙️`** 可随时进行维护：
- **预览图缓存管理**：查看盘点生成的 `.preview` 缩略图占用空间并一键清理（**绝不删除**已下载作品、历史记录、常看作者与登录态）。
- **各平台当前登录账号**：一眼核对 6 个平台通道当前用于盘点的账号与有效状态，支持手动刷新。
- **版本与检查更新**：多源探测 GitHub 最新版本，国内网络环境下也能直接检查更新。
- **iOS 后台防杀保活**（仅 iOS 显示）：默认 **「智能防杀保活（下载中 + 切后台 10 分钟）」**，切去抖音/小红书复制链接再切回不再被系统杀后台重载；也可按需切换「始终保活」或「关闭」。

<details>
<summary><b>📖 English: In-App Quick Start (Windows / Android / iOS)</b></summary>

1. **Sign In (In-App Login Recommended)**: Pick a platform under **Step 2 (Cookie)** — mainland `xiaohongshu.com` and international `rednote.com` use separate slots — tap **In-App Login**, sign in on the built-in desktop web view (which blocks external app redirects on mobile), and tap **Sync Login**. All cookies stay strictly local on your device.
2. **Paste & Catalog**: Copy any creator profile or single post share text/shortlink (`v.douyin.com`, `iesdouyin.com`, `xhslink.com`, `b23.tv`, etc.), tap **One-Tap Paste** on mobile (or paste on Windows), and click **Catalog Works** (or **Guest Catalog** for public content / Bilibili).
3. **Filter & Download Originals**: Filter by Video / Gallery / Live Photo, search by keyword or jump by date, select cards, and click **Download Selected**. Verified source originals are tagged cleanly and support pause/resume.
4. **Favorites & Storage**: Pin favorite creators, enable automatic updates, and access saved archives in `<Drive>:\WorksDownloader` (Windows), `Downloads/WorksDownloader` (Android), or the **Files app → On My iPhone → WorksDownloader** (iOS).
5. **Settings (`⚙️`)**: Safely clear `.preview` thumbnail cache, inspect active logged-in accounts across all 6 slots, check GitHub updates, and configure iOS background keep-alive (`Smart` / `Always` / `Off`).

</details>

### 📱 iOS 无签名 IPA 免费自签教程（Sideloadly + iTunes）

无需越狱、无需 99 美元开发者账号，普通免费 Apple ID 即可 3 分钟装到 iPhone / iPad（单 Bundle 仅占 1 个免费 App 槽位）：

1. **下载所需官方工具**（macOS 只需装 Sideloadly，无需安装 iTunes / iCloud）：
   - **Sideloadly（自签工具）**：[官网 sideloadly.io](https://sideloadly.io/) ｜ [Windows 64位直链](https://sideloadly.io/SideloadlySetup64.exe) ｜ [Windows 32位](https://sideloadly.io/SideloadlySetup32.exe) ｜ [macOS 版](https://sideloadly.io/SideloadlySetup.dmg)
   - **Apple 官方 iTunes（Windows 必装，⚠️ 切勿使用微软商店版）**：[Windows 64位独立安装包](https://www.apple.com/itunes/download/win64) ｜ [Windows 32位](https://www.apple.com/itunes/download/win32)
   - **Apple 官方 iCloud（Windows 独立版，推荐一并安装防报错）**：[Windows 独立安装包](https://updates.cdn-apple.com/2020/windows/001-39935-20200911-1A70AA56-F448-11EA-8CC0-99D41950005E/iCloudSetup.exe)
   - *注：如果电脑之前装过微软商店版 iTunes 或 iCloud，请先卸载再安装上述官网独立版。*
2. **连接设备并导入 IPA**：用数据线连接 iPhone 到电脑，在手机弹窗点 **「信任此电脑」**；打开 Sideloadly，确认 `iDevice` 已识别设备，将 `WorksDownloader-v2.1.2-iOS-Unsigned.ipa` 拖入窗口。
3. **签名并安装**：在 `Apple ID` 填入免费 Apple 账号（可用备用免费小号），点击 **Start**，按提示输入密码与 6 位双重验证码，等待进度提示 `Done` 即安装完成。
4. **手机端首次信任（仅第一次需要）**：
   - **开启开发者模式**（iOS 16+）：打开手机 `设置 → 隐私与安全性 → 开发者模式` 打开并按提示重启。
   - **信任证书**：打开 `设置 → 通用 → VPN 与设备管理` → 点击你的 Apple ID → 点「信任」。
5. **7 天续签与数据保留**：免费账号签名有效期为 **7 天**；到期前用**同一个 Apple ID** 重新连接 Sideloadly 覆盖签名（或勾选 Sideloadly Wi-Fi 自动续签 / 改用 [SideStore](https://sidestore.io/) 手机无线续签），**常看作者、登录态、下载历史与已保存作品全部保留，不会清空**。详细说明与故障排查见 [iOS 版使用与构建指南](./ios/使用与构建.md)。

<details>
<summary><b>📱 English: How to Self-Sign the iOS IPA with Sideloadly &amp; iTunes (Free)</b></summary>

1. **Download official tools** *(macOS users only need Sideloadly — skip iTunes/iCloud)*:
   - **Sideloadly**: [sideloadly.io](https://sideloadly.io/) | [Windows 64-bit](https://sideloadly.io/SideloadlySetup64.exe) | [Windows 32-bit](https://sideloadly.io/SideloadlySetup32.exe) | [macOS](https://sideloadly.io/SideloadlySetup.dmg)
   - **Apple iTunes (Windows non-Microsoft Store version required)**: [Windows 64-bit](https://www.apple.com/itunes/download/win64) | [Windows 32-bit](https://www.apple.com/itunes/download/win32)
   - **Apple iCloud (Windows non-Store version, recommended)**: [iCloudSetup.exe](https://updates.cdn-apple.com/2020/windows/001-39935-20200911-1A70AA56-F448-11EA-8CC0-99D41950005E/iCloudSetup.exe)
   - *Uninstall any Microsoft Store version of iTunes/iCloud first before installing the standalone web installers above.*
2. **Connect & load IPA**: Plug in your iPhone/iPad via USB and tap **Trust This Computer**. Open Sideloadly, verify your device appears under `iDevice`, and drag `WorksDownloader-v2.1.2-iOS-Unsigned.ipa` onto the window.
3. **Sign & install**: Enter any free Apple ID (a dedicated burner Apple ID works fine), click **Start**, complete password / 2FA verification, and wait for `Done`.
4. **First-time iOS setup**: Enable **Settings → Privacy & Security → Developer Mode** (reboot if prompted), then trust your Apple ID under **Settings → General → VPN & Device Management**.
5. **7-day refresh**: Free Apple IDs expire every 7 days. Re-sign with the **same Apple ID** (or enable Sideloadly Wi-Fi auto-refresh / [SideStore](https://sidestore.io/)) — all downloaded files, favorites, history, and cookies stay intact.

</details>

## 历次版本更新

| 版本 | 主要更新 |
| --- | --- |
| **v2.1.2** | **新增 iOS 无签名 IPA**（含后台防墓碑保活、移动端短链识别、应用内登录防跳 App 拦截）；**三端新增 `⚙️` 设置面板**（预览缓存清理、6 通道登录账号显示、国内可用检查更新）；**Windows 与 Android 深度精简**（移除 Node.js 与独立 FFmpeg，Windows 243 MB → 47 MB，Android 132 MB → 13.8 MB，完整保留全部功能）。 |
| **v2.1.1** | Windows 顶栏增加 GitHub 项目链接。Windows 与 Android 统一显示 v2.1.1，同一 Release 提供 EXE 和 APK。安卓版保留登录同步修复和覆盖安装能力。 |
| Android 2.2.0 测试版 | 修复预览，加入全屏网页登录、一键粘贴与清除、分享口令解析、常看作者横滑和覆盖安装。后续修订改善抖音和微博的登录态校验。 |
| **v2.1.0** | 常看作者可勾选检查后自动下载原画，新增「自动获取更新历史」。下载历史支持按作品名和作者输入单字查找。另有安卓版移植测试。 |
| **v2.0.0** | 改善国内小红书常看作者批量检查的速度与稳定性，发布 Windows 公共版。 |
| **v1.9.9** | 修正小红书原画质和实况图核验。 |
| **v1.9.8** | 小红书与 RedNote 登录态按域名独立保存，优化盘点和下载速度。 |
| **v1.9.7** | 加入暂停续传、作者历史档案、五平台浏览器插件登录与自定义图标。 |
| **v1.9.6** | 新增哔哩哔哩支持。 |
| **v1.9.5** | 新增 X（Twitter）支持，改进网络兼容。 |
| **v1.9.4** | 加入启动免责声明，优化小红书处理速度。 |
| **v1.9.3** | 加入单字符模糊搜索，改进常看作者分段盘点。 |
| **v1.9.2** | 微博仅保留作者原创作品，增加作品搜索和日期跳转。 |
| **v1.9.1** | 增加头像缓存、常看作者置顶与拖拽排序，统一保存路径。 |
| **v1.9.0** | 新增微博平台支持。 |
| **v1.8.9** | 改进小红书云端原图核验和常看作者界面。 |
| **v1.8.8** | 修复核心下载流程和稳定性问题。 |
| **v1.0.1** | GitHub 首个公开版本，支持抖音、小红书（含 RedNote）和微博。 |

旧版功能和修复细节见 [v1.8.8 至 v2.0.0 更新日志](./CHANGELOG-v1.8.8-v2.0.0.md)和 [GitHub 发布记录](https://github.com/imaikemen/worksDownloader/releases)。

<details>
<summary><b>📖 点击展开简体中文介绍 (Click to expand Simplified Chinese)</b></summary>

## Windows 版（作品鉴赏downloader）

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

## Windows 版核心功能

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
2. **发布文件校验**。v2.1.2 Release 附带 Windows EXE、Android APK 与 iOS IPA 的统一 `SHA256SUMS.txt`。
3. **可本地自行复现与隐私审计**：克隆本仓库后可直接运行 `scripts/privacy_audit.py` 与 `build_exe.bat` 本地构建。

下载后可通过 PowerShell 核对校验值：

```powershell
Get-FileHash .\WorksDownloader-v2.1.2-Portable.exe -Algorithm SHA256
```

---

## 从源码运行与本地打包

### 环境要求

- Windows 10 / 11（64 位，系统已内置 Microsoft Edge WebView2）
- Python 3.11+（推荐 3.13，无需单独安装 Node.js 或外部 FFmpeg）

### 开发模式运行

```powershell
python -m pip install -r requirements.txt
python server.py
```

### 一键构建单文件 EXE

```powershell
.\build_exe.bat
```

构建完成后输出位于 `dist\WorksDownloader-v2.1.2-Portable.exe`。本地安装 Inno Setup 6 后也可运行 `iscc installer\setup.iss` 构建 Windows 安装包。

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

## WorksDownloader for Windows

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

## Core Windows features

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
2. **Release checksums**. The v2.1.2 release includes a unified `SHA256SUMS.txt` for the Windows EXE/Setup, Android APK, and iOS IPA.
3. **Reproducible Local Builds**: Clone the repository and run `build_exe.bat` locally.

```powershell
Get-FileHash .\WorksDownloader-v2.1.2-Portable.exe -Algorithm SHA256
```

---

## Running from Source & Local Packaging

### Requirements

- Windows 10 / 11 (64-bit, with built-in Microsoft Edge WebView2)
- Python 3.11+ (3.13 recommended; no standalone Node.js or FFmpeg required)

### Development Mode

```powershell
python -m pip install -r requirements.txt
python server.py
```

### One-Click Single-File EXE Build

```powershell
.\build_exe.bat
```

Output will be located at `dist\WorksDownloader-v2.1.2-Portable.exe`. Run `iscc installer\setup.iss` with Inno Setup 6 to build a Windows installer locally.

### Running Tests & Privacy Audit

```powershell
python scripts/privacy_audit.py
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## License

This project is open-sourced under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](./LICENSE) and [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md) for details.
