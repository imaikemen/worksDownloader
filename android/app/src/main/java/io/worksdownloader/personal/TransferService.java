package io.worksdownloader.personal;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

public final class TransferService extends Service {
    private static final String CHANNEL = "works-downloads";
    private final Handler timer = new Handler(Looper.getMainLooper());
    private int idle;
    private boolean destroyed;

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        NotificationManager notifications = getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(CHANNEL, "作品下载", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class)
                .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification status = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_download)
                .setContentTitle("作品下载助手")
                .setContentText("正在检查更新、下载或保存作品")
                .setContentIntent(open)
                .setOngoing(true)
                .build();
        startForeground(2100, status, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        idle = 0;
        timer.removeCallbacksAndMessages(null);
        timer.postDelayed(this::poll, 1800);
        return START_NOT_STICKY;
    }

    private void poll() {
        WorksApp.get().checkBusy(active -> {
            if (destroyed) return;
            idle = active ? 0 : idle + 1;
            if (idle >= 3) stopSelf();
            else timer.postDelayed(this::poll, 1900);
        });
    }

    @Override public void onTimeout(int startId, int foregroundServiceType) { stopSelf(startId); }
    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public void onDestroy() {
        destroyed = true;
        timer.removeCallbacksAndMessages(null);
        super.onDestroy();
    }
}
