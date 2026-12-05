Windows、Android 和 iOS 三端统一发布 **v2.1.2**。本次版本首次正式带来 **iOS 无签名 IPA**，同时完成了 **Windows 与 Android 的深度瘦身**，并在三端统一新增 **设置中心（`⚙️`）**。下载对应平台的文件即可：

- **Windows** ｜ `WorksDownloader-v2.1.2-Portable.exe`（免安装便携版）与 `WorksDownloader-v2.1.2-Setup.exe`（安装向导版）。体积从约 243 MB 精简至约 **47 MB**（瘦身约 80%），保留全部五大平台与原画质功能。
- **Android** ｜ `WorksDownloader-v2.1.2-Android.apk`（Android 10 及以上 ARM64 设备）。体积从约 132 MB 精简至约 **13.8 MB**（瘦身约 90%），零 FFmpeg / Node.js / Pillow 依赖，全面切至 Android 原生媒体桥。
- **iOS** ｜ `WorksDownloader-v2.1.2-iOS-Unsigned.ipa`（iOS 16.0 及以上 ARM64 iPhone / iPad，约 **23.2 MB**）。可用 Sideloadly / SideStore 免费自签，单 Bundle 仅占 1 个 App 槽位，7 天重签保留全部数据。[iOS 安装与自签指南](https://github.com/imaikemen/worksDownloader/blob/main/ios/%E4%BD%BF%E7%94%A8%E4%B8%8E%E6%9E%84%E5%BB%BA.md)

### v2.1.2 核心更新
- **全新 iOS 客户端（无签名 IPA）**：
  - 内嵌官方 Python 3.13 运行时与 Apple 原生 `ImageIO` / `AVFoundation` 媒体桥，支持抖音、小红书（国内/海外）、微博、X、B站五大平台盘点、登录同步与原画质下载。
  - 修复真机端多项体验细节：支持移动端分享短链（`iesdouyin.com` / `m.xiaohongshu.com` 等）、原生顶部登录工具栏与防跳转外部 App 拦截、内置 `SFSafariViewController` 浏览、灵动岛与底部横条安全区适配及前后台切换本地服务自愈。
  - 新增 **iOS 后台防墓碑保活机制**：支持「智能保活（默认：任务进行中及切后台 10 分钟内保持活跃）」「始终保活」「关闭」三档切换，切出复制链接再切回不再频繁杀后台重载。
- **三端统一「设置（`⚙️`）」面板**（位于顶栏 `?` 按钮旁）：
  - **预览缓存管理**：实时统计盘点生成的 `.preview` 预览图体积，一键安全清理，不影响已下载作品、历史记录、常看作者与登录态。
  - **各平台登录账号展示**：清晰展示抖音、小红书（国内）、RedNote（海外）、微博、X、B站 6 个独立通道当前生效的盘点账号。
  - **检查更新（国内直连友好）**：支持多源并发探测 GitHub 最新版本，无需额外网络工具即可检查更新。
- **Windows 与 Android 深度精简（100% 保留 v2.1.1 全部功能）**：
  - 全平台默认切换至纯 Python 小红书后端（`core/redbook_native.py`），彻底移除 Node.js 与 `node_modules`。
  - Windows 以进程内 `PyAV` 替代约 270 MB 独立 `ffmpeg.exe + ffprobe.exe` 并去除重复 `yt_dlp`；安装包从 ~243 MB 降至 ~47 MB。
  - Android 以系统原生 `MediaBridge`（`ImageDecoder` + `MediaMetadataRetriever` + `MediaExtractor`/`MediaMuxer`）替代 FFmpeg 与 Pillow；APK 从 ~132 MB 降至 ~13.8 MB。

### 📱 iOS 无签名 IPA 自签安装教程（Sideloadly + iTunes，0 元免费）
无需越狱或付费开发者账号，普通免费 Apple ID 即可在电脑上完成自签（单 Bundle 仅占 1 个免费 App 槽位）：

1. **下载官方工具**（macOS 只需安装 Sideloadly，无需 iTunes / iCloud）：
   - **Sideloadly（自签工具）**：[官网 sideloadly.io](https://sideloadly.io/) ｜ [Windows 64位直链](https://sideloadly.io/SideloadlySetup64.exe) ｜ [Windows 32位](https://sideloadly.io/SideloadlySetup32.exe) ｜ [macOS 版](https://sideloadly.io/SideloadlySetup.dmg)
   - **Apple 官方 iTunes（Windows 必装，⚠️ 请勿装微软商店版）**：[Windows 64位独立安装包](https://www.apple.com/itunes/download/win64) ｜ [Windows 32位](https://www.apple.com/itunes/download/win32)
   - **Apple 官方 iCloud（Windows 独立版，推荐配合安装）**：[iCloudSetup.exe](https://updates.cdn-apple.com/2020/windows/001-39935-20200911-1A70AA56-F448-11EA-8CC0-99D41950005E/iCloudSetup.exe)
   - *若电脑已安装微软商店版 iTunes / iCloud，请先卸载再装上述官网独立版。*
2. **安装与签名**：用数据线连接 iPhone 到电脑并在手机上点 **「信任此电脑」** → 打开 Sideloadly，把 `WorksDownloader-v2.1.2-iOS-Unsigned.ipa` 拖入窗口 → 填入免费 Apple ID（可用备用小号）点 **Start** 并完成双重认证，等待出现 `Done`。
3. **首次在手机上开启权限**：
   - 打开 `设置 → 隐私与安全性 → 开发者模式` 并按提示重启（仅首次）；
   - 打开 `设置 → 通用 → VPN 与设备管理` → 点击你的 Apple ID → 点「信任」。
4. **每 7 天续签不丢数据**：免费签名每 7 天到期，到期前用**同一个 Apple ID** 重新覆盖签名（或开启 Sideloadly Wi-Fi 续签 / 使用 [SideStore](https://sidestore.io/) 无线续签），**常看作者、登录态、历史与已保存作品完整保留**。

### 校验与使用说明
- 所有安装包 SHA-256 校验值见 `SHA256SUMS.txt`。[项目首页与历次更新](https://github.com/imaikemen/worksDownloader#历次版本更新)
- Windows 首次运行如遇 SmartScreen「未知发布者」提示，点击「更多信息 → 仍要运行」即可。
- Android 如手机已安装此前不同签名的旧版 APK，请先备份数据或卸载旧版后再安装新版；若使用相同密钥自行签名 Release 包则可直接覆盖升级。
- 本软件仅限个人学习、技术研究与创作者备份自有公开作品，不绕过任何付费或私密权限。

---

## WorksDownloader v2.1.2 (Windows / Android / iOS)

Unified **v2.1.2** release across **Windows, Android, and iOS**, introducing the first public **iOS unsigned IPA**, major binary slimming on Windows & Android, and a unified **Settings (`⚙️`)** panel.

- **Windows**: `WorksDownloader-v2.1.2-Portable.exe` & `WorksDownloader-v2.1.2-Setup.exe` (~47 MB, down from ~243 MB via in-process PyAV + pure-Python `redbook_native`, 100% feature parity).
- **Android**: `WorksDownloader-v2.1.2-Android.apk` (~13.8 MB, down from ~132 MB via Android SDK `ImageDecoder` + `MediaExtractor`/`MediaMuxer`, Android 10+ ARM64).
- **iOS**: `WorksDownloader-v2.1.2-iOS-Unsigned.ipa` (~23.2 MB, iOS 16+ ARM64, ready for Sideloadly / SideStore self-signing; includes anti-tombstone background keep-alive with Smart / Always / Off modes).

### What's New in v2.1.2
- **New iOS Port**: Zero-subprocess embedded Python 3.13 + Apple `ImageIO`/`AVFoundation` bridge, mobile share-link resolution, native login toolbar with app-jump blocking, Dynamic Island safe-area support, and background keep-alive.
- **Unified Settings (`⚙️`) Modal (All 3 Platforms)**: Preview thumbnail cache size inspection & safe cleanup, active logged-in account viewer across all 6 platform channels, and multi-source GitHub release update checker.
- **Massive Package Slimming**: Removed Node.js, `node_modules`, external FFmpeg/ffprobe binaries, and Android Pillow while preserving every v2.1.1 feature across Douyin, Xiaohongshu / RedNote, Weibo, X, and Bilibili.

### How to Self-Sign the iOS IPA (Sideloadly + iTunes, Free)
- **Tools**: [Sideloadly](https://sideloadly.io/) ([Win64](https://sideloadly.io/SideloadlySetup64.exe) / [Win32](https://sideloadly.io/SideloadlySetup32.exe) / [macOS](https://sideloadly.io/SideloadlySetup.dmg)); on Windows also install the **non-Microsoft Store** [Apple iTunes 64-bit](https://www.apple.com/itunes/download/win64) (and optionally [iCloudSetup.exe](https://updates.cdn-apple.com/2020/windows/001-39935-20200911-1A70AA56-F448-11EA-8CC0-99D41950005E/iCloudSetup.exe)).
- **Steps**: Connect iPhone via USB and tap *Trust* → drag `WorksDownloader-v2.1.2-iOS-Unsigned.ipa` into Sideloadly → enter any free Apple ID and click **Start** → on iPhone enable **Settings → Privacy & Security → Developer Mode** and trust your Apple ID under **Settings → General → VPN & Device Management**. Re-signing every 7 days with the same Apple ID preserves all data.

Verify file hashes against `SHA256SUMS.txt`. Strictly for personal learning, technical research, and creators backing up their own public works.
