import UIKit
import WebKit

/// Full-screen desktop-mode login WebView with a dedicated native top toolbar,
/// strict anti-app-jump / Universal Link isolation, non-modal toast notifications,
/// and ``WKHTTPCookieStore.getAllCookies`` HttpOnly cookie capture.
final class LoginViewController: UIViewController, WKNavigationDelegate, WKUIDelegate {
    private static let rednoteRedirectMessage =
        "RedNote 将当前页面转到了小红书国内站。同步国内账号时，请返回并选择「小红书（国内）」。"

    private static let desktopUA =
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"

    private static let allowedSchemes: Set<String> = ["http", "https", "about", "blob", "data"]

    private static let platformHosts: [String: [String]] = [
        "douyin": ["www.douyin.com", "douyin.com", "sso.douyin.com", "iesdouyin.com"],
        "xiaohongshu": ["www.xiaohongshu.com", "xiaohongshu.com", "edith.xiaohongshu.com", "passport.xiaohongshu.com"],
        "rednote": ["www.rednote.com", "rednote.com", "api.rednote.com", "webapi.rednote.com"],
        "weibo": [
            "weibo.com", "www.weibo.com", "passport.weibo.com",
            "m.weibo.cn", "weibo.cn", "passport.weibo.cn",
            "login.sina.com.cn", "sina.com.cn", "passport.sina.cn", "sina.cn",
        ],
        "x": ["x.com", "www.x.com", "twitter.com", "api.x.com"],
        "bilibili": ["www.bilibili.com", "bilibili.com", "passport.bilibili.com", "api.bilibili.com"],
    ]

    private static let desktopViewportJS = """
        (() => {
            if (window.top !== window) return;
            const content = 'width=1100, minimum-scale=0.2, maximum-scale=5, user-scalable=yes';
            function fixViewport() {
                let tags = document.head.querySelectorAll('meta[name="viewport" i]');
                if (!tags.length) {
                    const tag = document.createElement('meta');
                    tag.name = 'viewport';
                    document.head.appendChild(tag);
                    tags = [tag];
                }
                for (const tag of tags) if (tag.content !== content) tag.content = content;
            }
            function watchHead() {
                fixViewport();
                new MutationObserver(fixViewport).observe(document.head, {
                    childList: true, subtree: true, attributes: true, attributeFilter: ['name', 'content']
                });
            }
            if (document.head) watchHead();
            else {
                const wait = new MutationObserver(() => {
                    if (!document.head) return;
                    wait.disconnect();
                    watchHead();
                });
                wait.observe(document, { childList: true, subtree: true });
            }
        })();
        """

    private static let antiAppJumpJS = """
        (() => {
            try {
                Object.defineProperty(navigator, 'platform', { get: () => 'MacIntel', configurable: true });
            } catch {}
            try {
                const isCustomScheme = (u) => {
                    if (typeof u !== 'string') return false;
                    const trimmed = u.trim();
                    const m = /^([a-zA-Z][a-zA-Z0-9+.-]*):/.exec(trimmed);
                    if (!m) return false;
                    const s = m[1].toLowerCase();
                    return s !== 'http' && s !== 'https' && s !== 'about' && s !== 'blob' && s !== 'data' && s !== 'javascript';
                };
                const origOpen = window.open;
                window.open = function(url) {
                    if (isCustomScheme(url)) return null;
                    if (typeof url === 'string' && /^https?:\\/\\//i.test(url.trim())) {
                        window.location.href = url.trim();
                        return window;
                    }
                    return origOpen ? origOpen.apply(this, arguments) : null;
                };
            } catch {}
        })();
        """

    private static let openDouyinLoginJS = """
        (() => {
            const visible = node => node && node.getClientRects().length > 0 &&
                getComputedStyle(node).visibility !== 'hidden';
            if ([...document.querySelectorAll('input[type="tel"], input[type="password"], input[placeholder*="手机号"], [role="dialog"]')]
                .some(visible)) return true;
            const labels = new Set(['登录', '立即登录', '登录/注册', '登录 / 注册', '登录或注册', 'log in', 'sign in']);
            const matches = node => visible(node) && labels.has((node.getAttribute('aria-label') || node.textContent || '').trim().toLowerCase())
                && (!node.href || new URL(node.href, location.href).hostname === location.hostname);
            const entry = [...document.querySelectorAll('button, a, [role="button"], [data-e2e*="login"]')].find(matches)
                || [...document.querySelectorAll('span, div')]
                    .find(node => node.childElementCount === 0 && matches(node) && getComputedStyle(node).cursor === 'pointer');
            if (!entry) return false;
            entry.click();
            return true;
        })();
        """

    private let platform: String
    private let pageTitle: String
    private let startURLString: String
    private let onDismiss: () -> Void

    private var webView: WKWebView?
    private let topBar = UIView()
    private let backButton = UIButton(type: .system)
    private let titleLabel = UILabel()
    private let reloadButton = UIButton(type: .system)
    private let syncButton = UIButton(type: .system)
    private weak var activeToastView: UIView?

    private var douyinLoginOpened = false
    private var warnedMainlandRedirect = false
    private var pendingLandingCheck: (() -> Void)?
    private var pendingLandingHost: String?
    private var isSyncing = false
    private var isClosing = false

    init(platform: String, pageTitle: String, startURLString: String, onDismiss: @escaping () -> Void) {
        self.platform = platform
        self.pageTitle = pageTitle
        self.startURLString = startURLString
        self.onDismiss = onDismiss
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    deinit {
        teardownWebView()
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground

        guard let hosts = Self.platformHosts[platform],
              let startURL = URL(string: startURLString),
              isPlatformPage(startURL, hosts: hosts) else {
            closeSelf()
            return
        }

        setupTopBar()
        setupWebView()
        webView?.load(URLRequest(url: startURL))
    }

    private func setupTopBar() {
        topBar.backgroundColor = .secondarySystemBackground
        topBar.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(topBar)

        let divider = UIView()
        divider.backgroundColor = .separator
        divider.translatesAutoresizingMaskIntoConstraints = false
        topBar.addSubview(divider)

        var backCfg = UIButton.Configuration.plain()
        backCfg.title = "‹ 返回"
        backCfg.baseForegroundColor = .label
        backCfg.contentInsets = NSDirectionalEdgeInsets(top: 6, leading: 6, bottom: 6, trailing: 6)
        backCfg.titleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { incoming in
            var out = incoming
            out.font = .systemFont(ofSize: 15, weight: .semibold)
            return out
        }
        backButton.configuration = backCfg
        backButton.translatesAutoresizingMaskIntoConstraints = false
        backButton.setContentCompressionResistancePriority(.required, for: .horizontal)
        backButton.addTarget(self, action: #selector(onBackTapped), for: .touchUpInside)

        titleLabel.text = pageTitle.isEmpty ? "电脑版登录" : pageTitle
        titleLabel.font = .systemFont(ofSize: 14, weight: .medium)
        titleLabel.textColor = .secondaryLabel
        titleLabel.textAlignment = .center
        titleLabel.lineBreakMode = .byTruncatingTail
        titleLabel.translatesAutoresizingMaskIntoConstraints = false
        titleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        var reloadCfg = UIButton.Configuration.plain()
        reloadCfg.title = "刷新"
        reloadCfg.baseForegroundColor = .secondaryLabel
        reloadCfg.contentInsets = NSDirectionalEdgeInsets(top: 6, leading: 6, bottom: 6, trailing: 6)
        reloadCfg.titleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { incoming in
            var out = incoming
            out.font = .systemFont(ofSize: 14, weight: .medium)
            return out
        }
        reloadButton.configuration = reloadCfg
        reloadButton.translatesAutoresizingMaskIntoConstraints = false
        reloadButton.setContentCompressionResistancePriority(.required, for: .horizontal)
        reloadButton.addTarget(self, action: #selector(onReloadTapped), for: .touchUpInside)

        updateSyncButtonAppearance(syncing: false)
        syncButton.translatesAutoresizingMaskIntoConstraints = false
        syncButton.setContentCompressionResistancePriority(.required, for: .horizontal)
        syncButton.addTarget(self, action: #selector(onSyncTapped), for: .touchUpInside)

        topBar.addSubview(backButton)
        topBar.addSubview(titleLabel)
        topBar.addSubview(reloadButton)
        topBar.addSubview(syncButton)

        NSLayoutConstraint.activate([
            topBar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            topBar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            topBar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            topBar.heightAnchor.constraint(equalToConstant: 46),

            divider.leadingAnchor.constraint(equalTo: topBar.leadingAnchor),
            divider.trailingAnchor.constraint(equalTo: topBar.trailingAnchor),
            divider.bottomAnchor.constraint(equalTo: topBar.bottomAnchor),
            divider.heightAnchor.constraint(equalToConstant: 1.0 / UIScreen.main.scale),

            backButton.leadingAnchor.constraint(equalTo: topBar.leadingAnchor, constant: 6),
            backButton.centerYAnchor.constraint(equalTo: topBar.centerYAnchor),

            syncButton.trailingAnchor.constraint(equalTo: topBar.trailingAnchor, constant: -10),
            syncButton.centerYAnchor.constraint(equalTo: topBar.centerYAnchor),

            reloadButton.trailingAnchor.constraint(equalTo: syncButton.leadingAnchor, constant: -4),
            reloadButton.centerYAnchor.constraint(equalTo: topBar.centerYAnchor),

            titleLabel.leadingAnchor.constraint(equalTo: backButton.trailingAnchor, constant: 6),
            titleLabel.trailingAnchor.constraint(lessThanOrEqualTo: reloadButton.leadingAnchor, constant: -6),
            titleLabel.centerYAnchor.constraint(equalTo: topBar.centerYAnchor),
        ])
    }

    private func setupWebView() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.defaultWebpagePreferences.preferredContentMode = .desktop
        config.allowsInlineMediaPlayback = true

        let viewportScript = WKUserScript(
            source: Self.desktopViewportJS,
            injectionTime: .atDocumentStart,
            forMainFrameOnly: true
        )
        let antiJumpScript = WKUserScript(
            source: Self.antiAppJumpJS,
            injectionTime: .atDocumentStart,
            forMainFrameOnly: false
        )
        config.userContentController.addUserScript(viewportScript)
        config.userContentController.addUserScript(antiJumpScript)

        let wv = WKWebView(frame: .zero, configuration: config)
        wv.translatesAutoresizingMaskIntoConstraints = false
        wv.customUserAgent = Self.desktopUA
        wv.navigationDelegate = self
        wv.uiDelegate = self
        view.addSubview(wv)

        NSLayoutConstraint.activate([
            wv.topAnchor.constraint(equalTo: topBar.bottomAnchor),
            wv.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            wv.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            wv.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        webView = wv
    }

    private func teardownWebView() {
        pendingLandingCheck = nil
        pendingLandingHost = nil
        guard let wv = webView else { return }
        wv.stopLoading()
        wv.navigationDelegate = nil
        wv.uiDelegate = nil
        wv.configuration.userContentController.removeAllUserScripts()
        wv.removeFromSuperview()
        webView = nil
    }

    private func updateSyncButtonAppearance(syncing: Bool) {
        var cfg = UIButton.Configuration.filled()
        cfg.title = syncing ? "同步中…" : "同步登录"
        cfg.baseBackgroundColor = syncing ? .systemGray : .systemBlue
        cfg.baseForegroundColor = .white
        cfg.cornerStyle = .capsule
        cfg.contentInsets = NSDirectionalEdgeInsets(top: 6, leading: 12, bottom: 6, trailing: 12)
        cfg.titleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { incoming in
            var out = incoming
            out.font = .systemFont(ofSize: 13, weight: .semibold)
            return out
        }
        syncButton.configuration = cfg
        syncButton.isEnabled = !syncing
        // Back button MUST always remain enabled so the user is never trapped.
        backButton.isEnabled = true
    }

    @objc private func onBackTapped() {
        closeSelf()
    }

    @objc private func onReloadTapped() {
        guard !isClosing else { return }
        douyinLoginOpened = false
        webView?.reload()
    }

    @objc private func onSyncTapped() {
        guard !isSyncing, !isClosing else { return }
        synchronizeLogin()
    }

    private func closeSelf() {
        guard !isClosing else { return }
        isClosing = true
        isSyncing = false
        teardownWebView()
        let callback = onDismiss
        if let presenter = presentingViewController {
            presenter.dismiss(animated: true, completion: callback)
        } else {
            dismiss(animated: true, completion: callback)
        }
    }

    // MARK: - Cookie Synchronization

    private func synchronizeLogin() {
        isSyncing = true
        updateSyncButtonAppearance(syncing: true)
        saveSession(visitedLanding: false, retries: 0)
    }

    private func saveSession(visitedLanding: Bool, retries: Int) {
        guard !isClosing, let wv = webView else { return }
        guard let hosts = Self.platformHosts[platform] else {
            finishWithNotice("不支持的平台。")
            return
        }
        let currentURLString = wv.url?.absoluteString
        wv.configuration.websiteDataStore.httpCookieStore.getAllCookies { [weak self] allCookies in
            guard let self = self, !self.isClosing else { return }
            let captured = self.serializeCookies(allCookies, allowedHosts: hosts)
            if self.platform == "rednote",
               self.isMainlandPage(currentURLString),
               !self.containsCookie(captured, name: "web_session") {
                self.finishWithNotice("当前网页转到了小红书国内站。请在 RedNote 网页登录后同步该站。")
                return
            }

            let landingURL: String?
            switch self.platform {
            case "douyin": landingURL = "https://www.douyin.com/user/self"
            case "weibo": landingURL = "https://weibo.com/"
            default: landingURL = nil
            }

            if captured.isEmpty && landingURL == nil {
                self.finishWithNotice("请先在网页完成登录，再点右上角「同步登录」。")
                return
            }

            guard let jsonData = try? JSONSerialization.data(withJSONObject: captured, options: []),
                  let jsonStr = String(data: jsonData, encoding: .utf8) else {
                self.finishWithNotice("无法编码登录会话。")
                return
            }

            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                guard let self = self else { return }
                let result = PythonRunner.shared().saveLogin(forPlatform: self.platform, cookiesJSON: jsonStr)
                DispatchQueue.main.async {
                    guard !self.isClosing else { return }
                    if (result["ok"] as? Bool) == true {
                        self.showToast("登录信息已同步，正在返回…", duration: 1.0)
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.45) { [weak self] in
                            self?.closeSelf()
                        }
                        return
                    }
                    let code = (result["code"] as? String) ?? ""
                    if code == "mobile_login_context_missing", let landing = landingURL, let url = URL(string: landing) {
                        if !visitedLanding {
                            self.pendingLandingHost = url.host?.lowercased()
                            let check: () -> Void = { [weak self] in
                                self?.saveSession(visitedLanding: true, retries: 2)
                            }
                            self.pendingLandingCheck = check
                            self.showToast("正在从平台主站补齐登录信息…", duration: 3.0)
                            self.webView?.load(URLRequest(url: url))
                            DispatchQueue.main.asyncAfter(deadline: .now() + 11.0) { [weak self] in
                                self?.triggerLandingIfPending()
                            }
                            return
                        }
                        if retries > 0 {
                            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
                                self?.saveSession(visitedLanding: true, retries: retries - 1)
                            }
                            return
                        }
                    }
                    let errMsg = (result["error"] as? String) ?? "同步失败，请确认网页已完成登录。"
                    self.finishWithNotice(errMsg)
                }
            }
        }
    }

    private func triggerLandingIfPending() {
        guard !isClosing, let check = pendingLandingCheck else { return }
        pendingLandingCheck = nil
        pendingLandingHost = nil
        check()
    }

    private func serializeCookies(_ cookies: [HTTPCookie], allowedHosts: [String]) -> [[String: Any]] {
        var dedup: [String: [String: Any]] = [:]
        var order: [String] = []
        for cookie in cookies {
            let rawDomain = cookie.domain.lowercased()
            let cleanDomain = rawDomain.hasPrefix(".") ? String(rawDomain.dropFirst()) : rawDomain
            guard Self.allowed(host: cleanDomain, hosts: allowedHosts) else { continue }
            let hostOnly = !rawDomain.hasPrefix(".")
            let path = cookie.path.isEmpty ? "/" : cookie.path
            let expires: Any = cookie.expiresDate.map { Int($0.timeIntervalSince1970) } ?? ""
            let key = "\(rawDomain)|\(path)|\(cookie.name)"
            if dedup[key] == nil {
                order.append(key)
            }
            dedup[key] = [
                "name": cookie.name,
                "value": cookie.value,
                "domain": rawDomain,
                "host_only": hostOnly,
                "path": path,
                "secure": cookie.isSecure,
                "httponly": cookie.isHTTPOnly,
                "expires": expires,
            ]
        }
        return order.compactMap { dedup[$0] }
    }

    private func containsCookie(_ entries: [[String: Any]], name: String) -> Bool {
        entries.contains { ($0["name"] as? String) == name && !(($0["value"] as? String) ?? "").isEmpty }
    }

    private func finishWithNotice(_ message: String) {
        isSyncing = false
        updateSyncButtonAppearance(syncing: false)
        showToast(message, duration: 3.2)
    }

    /// Non-modal floating toast so it NEVER blocks ``closeSelf()`` or UIKit dismissal.
    private func showToast(_ message: String, duration: TimeInterval = 2.6) {
        activeToastView?.removeFromSuperview()

        let container = UIView()
        container.backgroundColor = UIColor.black.withAlphaComponent(0.84)
        container.layer.cornerRadius = 12
        container.translatesAutoresizingMaskIntoConstraints = false
        container.alpha = 0
        container.isUserInteractionEnabled = false

        let label = UILabel()
        label.text = message
        label.textColor = .white
        label.font = .systemFont(ofSize: 14, weight: .medium)
        label.textAlignment = .center
        label.numberOfLines = 0
        label.translatesAutoresizingMaskIntoConstraints = false

        container.addSubview(label)
        view.addSubview(container)
        activeToastView = container

        NSLayoutConstraint.activate([
            label.topAnchor.constraint(equalTo: container.topAnchor, constant: 10),
            label.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -10),
            label.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: 14),
            label.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -14),
            container.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            container.topAnchor.constraint(equalTo: topBar.bottomAnchor, constant: 12),
            container.leadingAnchor.constraint(greaterThanOrEqualTo: view.leadingAnchor, constant: 20),
            container.trailingAnchor.constraint(lessThanOrEqualTo: view.trailingAnchor, constant: -20),
        ])

        UIView.animate(withDuration: 0.18, animations: { container.alpha = 1 }) { _ in
            UIView.animate(withDuration: 0.25, delay: duration, options: [], animations: { container.alpha = 0 }) { _ in
                container.removeFromSuperview()
            }
        }
    }

    // MARK: - Host Validation & Douyin Helper

    private func isPlatformPage(_ url: URL, hosts: [String]) -> Bool {
        guard url.scheme?.lowercased() == "https",
              url.user == nil,
              url.password == nil,
              (url.port == nil || url.port == 443) else {
            return false
        }
        if Self.allowed(host: url.host, hosts: hosts) {
            return true
        }
        if platform == "rednote", let xhsHosts = Self.platformHosts["xiaohongshu"] {
            return Self.allowed(host: url.host, hosts: xhsHosts)
        }
        return false
    }

    private func isMainlandPage(_ urlString: String?) -> Bool {
        guard let str = urlString, let url = URL(string: str),
              let xhsHosts = Self.platformHosts["xiaohongshu"] else {
            return false
        }
        return Self.allowed(host: url.host, hosts: xhsHosts)
    }

    private static func allowed(host: String?, hosts: [String]) -> Bool {
        guard let host = host?.lowercased(), !host.isEmpty else { return false }
        return hosts.contains { allowed in
            host == allowed || host.hasSuffix("." + allowed)
        }
    }

    private func isDouyinHome(_ url: URL?) -> Bool {
        guard let url = url else { return false }
        return url.host?.lowercased() == "www.douyin.com" && (url.path == "/" || url.path == "/jingxuan" || url.path.isEmpty)
    }

    private func openDouyinLogin(remaining: Int) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
            guard let self = self, !self.isClosing, let wv = self.webView,
                  !self.douyinLoginOpened, self.isDouyinHome(wv.url) else { return }
            wv.evaluateJavaScript(Self.openDouyinLoginJS) { result, _ in
                if (result as? Bool) == true {
                    self.douyinLoginOpened = true
                } else if remaining > 1 {
                    self.openDouyinLogin(remaining: remaining - 1)
                }
            }
        }
    }

    // MARK: - WKNavigationDelegate

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let target = navigationAction.request.url,
              let hosts = Self.platformHosts[platform] else {
            decisionHandler(.cancel)
            return
        }
        let scheme = target.scheme?.lowercased() ?? ""
        // Block custom app schemes (sinaweibo://, snssdk1128://, xhsdiscover://, etc.)
        // across ALL frames (both main frame and iframes) so sites can never jump to native apps.
        guard Self.allowedSchemes.contains(scheme) else {
            decisionHandler(.cancel)
            return
        }
        if navigationAction.targetFrame?.isMainFrame == false {
            decisionHandler(.allow)
            return
        }
        if scheme == "about" || scheme == "blob" || scheme == "data" {
            decisionHandler(.allow)
            return
        }
        if isPlatformPage(target, hosts: hosts) {
            // Keep target="_blank" popups and user link taps inside this WKWebView via
            // programmatic load(), which prevents iOS Universal Links from opening native apps.
            let isGet = (navigationAction.request.httpMethod ?? "GET").uppercased() == "GET"
            if navigationAction.targetFrame == nil || (navigationAction.navigationType == .linkActivated && isGet) {
                webView.load(navigationAction.request)
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
            return
        }
        if scheme == "http",
           var comps = URLComponents(url: target, resolvingAgainstBaseURL: false) {
            comps.scheme = "https"
            if let httpsURL = comps.url, isPlatformPage(httpsURL, hosts: hosts) {
                webView.load(URLRequest(url: httpsURL))
            }
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        if let targetHost = pendingLandingHost,
           let currentHost = webView.url?.host?.lowercased(),
           (currentHost == targetHost || currentHost == "www." + targetHost) {
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.8) { [weak self] in
                self?.triggerLandingIfPending()
            }
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        let currentURL = webView.url
        if platform == "rednote", !warnedMainlandRedirect, isMainlandPage(currentURL?.absoluteString) {
            warnedMainlandRedirect = true
            showToast(Self.rednoteRedirectMessage, duration: 4.0)
        }
        if platform == "douyin", isDouyinHome(currentURL) {
            openDouyinLogin(remaining: 8)
        }
    }

    // MARK: - WKUIDelegate

    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let target = navigationAction.request.url,
           let hosts = Self.platformHosts[platform],
           isPlatformPage(target, hosts: hosts) {
            webView.load(navigationAction.request)
        }
        return nil
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        guard !isClosing else {
            completionHandler()
            return
        }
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
        guard !isClosing else {
            completionHandler(false)
            return
        }
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(false) })
        alert.addAction(UIAlertAction(title: "确定", style: .default) { _ in completionHandler(true) })
        present(alert, animated: true)
    }
}
