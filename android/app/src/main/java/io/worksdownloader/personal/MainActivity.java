package io.worksdownloader.personal;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.util.Arrays;
import java.util.List;
import java.util.stream.Collectors;

public final class MainActivity extends Activity {
    private static final int ARCHIVE_DIRECTORY = 101;
    private static final int WEB_FILE = 102;
    private FrameLayout root;
    private LinearLayout boot;
    private TextView status;
    private Button retry;
    private WebView web;
    private Uri origin;
    private ValueCallback<Uri[]> pendingFile;
    private String sharedText;
    private boolean loaded;
    private AlertDialog clipboardDialog;
    private long lastOfferedClip = -1;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        WorksApp.get().attach(this);
        readShare(getIntent());
        root = new FrameLayout(this);
        setContentView(root);
        Views.insets(root);
        boot = new LinearLayout(this);
        boot.setOrientation(LinearLayout.VERTICAL);
        boot.setGravity(Gravity.CENTER);
        boot.setPadding(Views.dp(this, 20), Views.dp(this, 20), Views.dp(this, 20), Views.dp(this, 20));
        status = new TextView(this);
        status.setTextSize(16);
        retry = new Button(this);
        retry.setText("重试");
        retry.setOnClickListener(view -> begin());
        boot.addView(status);
        boot.addView(retry);
        root.addView(boot, new FrameLayout.LayoutParams(-1, -1));
        begin();
    }

    private void begin() {
        status.setText("正在启动作品下载助手…");
        retry.setVisibility(View.GONE);
        WorksApp.get().connect((connection, failure) -> {
            if (isFinishing() || isDestroyed()) return;
            if (failure != null) {
                status.setText(failure);
                retry.setVisibility(View.VISIBLE);
                return;
            }
            showApp(connection);
        });
    }

    private void showApp(JSONObject connection) {
        origin = Uri.parse(connection.optString("url"));
        if ((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            WebView.setWebContentsDebuggingEnabled(true);
        }
        web = new WebView(this);
        Views.webSettings(web);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                if (origin.getHost().equals(target.getHost()) &&
                        origin.getScheme().equals(target.getScheme()) && origin.getPort() == target.getPort()) return false;
                if (request.isForMainFrame() && "https".equalsIgnoreCase(target.getScheme())) openLink(target);
                return true;
            }

            @Override public void onPageFinished(WebView view, String url) {
                loaded = true;
                refresh();
                deliverShare();
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                    FileChooserParams parameters) {
                if (pendingFile != null) pendingFile.onReceiveValue(null);
                pendingFile = callback;
                Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*");
                try {
                    startActivityForResult(picker, WEB_FILE);
                    return true;
                } catch (ActivityNotFoundException unavailable) {
                    pendingFile = null;
                    callback.onReceiveValue(null);
                    return true;
                }
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        root.removeView(boot);
        CookieManager manager = CookieManager.getInstance();
        manager.setAcceptCookie(true);
        manager.setAcceptThirdPartyCookies(web, false);
        manager.setCookie(origin.toString(), "works_android=" + connection.optString("token")
                + "; Path=/; HttpOnly; SameSite=Strict", result -> {
            if (!isFinishing() && web != null) web.loadUrl(origin.toString());
        });
        String componentError = connection.optString("component_error");
        if (!componentError.isEmpty()) Toast.makeText(this, componentError, Toast.LENGTH_LONG).show();
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        readShare(intent);
        deliverShare();
    }

    private void readShare(Intent intent) {
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            CharSequence text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
            if (text != null && text.length() <= 8192) sharedText = text.toString();
        }
    }

    private void deliverShare() {
        if (!loaded || sharedText == null) return;
        web.evaluateJavascript("window.applySharedLink(" + JSONObject.quote(sharedText) + ", '分享')", null);
        ClipboardManager clipboard = getSystemService(ClipboardManager.class);
        ClipDescription description = clipboard == null ? null : clipboard.getPrimaryClipDescription();
        if (description != null) lastOfferedClip = description.getTimestamp();
        sharedText = null;
    }

    private void openLink(Uri url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, url));
        } catch (ActivityNotFoundException unavailable) {
            Toast.makeText(this, "找不到可打开链接的应用", Toast.LENGTH_SHORT).show();
        }
    }

    void openDefaultBrowser(Uri url) {
        if (!"https".equalsIgnoreCase(url.getScheme()) || url.getHost() == null) return;
        PackageManager packages = getPackageManager();
        Intent probe = new Intent(Intent.ACTION_VIEW, Uri.parse("https://example.org/"))
                .addCategory(Intent.CATEGORY_BROWSABLE);
        Intent browserPage = new Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE);
        ResolveInfo preferred = packages.resolveActivity(probe, PackageManager.MATCH_DEFAULT_ONLY);
        List<String> browsers = packages.queryIntentActivities(probe,
                        PackageManager.MATCH_DEFAULT_ONLY | PackageManager.GET_RESOLVED_FILTER).stream()
                .filter(activity -> activity.filter != null && activity.filter.countDataAuthorities() == 0)
                .map(activity -> activity.activityInfo.packageName).distinct().collect(Collectors.toList());
        String defaultPackage = preferred == null ? "" : preferred.activityInfo.packageName;
        Intent page;
        if (browsers.contains(defaultPackage)) {
            page = browserPage.setPackage(defaultPackage);
        } else if (browsers.size() == 1) {
            page = browserPage.setPackage(browsers.get(0));
        } else if (browsers.isEmpty()) {
            Toast.makeText(this, "请先在系统设置中选择默认浏览器。", Toast.LENGTH_LONG).show();
            return;
        } else {
            Intent[] choices = browsers.stream().map(name -> new Intent(browserPage).setPackage(name)).toArray(Intent[]::new);
            page = Intent.createChooser(choices[0], "选择浏览器").putExtra(Intent.EXTRA_INITIAL_INTENTS,
                    Arrays.copyOfRange(choices, 1, choices.length));
        }
        try {
            startActivity(page.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (ActivityNotFoundException unavailable) {
            Toast.makeText(this, "当前没有可以打开该网页的浏览器。", Toast.LENGTH_LONG).show();
        }
    }

    void offerClipboard(boolean automatic) {
        if (!loaded || !hasWindowFocus() || clipboardDialog != null) return;
        ClipboardManager clipboard = getSystemService(ClipboardManager.class);
        ClipDescription description = clipboard == null ? null : clipboard.getPrimaryClipDescription();
        if (description == null || !description.hasMimeType("text/*")) {
            if (!automatic) Toast.makeText(this, "剪贴板没有可粘贴的文字。", Toast.LENGTH_SHORT).show();
            return;
        }
        if (automatic && description.getTimestamp() == lastOfferedClip) return;
        if (automatic && description.getExtras() != null
                && description.getExtras().getBoolean("android.content.extra.IS_SENSITIVE")) return;
        lastOfferedClip = description.getTimestamp();
        clipboardDialog = new AlertDialog.Builder(this)
                .setTitle("一键粘贴")
                .setMessage("读取系统剪贴板里的分享内容，提取链接并替换上一次输入？")
                .setNegativeButton("暂不", null)
                .setPositiveButton("一键粘贴", (dialog, button) -> pasteClipboard(clipboard))
                .create();
        clipboardDialog.setOnDismissListener(dialog -> clipboardDialog = null);
        clipboardDialog.show();
    }

    private void pasteClipboard(ClipboardManager clipboard) {
        ClipData clip = clipboard.getPrimaryClip();
        CharSequence value = clip == null || clip.getItemCount() == 0 ? null : clip.getItemAt(0).getText();
        if (value == null || value.length() == 0 || value.length() > 8192) {
            Toast.makeText(this, "剪贴板没有可用的分享文字。", Toast.LENGTH_SHORT).show();
            return;
        }
        if (loaded) web.evaluateJavascript("window.applySharedLink(" + JSONObject.quote(value.toString())
                + ", '剪贴板')", null);
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && loaded) web.evaluateJavascript("window.maybeOfferClipboard()", null);
    }

    void pickArchiveDirectory() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                        | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION | Intent.FLAG_GRANT_PREFIX_URI_PERMISSION);
        try {
            startActivityForResult(picker, ARCHIVE_DIRECTORY);
        } catch (ActivityNotFoundException unavailable) {
            Toast.makeText(this, "当前系统没有文件夹选择器", Toast.LENGTH_LONG).show();
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == WEB_FILE) {
            if (pendingFile != null) pendingFile.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            pendingFile = null;
        } else if (request == ARCHIVE_DIRECTORY && result == RESULT_OK && data != null && data.getData() != null) {
            Uri selected = data.getData();
            try {
                getContentResolver().takePersistableUriPermission(selected, data.getFlags()
                        & (Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION));
                WorksApp.get().archives().changeTree(selected);
                refresh();
            } catch (SecurityException unavailable) {
                Toast.makeText(this, "该文件夹没有授予写入权限", Toast.LENGTH_LONG).show();
            }
        }
    }

    @Override protected void onResume() {
        super.onResume();
        refresh();
    }

    private void refresh() {
        if (loaded) web.evaluateJavascript("loadCookieStatus(false); loadArchiveRoot();", null);
    }

    @Override protected void onDestroy() {
        WorksApp.get().detach(this);
        if (clipboardDialog != null) clipboardDialog.dismiss();
        if (web != null) {
            root.removeView(web);
            web.destroy();
            web = null;
        }
        if (pendingFile != null) pendingFile.onReceiveValue(null);
        super.onDestroy();
    }
}
