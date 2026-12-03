package io.worksdownloader.personal;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;

public final class ArchiveProvider extends ContentProvider {
    @Override public boolean onCreate() { return true; }

    static Uri uri(File file) throws IOException {
        String relative = WorksApp.get().archives().relative(file);
        return new Uri.Builder().scheme("content").authority(WorksApp.get().getPackageName() + ".archive")
                .appendPath(relative).build();
    }

    private File file(Uri uri) throws FileNotFoundException {
        ArchiveStore archives = WorksApp.get().archives();
        String relative = uri.getLastPathSegment();
        if (relative == null || uri.getPathSegments().size() != 1) throw new FileNotFoundException();
        try {
            File entry = archives.checkedPath(new File(archives.base(), relative).getPath());
            if (entry.isFile() && !relative.startsWith(".")) return entry;
        } catch (IOException invalid) {
            throw new FileNotFoundException();
        }
        throw new FileNotFoundException();
    }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override public String getType(Uri uri) {
        try { return ArchiveStore.type(file(uri)); }
        catch (FileNotFoundException unavailable) { return null; }
    }

    @Override public Cursor query(Uri uri, String[] columns, String selection, String[] args, String order) {
        String[] fields = columns == null ? new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE} : columns;
        MatrixCursor cursor = new MatrixCursor(fields, 1);
        try {
            File entry = file(uri);
            MatrixCursor.RowBuilder row = cursor.newRow();
            for (String field : fields) {
                if (OpenableColumns.DISPLAY_NAME.equals(field)) row.add(entry.getName());
                else if (OpenableColumns.SIZE.equals(field)) row.add(entry.length());
                else row.add(null);
            }
        } catch (FileNotFoundException unavailable) {
            return cursor;
        }
        return cursor;
    }

    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] args) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String selection, String[] args) { throw new UnsupportedOperationException(); }
}
