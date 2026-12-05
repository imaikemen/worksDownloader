package io.worksdownloader.personal;

import android.app.Application;
import android.content.Intent;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.BiConsumer;
import java.util.function.Consumer;

public final class WorksApp extends Application {
    private static WorksApp instance;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService backend = Executors.newSingleThreadExecutor();
    private ArchiveStore archives;
    private MainActivity screen;
    private PyObject module;
    private JSONObject connection;

    public static WorksApp get() {
        return instance;
    }

    @Override public void onCreate() {
        super.onCreate();
        instance = this;
        archives = new ArchiveStore(this, new File(getFilesDir(), "WorksDownloader"));
        archives.resumeExports();
    }

    ArchiveStore archives() { return archives; }
    void attach(MainActivity activity) { screen = activity; }
    void detach(MainActivity activity) { if (screen == activity) screen = null; }

    void connect(BiConsumer<JSONObject, String> reply) {
        backend.execute(() -> {
            try {
                if (connection == null) {
                    if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
                    module = Python.getInstance().getModule("works_mobile");
                    File asset = new File(getCacheDir(), "works-core.zip");
                    try (InputStream input = getAssets().open("works-core.zip");
                         FileOutputStream output = new FileOutputStream(asset)) {
                        ArchiveStore.copy(input, output);
                    }
                    connection = new JSONObject(module.callAttr("start", asset.getAbsolutePath(),
                            new File(getFilesDir(), "works").getAbsolutePath(),
                            archives.base().getAbsolutePath(), getApplicationInfo().nativeLibraryDir).toString());
                    String error = module.callAttr("check_components").toString();
                    if (!error.isEmpty()) connection.put("component_error", error);
                }
                main.post(() -> reply.accept(connection, null));
            } catch (Exception error) {
                Log.e("WorksDownloader", "Could not initialize Android engine", error);
                main.post(() -> reply.accept(null, "下载组件启动失败，请重试。"));
            }
        });
    }

    void saveLogin(String platform, String cookies, Consumer<JSONObject> reply) {
        backend.execute(() -> {
            try {
                JSONObject result = new JSONObject(module.callAttr("save_login", platform, cookies).toString());
                main.post(() -> reply.accept(result));
            } catch (Exception error) {
                main.post(() -> reply.accept(new JSONObject()));
            }
        });
    }

    void checkBusy(java.util.function.Consumer<Boolean> reply) {
        backend.execute(() -> {
            boolean running = false;
            try {
                running = module != null && module.callAttr("busy").toBoolean();
            } catch (Exception error) {
                Log.w("WorksDownloader", "Unable to query transfer status");
            }
            boolean active = running || archives.isExporting();
            main.post(() -> reply.accept(active));
        });
    }

    public static String storageStatus() { return get().archives.status().toString(); }
    public static void enqueueExport(String files) { get().archives.enqueue(files); }
    public static String mediaCall(String op, String payloadJson) { return MediaBridge.handle(op, payloadJson); }

    public static void keepWorking() {
        WorksApp app = get();
        app.main.post(() -> {
            try {
                app.startForegroundService(new Intent(app, TransferService.class));
            } catch (IllegalStateException | SecurityException unavailable) {
                Log.i("WorksDownloader", "Transfer service start deferred by Android");
            }
        });
    }

    public static void chooseFolder() {
        WorksApp app = get();
        app.main.post(() -> { if (app.screen != null) app.screen.pickArchiveDirectory(); });
    }

    public static void openLogin(String platform, String title, String url) {
        WorksApp app = get();
        app.main.post(() -> {
            if (app.screen != null) app.screen.startActivity(new Intent(app.screen, LoginActivity.class)
                    .putExtra("platform", platform).putExtra("title", title).putExtra("url", url));
        });
    }

    public static void openBrowserLogin(String url) {
        WorksApp app = get();
        app.main.post(() -> { if (app.screen != null) app.screen.openDefaultBrowser(Uri.parse(url)); });
    }

    public static void offerClipboard(boolean automatic) {
        WorksApp app = get();
        app.main.post(() -> { if (app.screen != null) app.screen.offerClipboard(automatic); });
    }

    public static void openArchive(String path) {
        WorksApp app = get();
        app.main.post(() -> { if (app.screen != null) ArchiveActivity.show(app.screen, path); });
    }

    public static void finishScreen() {
        WorksApp app = get();
        app.main.post(() -> { if (app.screen != null) app.screen.finish(); });
    }
}
