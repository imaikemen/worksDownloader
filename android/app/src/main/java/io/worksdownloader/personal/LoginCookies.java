package io.worksdownloader.personal;

import android.net.Uri;
import android.webkit.CookieManager;

import androidx.webkit.CookieManagerCompat;
import androidx.webkit.WebViewFeature;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

final class LoginCookies {
    private static final String[] DOUYIN_REQUEST_PAGES = {
            "https://www.douyin.com/aweme/v1/web/aweme/post/",
            "https://www.douyin.com/aweme/v1/web/aweme/detail/",
            "https://www.douyin.com/aweme/v1/web/user/profile/other/"};
    private static final String[] WEIBO_REQUEST_PAGES = {
            "https://weibo.com/ajax/config/get", "https://weibo.com/ajax/profile/info",
            "https://weibo.com/ajax/statuses/mymblog", "https://weibo.com/ajax/statuses/show"};

    private LoginCookies() {}

    static JSONArray capture(String platform, String[] hosts, Uri currentPage) {
        Set<String> addresses = new LinkedHashSet<>();
        for (String host : hosts) addresses.add("https://" + host + "/");
        if (currentPage != null) {
            addresses.add(currentPage.buildUpon().clearQuery().fragment(null).build().toString());
        }
        String[] requests = switch (platform) {
            case "douyin" -> DOUYIN_REQUEST_PAGES;
            case "weibo" -> WEIBO_REQUEST_PAGES;
            default -> null;
        };
        if (requests != null) for (String url : requests) addresses.add(url);

        CookieManager cookies = CookieManager.getInstance();
        boolean supportsMetadata = WebViewFeature.isFeatureSupported(WebViewFeature.GET_COOKIE_INFO);
        Map<String, JSONObject> records = new LinkedHashMap<>();
        for (String url : addresses) {
            Uri address = Uri.parse(url);
            if (supportsMetadata) {
                try {
                    for (String value : CookieManagerCompat.getCookieInfo(cookies, url)) {
                        addRecord(records, address, value.split(";"), true);
                    }
                    continue;
                } catch (UnsupportedOperationException unavailable) {
                    supportsMetadata = false;
                }
            }
            String header = cookies.getCookie(url);
            if (header == null) continue;
            for (String pair : header.split(";")) addRecord(records, address, new String[]{pair}, false);
        }
        return new JSONArray(records.values());
    }

    private static void addRecord(Map<String, JSONObject> records, Uri address, String[] fields, boolean hasMetadata) {
        if (fields.length == 0 || fields[0].indexOf('=') < 1 || address.getHost() == null) return;
        String[] cookie = fields[0].split("=", 2);
        String name = cookie[0].trim();
        String value = cookie[1].trim();
        if (name.isEmpty()) return;
        String domain = address.getHost().toLowerCase(Locale.ROOT);
        String path = hasMetadata ? "/" : address.getPath();
        if (path == null || path.isEmpty()) path = "/";
        boolean hostOnly = true;
        boolean secure = !hasMetadata;
        boolean httpOnly = false;
        String expires = "";
        for (int i = 1; i < fields.length; i++) {
            String[] attribute = fields[i].trim().split("=", 2);
            String key = attribute[0].toLowerCase(Locale.ROOT);
            String attributeValue = attribute.length > 1 ? attribute[1].trim() : "";
            switch (key) {
                case "domain" -> {
                    String declared = attributeValue.toLowerCase(Locale.ROOT);
                    boolean hasDot = declared.startsWith(".");
                    if (hasDot) declared = declared.substring(1);
                    if (declared.isEmpty() || (!domain.equals(declared) && !domain.endsWith("." + declared))) return;
                    hostOnly = !hasDot && domain.equals(declared);
                    domain = hostOnly ? declared : "." + declared;
                }
                case "path" -> {
                    if (attributeValue.startsWith("/")) path = attributeValue;
                }
                case "expires" -> expires = attributeValue;
                case "secure" -> secure = true;
                case "httponly" -> httpOnly = true;
                case "partitioned" -> { return; }
            }
        }
        String key = domain + "|" + path + "|" + name;
        if (!hasMetadata && !"/".equals(path)) {
            JSONObject root = records.get(domain + "|/|" + name);
            if (root != null && value.equals(root.optString("value"))) return;
        }
        try {
            records.put(key, new JSONObject().put("name", name).put("value", value)
                    .put("domain", domain).put("host_only", hostOnly).put("path", path)
                    .put("secure", secure).put("httponly", httpOnly).put("expires", expires));
        } catch (JSONException malformed) {
            // Ignore a malformed cookie while keeping the rest of the snapshot.
        }
    }
}
