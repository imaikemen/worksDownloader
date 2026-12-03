package io.worksdownloader.personal;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.IOException;
import java.util.Arrays;
import java.util.Comparator;

public final class ArchiveActivity extends Activity {
    private File directory;
    private ListView list;
    private TextView heading;
    private TextView empty;

    static void show(Activity activity, String path) {
        try {
            File file = WorksApp.get().archives().checkedPath(path);
            if (file.isDirectory()) activity.startActivity(new Intent(activity, ArchiveActivity.class)
                    .putExtra("path", path));
            else if (file.isFile()) open(activity, file);
            else Toast.makeText(activity, "找不到本地文件", Toast.LENGTH_SHORT).show();
        } catch (IOException failure) {
            Toast.makeText(activity, "无法打开本地文件", Toast.LENGTH_SHORT).show();
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        setContentView(root);
        Views.insets(root);
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(android.view.Gravity.CENTER_VERTICAL);
        Button back = new Button(this);
        back.setText("返回");
        back.setOnClickListener(view -> finish());
        Button up = new Button(this);
        up.setText("上一级");
        up.setOnClickListener(view -> {
            File parent = directory.getParentFile();
            if (parent != null) display(parent);
        });
        heading = new TextView(this);
        heading.setTextSize(15);
        bar.addView(back);
        bar.addView(heading, new LinearLayout.LayoutParams(0, -2, 1));
        bar.addView(up);
        root.addView(bar);
        empty = new TextView(this);
        empty.setText("此目录还没有作品");
        empty.setPadding(Views.dp(this, 16), Views.dp(this, 16), 0, 0);
        root.addView(empty);
        list = new ListView(this);
        list.setEmptyView(empty);
        root.addView(list, new LinearLayout.LayoutParams(-1, 0, 1));
        String path = getIntent().getStringExtra("path");
        display(path == null ? WorksApp.get().archives().base() : new File(path));
    }

    private void display(File requested) {
        try {
            directory = WorksApp.get().archives().checkedPath(requested.getPath());
        } catch (IOException forbidden) {
            return;
        }
        heading.setText(directory.getName());
        File[] files = directory.listFiles(file -> !file.getName().startsWith(".") && !file.getName().equals("jobs"));
        if (files == null) files = new File[0];
        Arrays.sort(files, Comparator.<File, Boolean>comparing(File::isFile).thenComparing(File::getName));
        File[] entries = files;
        String[] labels = Arrays.stream(entries).map(file -> file.getName() + (file.isDirectory() ? "  ›" : "")).toArray(String[]::new);
        list.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_list_item_1, labels));
        list.setOnItemClickListener((parent, view, position, id) -> {
            File file = entries[position];
            if (file.isDirectory()) display(file);
            else show(this, file.getPath());
        });
    }

    private static void open(Activity activity, File file) throws IOException {
        Uri uri = ArchiveProvider.uri(file);
        Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, ArchiveStore.type(file))
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        view.setClipData(ClipData.newRawUri(file.getName(), uri));
        try {
            activity.startActivity(view);
        } catch (ActivityNotFoundException unavailable) {
            Toast.makeText(activity, "当前系统没有可打开此文件的应用", Toast.LENGTH_LONG).show();
        }
    }
}
