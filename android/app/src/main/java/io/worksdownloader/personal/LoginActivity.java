package io.worksdownloader.personal;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.Toast;

import androidx.webkit.UserAgentMetadata;
import androidx.webkit.WebSettingsCompat;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class LoginActivity extends Activity {
    private static final String REDNOTE_REDIRECT = "RedNote 将当前页面转到了小红书国内站。同步国内账号时，请返回并选择「小红书（国内）」。";
    private static final int DESKTOP_WIDTH = 1100;
    private static final Map<String, String[]> SITES = new HashMap<>();
    static {
        SITES.put("douyin", new String[]{"www.douyin.com", "douyin.com", "sso.douyin.com"});
        SITES.put("xiaohongshu", new String[]{"www.xiaohongshu.com", "xiaohongshu.com", "edith.xiaohongshu.com"});
        SITES.put("rednote", new String[]{"www.rednote.com", "rednote.com", "api.rednote.com"});
        SITES.put("weibo", new String[]{"weibo.com", "www.weibo.com", "passport.weibo.com", "m.weibo.cn",
                "weibo.cn", "passport.weibo.cn", "login.sina.com.cn"});
        SITES.put("x", new String[]{"x.com", "www.x.com", "twitter.com", "api.x.com"});
        SITES.put("bilibili", new String[]{"www.bilibili.com", "bilibili.com", "passport.bilibili.com", "api.bilibili.com"});
    }
    private static final Pattern CHROME = Pattern.compile("Chrome/(\\d+(?:\\.\\d+){0,3})");
    private static final String DESKTOP_VIEWPORT = """
            (() => {
                if (window.top !== window) return;
                const content = 'width=%s, minimum-scale=0.2, maximum-scale=5, user-scalable=yes';
                function fixViewport() {
                    let tags = document.head.querySelectorAll('meta[name="viewport" i]');
                    if (!tags.length) {
                        const tag = document.createElement('meta');
                        tag.name = 'viewport';
                        document.head.append(tag);
                        tags = [tag];
                    }
                    for (const tag of tags) if (tag.content !== content) tag.content = content;
                }
                function watchHead() {
                    fixViewport();
                    new MutationObserver(fixViewport).observe(document.head,
                        {childList:true, subtree:true, attributes:true, attributeFilter:['name','content']});
                }
                if (document.head) watchHead();
                else {
                    const wait = new MutationObserver(() => {
                        if (!document.head) return;
                        wait.disconnect();
                        watchHead();
                    });
                    wait.observe(document, {childList:true, subtree:true});
                }
            })()
            """.replace("%s", Integer.toString(DESKTOP_WIDTH));
    private static final String OPEN_DOUYIN_LOGIN = """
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
            })()
            """;
    private WebView login;
    private boolean douyinLoginOpened;
    private boolean warnedMainlandRedirect;
    private Runnable syncAfterLanding;
    private String syncLandingHost;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        String platform = getIntent().getStringExtra("platform");
        String title = getIntent().getStringExtra("title");
        String address = getIntent().getStringExtra("url");
        String[] hosts = SITES.get(platform);
        if (hosts == null || address == null || !isPlatformPage(Uri.parse(address), platform, hosts)) {
            finish();
            return;
        }

        FrameLayout root = new FrameLayout(this);
        login = new WebView(this);
        Views.webSettings(login);
        useDesktopPage(login.getSettings());
        CookieManager.getInstance().setAcceptThirdPartyCookies(login, true);
        boolean viewportAtStart = WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT);
        if (viewportAtStart) {
            Set<String> origins = new HashSet<>();
            for (String host : hosts) {
                origins.add("https://" + host);
                origins.add("https://*." + host);
            }
            WebViewCompat.addDocumentStartJavaScript(login, DESKTOP_VIEWPORT, origins);
        }
        login.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                if (!request.isForMainFrame()) return "intent".equalsIgnoreCase(target.getScheme());
                if (isPlatformPage(target, platform, hosts)) return false;
                if ("http".equalsIgnoreCase(target.getScheme())) {
                    Uri https = target.buildUpon().scheme("https").build();
                    if (isPlatformPage(https, platform, hosts)) view.loadUrl(https.toString());
                }
                return true;
            }

            @Override public void onPageCommitVisible(WebView view, String url) {
                Runnable check = syncAfterLanding;
                String host = Uri.parse(url).getHost();
                if (check != null && (syncLandingHost.equals(host) || ("www." + syncLandingHost).equals(host))) {
                    view.postDelayed(() -> finishLanding(check), 1800);
                }
            }

            @Override public void onPageFinished(WebView view, String url) {
                if (!viewportAtStart && isPlatformPage(Uri.parse(url), platform, hosts)) {
                    view.evaluateJavascript(DESKTOP_VIEWPORT, null);
                }
                if ("rednote".equals(platform) && !warnedMainlandRedirect && isMainlandPage(url)) {
                    warnedMainlandRedirect = true;
                    Toast.makeText(LoginActivity.this, REDNOTE_REDIRECT, Toast.LENGTH_LONG).show();
                }
                if ("douyin".equals(platform) && isDouyinHome(url)) {
                    openDouyinLogin(view, 8);
                }
            }
        });
        root.addView(login, new FrameLayout.LayoutParams(-1, -1));
        Button tools = new Button(this);
        tools.setText("登录工具");
        tools.setTextSize(12);
        tools.setOnClickListener(view -> showLoginTools(platform, title, hosts, tools));
        FrameLayout.LayoutParams toolPosition = new FrameLayout.LayoutParams(-2, Views.dp(this, 42), Gravity.TOP | Gravity.START);
        toolPosition.topMargin = Views.dp(this, 5);
        toolPosition.leftMargin = Views.dp(this, 5);
        root.addView(tools, toolPosition);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets cutout = insets.getInsets(WindowInsets.Type.displayCutout());
                view.setPadding(cutout.left, cutout.top, cutout.right,
                        Math.max(cutout.bottom, insets.getInsets(WindowInsets.Type.ime()).bottom));
            }
            return insets;
        });
        setContentView(root);
        root.requestApplyInsets();
        fillScreen();
        login.loadUrl(address);
    }

    private void showLoginTools(String platform, String title, String[] hosts, Button trigger) {
        new AlertDialog.Builder(this).setTitle(title == null ? "电脑版登录" : title)
                .setItems(new String[]{"同步登录", "缩小网页", "放大网页", "刷新网页", "返回应用"}, (dialog, item) -> {
                    if (login == null) return;
                    switch (item) {
                        case 0 -> synchronize(platform, hosts, trigger);
                        case 1 -> login.zoomOut();
                        case 2 -> login.zoomIn();
                        case 3 -> {
                            douyinLoginOpened = false;
                            login.reload();
                        }
                        case 4 -> finish();
                    }
                }).show();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && login != null) fillScreen();
    }

    private void fillScreen() {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = getWindow().getInsetsController();
            if (controller != null) {
                controller.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                controller.hide(WindowInsets.Type.systemBars());
            }
        } else {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        }
    }

    private static void useDesktopPage(WebSettings settings) {
        Matcher chromium = CHROME.matcher(settings.getUserAgentString());
        String version = chromium.find() ? chromium.group(1) : "131.0.0.0";
        settings.setUserAgentString("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                + "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/" + version + " Safari/537.36");
        if (WebViewFeature.isFeatureSupported(WebViewFeature.USER_AGENT_METADATA)) {
            UserAgentMetadata metadata = new UserAgentMetadata.Builder(WebSettingsCompat.getUserAgentMetadata(settings))
                    .setPlatform("Windows").setPlatformVersion("10.0.0").setArchitecture("x86")
                    .setBitness(64).setMobile(false).setModel("").build();
            WebSettingsCompat.setUserAgentMetadata(settings, metadata);
        }
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setSupportZoom(true);
        settings.setBuiltInZoomControls(true);
        settings.setDisplayZoomControls(false);
    }

    private static boolean isDouyinHome(String url) {
        if (url == null) return false;
        Uri address = Uri.parse(url);
        String path = address.getPath();
        return "www.douyin.com".equals(address.getHost()) && ("/".equals(path) || "/jingxuan".equals(path));
    }

    private void openDouyinLogin(WebView view, int remaining) {
        view.postDelayed(() -> {
            if (login != view || douyinLoginOpened || !isDouyinHome(view.getUrl())) return;
            view.evaluateJavascript(OPEN_DOUYIN_LOGIN, result -> {
                douyinLoginOpened = "true".equals(result);
                if (!douyinLoginOpened && remaining > 1) openDouyinLogin(view, remaining - 1);
            });
        }, 600);
    }

    private static boolean isPlatformPage(Uri page, String platform, String[] hosts) {
        String host = page.getHost();
        if (!"https".equalsIgnoreCase(page.getScheme()) || page.getUserInfo() != null
                || (page.getPort() != -1 && page.getPort() != 443)) return false;
        return allowed(host, hosts)
                || ("rednote".equals(platform) && allowed(host, SITES.get("xiaohongshu")));
    }

    private static boolean isMainlandPage(String url) {
        return url != null && allowed(Uri.parse(url).getHost(), SITES.get("xiaohongshu"));
    }

    private static boolean allowed(String host, String[] hosts) {
        if (host == null) return false;
        String name = host.toLowerCase(Locale.ROOT);
        for (String allowed : hosts) {
            if (name.equals(allowed) || name.endsWith("." + allowed)) return true;
        }
        return false;
    }

    private void synchronize(String platform, String[] hosts, Button button) {
        button.setEnabled(false);
        CookieManager.getInstance().flush();
        saveSession(platform, hosts, button, false, 0);
    }

    private void saveSession(String platform, String[] hosts, Button button, boolean visitedLanding, int retries) {
        if (login == null || isFinishing() || isDestroyed()) return;
        String currentUrl = login.getUrl();
        Uri current = currentUrl == null ? null : Uri.parse(currentUrl);
        if (current != null && (!isPlatformPage(current, platform, hosts) || !allowed(current.getHost(), hosts))) current = null;
        JSONArray values = LoginCookies.capture(platform, hosts, current);
        if ("rednote".equals(platform) && isMainlandPage(currentUrl)
                && !containsCookie(values, "web_session")) {
            syncMessage(button, "当前网页转到了小红书国内站。请在 RedNote 网页登录后同步该站。");
            return;
        }
        String landing = switch (platform) {
            case "douyin" -> "https://www.douyin.com/user/self";
            case "weibo" -> "https://weibo.com/";
            default -> null;
        };
        if (values.length() == 0 && landing == null) {
            syncMessage(button, "登录后再点击「同步登录」");
            return;
        }
        WorksApp.get().saveLogin(platform, values.toString(), result -> {
            if (isFinishing() || isDestroyed()) return;
            if (result.optBoolean("ok")) {
                CookieManager.getInstance().flush();
                syncMessage(button, "登录信息已同步，可以返回盘点。");
                finish();
                return;
            }
            String code = result.optString("code");
            if ("mobile_login_context_missing".equals(code) && landing != null) {
                if (!visitedLanding) {
                    syncLandingHost = Uri.parse(landing).getHost();
                    Runnable check = () -> saveSession(platform, hosts, button, true, 2);
                    syncAfterLanding = check;
                    Toast.makeText(this, "正在从平台主站补齐登录信息…", Toast.LENGTH_SHORT).show();
                    login.loadUrl(landing);
                    login.postDelayed(() -> finishLanding(check), 11000);
                    return;
                }
                if (retries > 0) {
                    login.postDelayed(() -> saveSession(platform, hosts, button, true, retries - 1), 1500);
                    return;
                }
            }
            syncMessage(button, result.optString("error", "同步失败，请确认网页已完成登录。"));
        });
    }

    private void finishLanding(Runnable check) {
        if (syncAfterLanding != check) return;
        syncAfterLanding = null;
        check.run();
    }

    private void syncMessage(Button button, String message) {
        button.setEnabled(true);
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }

    private static boolean containsCookie(JSONArray entries, String name) {
        for (int index = 0; index < entries.length(); index++) {
            JSONObject entry = entries.optJSONObject(index);
            if (entry != null && name.equals(entry.optString("name")) && !entry.optString("value").isEmpty()) return true;
        }
        return false;
    }

    @Override protected void onDestroy() {
        syncAfterLanding = null;
        if (login != null) {
            login.destroy();
            login = null;
        }
        super.onDestroy();
    }
}
