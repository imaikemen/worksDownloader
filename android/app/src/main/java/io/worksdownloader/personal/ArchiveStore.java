package io.worksdownloader.personal;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.MediaStore;
import android.util.Log;
import android.webkit.MimeTypeMap;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

final class ArchiveStore {
    private static final String PUBLIC_ROOT = Environment.DIRECTORY_DOWNLOADS + "/作品下载助手";
    private static final String PENDING = "pending:";
    private final ContentResolver resolver;
    private final SharedPreferences options;
    private final File base;
    private final ExecutorService exporter = Executors.newSingleThreadExecutor();
    private volatile boolean exporting;
    private volatile boolean exportError;
    private long queuedRevision;

    ArchiveStore(Context context, File directory) {
        resolver = context.getContentResolver();
        options = context.getSharedPreferences("android_archive", Context.MODE_PRIVATE);
        base = directory;
    }

    File base() { return base; }
    boolean isExporting() { return exporting; }
    Uri tree() {
        String saved = options.getString("tree", "");
        return saved.isEmpty() ? null : Uri.parse(saved);
    }

    void changeTree(Uri uri) {
        options.edit().putString("tree", uri.toString()).apply();
        resumeExports();
    }

    JSONObject status() {
        JSONObject message = new JSONObject();
        Uri selected = tree();
        try {
            message.put("label", selected == null ? PUBLIC_ROOT : treeLabel(selected));
            message.put("exporting", exporting);
            message.put("error", exportError ? "部分文件暂未保存到所选目录。可重新选择文件夹，或在应用内打开原件。" : "");
        } catch (JSONException impossible) {
            throw new IllegalStateException(impossible);
        }
        return message;
    }

    private String treeLabel(Uri tree) {
        String id = DocumentsContract.getTreeDocumentId(tree);
        int separator = id.indexOf(':');
        return separator >= 0 && separator + 1 < id.length() ? id.substring(separator + 1) : id;
    }

    File checkedPath(String filename) throws IOException {
        File root = base.getCanonicalFile();
        File file = new File(filename).getCanonicalFile();
        if (!file.equals(root) && !file.getPath().startsWith(root.getPath() + File.separator)) {
            throw new IOException("文件不在应用的归档目录下");
        }
        return file;
    }

    String relative(File file) throws IOException {
        return base.getCanonicalFile().toPath().relativize(file.toPath()).toString();
    }

    synchronized void enqueue(String files) {
        try {
            JSONArray paths = new JSONArray(files);
            SharedPreferences.Editor edit = options.edit();
            for (int i = 0; i < paths.length(); i++) {
                File file = checkedPath(paths.getString(i));
                if (file.isFile()) edit.putString(PENDING + file.getPath(), stamp(file));
            }
            if (!edit.commit()) throw new IOException("无法保存导出队列");
        } catch (JSONException | IOException error) {
            throw new IllegalArgumentException("无法登记归档文件", error);
        }
        resumeExports();
    }

    synchronized void resumeExports() {
        queuedRevision++;
        if (exporting || options.getAll().keySet().stream().noneMatch(key -> key.startsWith(PENDING))) return;
        exporting = true;
        exporter.execute(this::drainExports);
    }

    private void drainExports() {
        while (true) {
            long revision;
            Map<String, ?> tasks;
            synchronized (this) {
                revision = queuedRevision;
                tasks = options.getAll();
            }
            boolean failed = false;
            for (Map.Entry<String, ?> entry : tasks.entrySet()) {
                if (!entry.getKey().startsWith(PENDING)) continue;
                try {
                    File source = checkedPath(entry.getKey().substring(PENDING.length()));
                    if (source.isFile()) publish(source);
                    synchronized (this) {
                        if (entry.getValue().equals(options.getString(entry.getKey(), ""))) {
                            options.edit().remove(entry.getKey()).apply();
                        }
                    }
                } catch (Exception error) {
                    failed = true;
                    Log.w("WorksDownloader", "Archive export retry is pending", error);
                }
            }
            synchronized (this) {
                exportError = failed;
                if (queuedRevision == revision) {
                    exporting = false;
                    return;
                }
            }
        }
    }

    private static String stamp(File file) { return file.lastModified() + ":" + file.length(); }

    private void publish(File source) throws IOException {
        String relative = relative(source);
        Uri selected = tree();
        String key = "saved:" + (selected == null ? "downloads" : selected.toString()) + ":" + relative;
        String signature = stamp(source);
        String previous = options.getString(key, "");
        if (previous.startsWith(signature + "|")) {
            Uri saved = Uri.parse(previous.substring(previous.indexOf('|') + 1));
            try (Cursor cursor = resolver.query(saved, null, null, null, null)) {
                if (cursor != null && cursor.moveToFirst()) return;
            }
        }
        Uri output = selected == null ? insertDownload(source, relative) : createDocument(selected, relative, type(source));
        try {
            try (InputStream input = new FileInputStream(source); OutputStream stream = resolver.openOutputStream(output, "w")) {
                if (stream == null) throw new IOException("无法打开归档位置");
                long bytes = copy(input, stream);
                if (bytes != source.length() || !signature.equals(stamp(source))) throw new IOException("文件正在更新");
            }
            if (selected == null) {
                ContentValues complete = new ContentValues();
                complete.put(MediaStore.Downloads.IS_PENDING, 0);
                resolver.update(output, complete, null, null);
            }
            options.edit().putString(key, signature + "|" + output).apply();
        } catch (IOException | RuntimeException error) {
            delete(output, selected != null);
            throw error;
        }
        if (!previous.isEmpty()) delete(Uri.parse(previous.substring(previous.indexOf('|') + 1)), selected != null);
    }

    static long copy(InputStream input, OutputStream output) throws IOException {
        byte[] buffer = new byte[128 * 1024];
        long count = 0;
        for (int bytes; (bytes = input.read(buffer)) != -1; ) {
            output.write(buffer, 0, bytes);
            count += bytes;
        }
        return count;
    }

    private void delete(Uri uri, boolean document) {
        try {
            if (document) DocumentsContract.deleteDocument(resolver, uri);
            else resolver.delete(uri, null, null);
        } catch (RuntimeException | IOException ignored) {
            Log.i("WorksDownloader", "Could not remove a prior exported copy");
        }
    }

    private Uri insertDownload(File source, String relative) throws IOException {
        int slash = relative.lastIndexOf('/');
        String directories = slash < 0 ? "" : relative.substring(0, slash + 1);
        ContentValues values = new ContentValues();
        values.put(MediaStore.Downloads.DISPLAY_NAME, source.getName());
        values.put(MediaStore.Downloads.MIME_TYPE, type(source));
        values.put(MediaStore.Downloads.RELATIVE_PATH, PUBLIC_ROOT + "/" + directories);
        values.put(MediaStore.Downloads.IS_PENDING, 1);
        Uri uri = resolver.insert(MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY), values);
        if (uri == null) throw new IOException("无法创建下载文件");
        return uri;
    }

    private Uri createDocument(Uri selected, String relative, String mime) throws IOException {
        String[] segments = relative.split("/");
        Uri parent = DocumentsContract.buildDocumentUriUsingTree(selected, DocumentsContract.getTreeDocumentId(selected));
        for (int i = 0; i < segments.length - 1; i++) {
            String directory = segments[i];
            Uri child = findDirectory(selected, parent, directory);
            if (child == null) child = DocumentsContract.createDocument(resolver, parent,
                    DocumentsContract.Document.MIME_TYPE_DIR, directory);
            if (child == null) throw new IOException("无法创建作者文件夹");
            parent = child;
        }
        Uri result = DocumentsContract.createDocument(resolver, parent, mime, segments[segments.length - 1]);
        if (result == null) throw new IOException("无法保存作品");
        return result;
    }

    private Uri findDirectory(Uri selected, Uri parent, String name) {
        Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(selected, DocumentsContract.getDocumentId(parent));
        String[] fields = {DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE};
        try (Cursor rows = resolver.query(children, fields, null, null, null)) {
            while (rows != null && rows.moveToNext()) {
                if (name.equals(rows.getString(1)) && DocumentsContract.Document.MIME_TYPE_DIR.equals(rows.getString(2))) {
                    return DocumentsContract.buildDocumentUriUsingTree(selected, rows.getString(0));
                }
            }
        }
        return null;
    }

    static String type(File file) {
        String name = file.getName();
        int dot = name.lastIndexOf('.');
        String suffix = dot < 0 ? "" : name.substring(dot + 1).toLowerCase(Locale.ROOT);
        String mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(suffix);
        return mime == null ? "application/octet-stream" : mime;
    }
}
