import SafariServices
import UIKit
import WebKit

/// Main viewport hosting ``index.html`` served by the embedded local Python HTTP server.
final class MainViewController: UIViewController, WKNavigationDelegate, WKUIDelegate {
    private var webView: WKWebView?
    private var localOrigin: URL?
    private var currentToken: String?
    private var isLoaded = false
    private var webViewTerminated = false
    private var lastOfferedChangeCount: Int = -1
    private var activeClipboardAlert: UIAlertController?

    private let bootStack = UIStackView()
    private let spinner = UIActivityIndicatorView(style: .medium)
    private let statusLabel = UILabel()
    private let retryButton = UIButton(type: .system)

    override var preferredStatusBarStyle: UIStatusBarStyle {
        return webView != nil ? .lightContent : .default
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 0.961, green: 0.969, blue: 0.984, alpha: 1.0)
        NativeBridge.shared.mainController = self
        setupBootUI()
        beginStartup()
    }

    deinit {
        if NativeBridge.shared.mainController === self {
            NativeBridge.shared.mainController = nil
        }
    }

    private func setupBootUI() {
        bootStack.axis = .vertical
        bootStack.alignment = .center
        bootStack.spacing = 14
        bootStack.translatesAutoresizingMaskIntoConstraints = false

        statusLabel.font = .systemFont(ofSize: 16, weight: .medium)
        statusLabel.textColor = .label
        statusLabel.numberOfLines = 0
        statusLabel.textAlignment = .center

        retryButton.setTitle("重试", for: .normal)
        retryButton.titleLabel?.font = .systemFont(ofSize: 16, weight: .semibold)
        retryButton.isHidden = true
        retryButton.addTarget(self, action: #selector(onRetryTapped), for: .touchUpInside)

        bootStack.addArrangedSubview(spinner)
        bootStack.addArrangedSubview(statusLabel)
        bootStack.addArrangedSubview(retryButton)
        view.addSubview(bootStack)

        NSLayoutConstraint.activate([
            bootStack.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            bootStack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            bootStack.leadingAnchor.constraint(greaterThanOrEqualTo: view.leadingAnchor, constant: 24),
            bootStack.trailingAnchor.constraint(lessThanOrEqualTo: view.trailingAnchor, constant: -24),
        ])
    }

    @objc private func onRetryTapped() {
        beginStartup()
    }

    private func beginStartup() {
        statusLabel.text = "正在启动作品下载助手…"
        retryButton.isHidden = true
        spinner.startAnimating()

        guard let bundlePath = Bundle.main.path(forResource: "works-core", ofType: "zip") else {
            spinner.stopAnimating()
            statusLabel.text = "安装包缺少核心资源 works-core.zip。"
            retryButton.isHidden = false
            return
        }
        let statePath = PhotosAndStorage.shared.stateDirectory.path
        let archivePath = PhotosAndStorage.shared.archiveDirectory.path

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            do {
                let conn = try PythonRunner.shared().start(
                    withBundlePath: bundlePath,
                    statePath: statePath,
                    archivePath: archivePath
                )
                DispatchQueue.main.async {
                    guard let self = self else { return }
                    self.spinner.stopAnimating()
                    self.mountWebView(connection: conn)
                }
            } catch {
                DispatchQueue.main.async {
                    guard let self = self else { return }
                    self.spinner.stopAnimating()
                    self.statusLabel.text = error.localizedDescription.isEmpty
                        ? "下载组件启动失败，请重试。"
                        : error.localizedDescription
                    self.retryButton.isHidden = false
                }
            }
        }
    }

    private func mountWebView(connection: [String: Any]) {
        guard let urlStr = connection["url"] as? String,
              let url = URL(string: urlStr),
              let token = connection["token"] as? String else {
            statusLabel.text = "本地服务连接参数无效。"
            retryButton.isHidden = false
            return
        }
        localOrigin = url
        currentToken = token
        webViewTerminated = false

        let config = WKWebViewConfiguration()
        // Dedicated clean cookie store for 127.0.0.1 per launch (LoginViewController keeps .default()).
        config.websiteDataStore = .nonPersistent()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []

        // Clean URL path from /__ios_auth?token=... back to / and attach X-Works-Token header
        // to same-origin fetch() calls as belt-and-suspenders alongside the HttpOnly cookie.
        if let tokenJSONData = try? JSONSerialization.data(withJSONObject: [token], options: []),
           let tokenJSONArray = String(data: tokenJSONData, encoding: .utf8) {
            let bootstrapJS = """
                (() => {
                    try {
                        if (window.location.pathname === '/__ios_auth') {
                            window.history.replaceState(null, '', '/');
                        }
                    } catch {}
                    const __tok = (\(tokenJSONArray))[0];
                    const __origFetch = window.fetch.bind(window);
                    window.fetch = (input, init) => {
                        const opts = init ? Object.assign({}, init) : {};
                        const headers = new Headers(opts.headers || (input instanceof Request ? input.headers : undefined));
                        if (!headers.has('X-Works-Token')) {
                            headers.set('X-Works-Token', __tok);
                        }
                        opts.headers = headers;
                        return __origFetch(input, opts);
                    };
                })();
                """
            let script = WKUserScript(source: bootstrapJS, injectionTime: .atDocumentStart, forMainFrameOnly: true)
            config.userContentController.addUserScript(script)
        }

        let wv = WKWebView(frame: .zero, configuration: config)
        wv.translatesAutoresizingMaskIntoConstraints = false
        wv.navigationDelegate = self
        wv.uiDelegate = self
        wv.isOpaque = true
        wv.backgroundColor = UIColor(red: 0.961, green: 0.969, blue: 0.984, alpha: 1.0)
        wv.scrollView.backgroundColor = UIColor(red: 0.961, green: 0.969, blue: 0.984, alpha: 1.0)
        wv.scrollView.contentInsetAdjustmentBehavior = .never
        wv.allowsBackForwardNavigationGestures = false
        #if DEBUG
        if #available(iOS 16.4, *) {
            wv.isInspectable = true
        }
        #endif

        view.addSubview(wv)
        NSLayoutConstraint.activate([
            wv.topAnchor.constraint(equalTo: view.topAnchor),
            wv.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            wv.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            wv.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        bootStack.isHidden = true
        webView = wv
        setNeedsStatusBarAppearanceUpdate()

        // /__ios_auth?token=... directly returns 200 OK index.html + Set-Cookie (SameSite=Lax, HttpOnly).
        wv.load(URLRequest(url: authLaunchURL(origin: url, token: token)))

        if let compErr = connection["component_error"] as? String, !compErr.isEmpty {
            showToast(compErr)
        }
    }

    // MARK: - Foreground & UI Refresh

    private func authLaunchURL(origin: URL, token: String) -> URL {
        var authComps = URLComponents(url: origin, resolvingAgainstBaseURL: false)
        authComps?.path = "/__ios_auth"
        authComps?.queryItems = [URLQueryItem(name: "token", value: token)]
        return authComps?.url ?? origin
    }

    func handleReturnToForeground() {
        guard webView != nil else { return }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let state = PythonRunner.shared().ensureServerAlive()
            DispatchQueue.main.async {
                guard let self = self, let wv = self.webView else { return }
                var mustReload = self.webViewTerminated || !self.isLoaded || wv.url == nil
                if let state = state, (state["ok"] as? Bool) == true,
                   let newURLStr = state["url"] as? String,
                   let newOrigin = URL(string: newURLStr),
                   let newToken = state["token"] as? String {
                    let samePort = (state["same_port"] as? Bool) ?? true
                    if !samePort || self.localOrigin != newOrigin {
                        self.localOrigin = newOrigin
                        self.currentToken = newToken
                        mustReload = true
                    }
                }
                if mustReload, let origin = self.localOrigin, let token = self.currentToken {
                    self.webViewTerminated = false
                    self.isLoaded = false
                    wv.load(URLRequest(url: self.authLaunchURL(origin: origin, token: token)))
                    return
                }
                self.refreshFrontend()
                wv.evaluateJavaScript(
                    "if (typeof window.maybeOfferClipboard === 'function') window.maybeOfferClipboard();",
                    completionHandler: nil
                )
            }
        }
    }

    override func didReceiveMemoryWarning() {
        super.didReceiveMemoryWarning()
        DispatchQueue.global(qos: .utility).async {
            PythonRunner.shared().onEnterBackground()
        }
    }

    func refreshFrontend() {
        guard isLoaded else { return }
        webView?.evaluateJavaScript(
            "if (typeof loadCookieStatus === 'function') loadCookieStatus(false); if (typeof loadArchiveRoot === 'function') loadArchiveRoot();",
            completionHandler: nil
        )
    }

    // MARK: - Native Bridge Actions

    func openLogin(platform: String, title: String, urlString: String) {
        let controller = LoginViewController(platform: platform, pageTitle: title, startURLString: urlString) { [weak self] in
            self?.refreshFrontend()
        }
        controller.modalPresentationStyle = .fullScreen
        present(controller, animated: true)
    }

    func openExternalBrowser(urlString: String) {
        guard let url = URL(string: urlString), url.scheme?.lowercased() == "https" else { return }
        // Present SFSafariViewController instead of UIApplication.shared.open so iOS Universal Links
        // do NOT hijack Douyin/Weibo/Xiaohongshu URLs into installed third-party native apps.
        let config = SFSafariViewController.Configuration()
        config.entersReaderIfAvailable = false
        config.barCollapsingEnabled = true
        let safari = SFSafariViewController(url: url, configuration: config)
        safari.dismissButtonStyle = .done
        safari.modalPresentationStyle = .pageSheet
        let host = presentedViewController ?? self
        host.present(safari, animated: true)
    }

    func offerClipboard(automatic: Bool) {
        guard isLoaded, activeClipboardAlert == nil, presentedViewController == nil else { return }
        let pb = UIPasteboard.general
        guard pb.hasStrings else {
            if !automatic {
                showToast("剪贴板没有可粘贴的文字。")
            }
            return
        }
        let currentCount = pb.changeCount
        if automatic && currentCount == lastOfferedChangeCount {
            return
        }
        lastOfferedChangeCount = currentCount

        if !automatic {
            pasteClipboardNow()
            return
        }

        let alert = UIAlertController(
            title: "一键粘贴",
            message: "读取系统剪贴板里的分享内容，提取链接并替换上一次输入？",
            preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(title: "暂不", style: .cancel) { [weak self] _ in
            self?.activeClipboardAlert = nil
        })
        alert.addAction(UIAlertAction(title: "一键粘贴", style: .default) { [weak self] _ in
            self?.activeClipboardAlert = nil
            self?.pasteClipboardNow()
        })
        activeClipboardAlert = alert
        present(alert, animated: true)
    }

    private func pasteClipboardNow() {
        guard let text = UIPasteboard.general.string, !text.isEmpty, text.count <= 8192 else {
            showToast("剪贴板没有可用的分享文字。")
            return
        }
        if let jsonData = try? JSONSerialization.data(withJSONObject: [text], options: []),
           let jsonArray = String(data: jsonData, encoding: .utf8) {
            let js = "if (typeof window.applySharedLink === 'function') { const __arr = \(jsonArray); window.applySharedLink(__arr[0], '剪贴板'); }"
            webView?.evaluateJavaScript(js, completionHandler: nil)
        }
    }

    func showFilesAppInfo() {
        let alert = UIAlertController(
            title: "作品保存位置",
            message: "下载的作品会自动保存在系统「文件」App →「我的 iPhone」→「WorksDownloader」文件夹中，并支持在系统文件内直接浏览或分享到相册。",
            preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(title: "打开「文件」App", style: .default) { [weak self] _ in
            self?.openArchive(path: PhotosAndStorage.shared.archiveDirectory.path)
        })
        alert.addAction(UIAlertAction(title: "知道了", style: .cancel))
        present(alert, animated: true)
    }

    func openArchive(path: String) {
        let url = URL(fileURLWithPath: path)
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir) else {
            showToast("找不到该本地文件或目录。")
            return
        }
        if isDir.boolValue {
            // Open directly in Apple Files app via shareddocuments:// scheme
            let encoded = url.path.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? url.path
            if let filesURL = URL(string: "shareddocuments://\(encoded)"),
               UIApplication.shared.canOpenURL(filesURL) {
                UIApplication.shared.open(filesURL, options: [:], completionHandler: nil)
                return
            }
            showToast("请打开系统「文件」App →「我的 iPhone」→「WorksDownloader」查看。")
            return
        }
        let sheet = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        if let pop = sheet.popoverPresentationController {
            pop.sourceView = view
            pop.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY, width: 1, height: 1)
        }
        present(sheet, animated: true)
    }

    func handleExitRequest() {
        // iOS apps should not hard-exit; guide user cleanly and stop local idle tasks if needed.
        showToast("上滑返回主屏幕即可关闭应用。")
    }

    func showToast(_ message: String) {
        let label = UILabel()
        label.text = message
        label.textColor = .white
        label.backgroundColor = UIColor.black.withAlphaComponent(0.78)
        label.font = .systemFont(ofSize: 14, weight: .medium)
        label.textAlignment = .center
        label.numberOfLines = 0
        label.layer.cornerRadius = 10
        label.clipsToBounds = true
        label.translatesAutoresizingMaskIntoConstraints = false

        let container = UIView()
        container.backgroundColor = UIColor.black.withAlphaComponent(0.82)
        container.layer.cornerRadius = 12
        container.translatesAutoresizingMaskIntoConstraints = false
        container.alpha = 0

        label.backgroundColor = .clear
        container.addSubview(label)
        view.addSubview(container)

        NSLayoutConstraint.activate([
            label.topAnchor.constraint(equalTo: container.topAnchor, constant: 10),
            label.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -10),
            label.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: 14),
            label.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -14),
            container.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            container.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -28),
            container.leadingAnchor.constraint(greaterThanOrEqualTo: view.leadingAnchor, constant: 24),
            container.trailingAnchor.constraint(lessThanOrEqualTo: view.trailingAnchor, constant: -24),
        ])

        UIView.animate(withDuration: 0.2, animations: { container.alpha = 1 }) { _ in
            UIView.animate(withDuration: 0.25, delay: 2.6, options: [], animations: { container.alpha = 0 }) { _ in
                container.removeFromSuperview()
            }
        }
    }

    // MARK: - WKNavigationDelegate

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let target = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }
        if let origin = localOrigin,
           target.scheme == origin.scheme,
           target.host == origin.host,
           target.port == origin.port {
            decisionHandler(.allow)
            return
        }
        if navigationAction.targetFrame?.isMainFrame != false,
           target.scheme?.lowercased() == "https" {
            UIApplication.shared.open(target, options: [:], completionHandler: nil)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        isLoaded = true
        webViewTerminated = false
        refreshFrontend()
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        // Recover automatically when iOS reclaims WebKit WebContent memory in background.
        webViewTerminated = true
        isLoaded = false
        if UIApplication.shared.applicationState == .active {
            handleReturnToForeground()
        }
    }

    // MARK: - WKUIDelegate (Native alert / confirm / prompt support for index.html)

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "确定", style: .default) { _ in completionHandler() })
        present(alert, animated: true)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(false) })
        alert.addAction(UIAlertAction(title: "确定", style: .default) { _ in completionHandler(true) })
        present(alert, animated: true)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptTextInputPanelWithPrompt prompt: String,
        defaultText: String?,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (String?) -> Void
    ) {
        let alert = UIAlertController(title: nil, message: prompt, preferredStyle: .alert)
        alert.addTextField { field in
            field.text = defaultText
        }
        alert.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(nil) })
        alert.addAction(UIAlertAction(title: "确定", style: .default) { _ in
            completionHandler(alert.textFields?.first?.text)
        })
        present(alert, animated: true)
    }
}
