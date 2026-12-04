import UIKit
import WebKit

/// Full-screen desktop-mode login WebView matching Android's ``LoginActivity``
/// and ``LoginCookies``, using ``WKHTTPCookieStore.getAllCookies`` for clean
/// HttpOnly cookie capture across all 5 supported platforms (+ RedNote).
final class LoginViewController: UIViewController, WKNavigationDelegate {
    private static let rednoteRedirectMessage =
        "RedNote 将当前页面转到了小红书国内站。同步国内账号时，请返回并选择「小红书（国内）」。"

    private static let desktopUA =
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"

    private static let platformHosts: [String: [String]] = [
        "douyin": ["www.douyin.com", "douyin.com", "sso.douyin.com"],
        "xiaohongshu": ["www.xiaohongshu.com", "xiaohongshu.com", "edith.xiaohongshu.com"],
        "rednote": ["www.rednote.com", "rednote.com", "api.rednote.com", "webapi.rednote.com"],
        "weibo": [
            "weibo.com", "www.weibo.com", "passport.weibo.com",
            "m.weibo.cn", "weibo.cn", "passport.weibo.cn", "login.sina.com.cn",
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

    private var webView: WKWebView!
    private let toolsButton = UIButton(type: .system)
    private var douyinLoginOpened = false
    private var warnedMainlandRedirect = false
    private var pendingLandingCheck: (() -> Void)?
    private var pendingLandingHost: String?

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

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground

        guard let hosts = Self.platformHosts[platform],
              let startURL = URL(string: startURLString),
              isPlatformPage(startURL, hosts: hosts) else {
            dismiss(animated: true, completion: onDismiss)
            return
        }

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.defaultWebpagePreferences.preferredContentMode = .desktop
        let viewportScript = WKUserScript(source: Self.desktopViewportJS, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        config.userContentController.addUserScript(viewportScript)

        webView = WKWebView(frame: .zero, configuration: config)
        webView.translatesAutoresizingMaskIntoConstraints = false
        webView.customUserAgent = Self.desktopUA
        webView.navigationDelegate = self
        view.addSubview(webView)

        var btnConfig = UIButton.Configuration.filled()
        btnConfig.title = "登录工具"
        btnConfig.baseBackgroundColor = UIColor.systemBlue.withAlphaComponent(0.92)
        btnConfig.baseForegroundColor = .white
        btnConfig.cornerStyle = .capsule
        btnConfig.contentInsets = NSDirectionalEdgeInsets(top: 8, leading: 14, bottom: 8, trailing: 14)
        btnConfig.titleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { incoming in
            var out = incoming
            out.font = .systemFont(ofSize: 13, weight: .semibold)
            return out
        }
        toolsButton.configuration = btnConfig
        toolsButton.translatesAutoresizingMaskIntoConstraints = false
        toolsButton.addTarget(self, action: #selector(showLoginTools), for: .touchUpInside)
        view.addSubview(toolsButton)

        NSLayoutConstraint.activate([
            webView.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            webView.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            webView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            toolsButton.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 8),
            toolsButton.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor, constant: 10),
        ])

        webView.load(URLRequest(url: startURL))
    }

    @objc private func showLoginTools() {
        let sheet = UIAlertController(title: pageTitle.isEmpty ? "电脑版登录" : pageTitle, message: nil, preferredStyle: .actionSheet)
        sheet.addAction(UIAlertAction(title: "同步登录", style: .default) { [weak self] _ in
            self?.synchronizeLogin()
        })
        sheet.addAction(UIAlertAction(title: "刷新网页", style: .default) { [weak self] _ in
            self?.douyinLoginOpened = false
            self?.webView.reload()
        })
        sheet.addAction(UIAlertAction(title: "返回应用", style: .destructive) { [weak self] _ in
            self?.closeSelf()
        })
        sheet.addAction(UIAlertAction(title: "取消", style: .cancel))
        if let pop = sheet.popoverPresentationController {
            pop.sourceView = toolsButton
            pop.sourceRect = toolsButton.bounds
        }
        present(sheet, animated: true)
    }

    private func closeSelf() {
        pendingLandingCheck = nil
        dismiss(animated: true, completion: onDismiss)
    }

    // MARK: - Cookie Synchronization

    private func synchronizeLogin() {
        toolsButton.isEnabled = false
        saveSession(visitedLanding: false, retries: 0)
    }

    private func saveSession(visitedLanding: Bool, retries: Int) {
        guard let hosts = Self.platformHosts[platform] else {
            finishWithNotice("不支持的平台。")
            return
        }
        let currentURLString = webView.url?.absoluteString
        webView.configuration.websiteDataStore.httpCookieStore.getAllCookies { [weak self] allCookies in
            guard let self = self else { return }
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
                self.finishWithNotice("登录后再点击「同步登录」")
                return
            }

            guard let jsonData = try? JSONSerialization.data(withJSONObject: captured, options: []),
                  let jsonStr = String(data: jsonData, encoding: .utf8) else {
                self.finishWithNotice("无法编码登录会话。")
                return
            }

            DispatchQueue.global(qos: .userInitiated).async {
                let result = PythonRunner.shared().saveLogin(forPlatform: self.platform, cookiesJSON: jsonStr)
                DispatchQueue.main.async {
                    if (result["ok"] as? Bool) == true {
                        self.showBanner("登录信息已同步，正在返回…")
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) {
                            self.closeSelf()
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
                            self.showBanner("正在从平台主站补齐登录信息…")
                            self.webView.load(URLRequest(url: url))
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
        guard let check = pendingLandingCheck else { return }
        pendingLandingCheck = nil
        pendingLandingHost = nil
        check()
    }

    private func serializeCookies(_ cookies: [HTTPCookie], allowedHosts: [String]) -> [[String: Any]] {
        let iso = ISO8601DateFormatter()
        var dedup: [String: [String: Any]] = [:]
        var order: [String] = []
        for cookie in cookies {
            let rawDomain = cookie.domain.lowercased()
            let cleanDomain = rawDomain.hasPrefix(".") ? String(rawDomain.dropFirst()) : rawDomain
            guard Self.allowed(host: cleanDomain, hosts: allowedHosts) else { continue }
            let hostOnly = !rawDomain.hasPrefix(".")
            let path = cookie.path.isEmpty ? "/" : cookie.path
            let expires = cookie.expiresDate.map { iso.string(from: $0) } ?? ""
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
        toolsButton.isEnabled = true
        showBanner(message)
    }

    private func showBanner(_ message: String) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "确定", style: .default))
        if presentedViewController == nil {
            present(alert, animated: true)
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
            guard let self = self, !self.douyinLoginOpened, self.isDouyinHome(self.webView.url) else { return }
            self.webView.evaluateJavaScript(Self.openDouyinLoginJS) { result, _ in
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
        if navigationAction.targetFrame?.isMainFrame == false {
            decisionHandler(.allow)
            return
        }
        if isPlatformPage(target, hosts: hosts) {
            decisionHandler(.allow)
            return
        }
        if target.scheme?.lowercased() == "http",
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
            showBanner(Self.rednoteRedirectMessage)
        }
        if platform == "douyin", isDouyinHome(currentURL) {
            openDouyinLogin(remaining: 8)
        }
    }
}
