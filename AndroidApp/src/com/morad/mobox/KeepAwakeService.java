package com.morad.mobox;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.app.UiModeManager;
import android.content.res.Configuration;
import android.content.pm.PackageManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.media.AudioManager;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

/**
 * Prevents the Mi Box 4 (Android 9 / Amlogic S905X) from dropping into hardware
 * suspend-to-RAM when the TV sends HDMI-CEC <Standby>, and keeps internal HDMI
 * media volume at 100% (15/15) so the TV remote has full loudness across TV Bro
 * and all streaming apps.
 *
 * Root cause verified on MIBOX4 (PI.3933):
 *   1. mDecoupleHalAutoSuspendModeFromDisplayConfig=false causes Amlogic PowerHAL
 *      to freeze the CPU and drop Wi-Fi the moment Display Power enters OFF,
 *      ignoring PARTIAL_WAKE_LOCK.
 *   2. Reading /sys/class/amhdmitx/amhdmitx0/hpd_state is blocked by SELinux
 *      (avc: denied on sysfs_amhdmitx).
 *   3. Intercepting Intent.ACTION_SCREEN_OFF synchronously (while Android's
 *      Broadcasts suspend blocker is held) and acquiring ACQUIRE_CAUSES_WAKEUP
 *      cancels Amlogic hardware suspend before it can freeze the box. Paired with
 *      hdmi_control_one_touch_play_enabled=0, this never turns the TV back on.
 */
public class KeepAwakeService extends Service {
    private static final String TAG = "MoBoxWakeGuard";
    private static final String CHANNEL_ID = "mobox_wake_guard";
    private static final int NOTIF_ID = 1001;
    private static final String PREFS = "mobox_prefs";
    private static final String KEY_AUTO_MAX_VOL = "auto_max_volume";
    private static final String KEY_INTERCEPT_SLEEP = "intercept_sleep";

    private PowerManager powerManager;
    private PowerManager.WakeLock partialLock;
    private WifiManager.WifiLock wifiLock;
    private long lastWakeMs = 0L;

    private final BroadcastReceiver receiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (intent == null || intent.getAction() == null) return;
            String action = intent.getAction();
            if (Intent.ACTION_SCREEN_OFF.equals(action)) {
                if (isSleepInterceptEnabled()) {
                    Log.i(TAG, "SCREEN_OFF intercepted; cancelling Amlogic deep-sleep suspend");
                    wakeDisplay("SCREEN_OFF_INTERCEPT");
                }
            } else if ("android.intent.action.HDMI_PLUGGED".equals(action)) {
                boolean plugged = intent.getBooleanExtra("state", false);
                Log.i(TAG, "HDMI_PLUGGED state=" + plugged);
                if (plugged) {
                    wakeDisplay("HDMI_PLUGGED");
                    enforceFullMediaVolume();
                }
            } else if (AudioManager.ACTION_HDMI_AUDIO_PLUG.equals(action)) {
                int state = intent.getIntExtra(AudioManager.EXTRA_AUDIO_PLUG_STATE, 0);
                Log.i(TAG, "HDMI_AUDIO_PLUG state=" + state);
                if (state == 1) {
                    wakeDisplay("HDMI_AUDIO_PLUG");
                    enforceFullMediaVolume();
                }
            }
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        if (!isTelevision(this)) { stopSelf(); return; }
        powerManager = (PowerManager) getSystemService(POWER_SERVICE);
        startForegroundCompat();
        acquireLocks();
        enforceFullMediaVolume();

        IntentFilter filter = new IntentFilter();
        filter.addAction(Intent.ACTION_SCREEN_OFF);
        filter.addAction("android.intent.action.HDMI_PLUGGED");
        filter.addAction(AudioManager.ACTION_HDMI_AUDIO_PLUG);
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(receiver, filter, Context.RECEIVER_EXPORTED);
        } else {
            registerReceiver(receiver, filter);
        }

        Log.i(TAG, "KeepAwakeService v2.3 started (zero sysfs polling, sync SCREEN_OFF guard)");
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (!isTelevision(this)) { stopSelf(); return START_NOT_STICKY; }
        acquireLocks();
        if (intent != null && intent.getBooleanExtra("force_volume", false)) {
            enforceFullMediaVolume();
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        try {
            unregisterReceiver(receiver);
        } catch (Throwable ignored) {
        }
        if (partialLock != null && partialLock.isHeld()) {
            try { partialLock.release(); } catch (Throwable ignored) {}
        }
        if (wifiLock != null && wifiLock.isHeld()) {
            try { wifiLock.release(); } catch (Throwable ignored) {}
        }
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private boolean isSleepInterceptEnabled() {
        SharedPreferences sp = getSharedPreferences(PREFS, MODE_PRIVATE);
        return sp.getBoolean(KEY_INTERCEPT_SLEEP, true);
    }

    private boolean isAutoMaxVolumeEnabled() {
        SharedPreferences sp = getSharedPreferences(PREFS, MODE_PRIVATE);
        return sp.getBoolean(KEY_AUTO_MAX_VOL, true);
    }

    public void enforceFullMediaVolume() {
        if (!isAutoMaxVolumeEnabled()) return;
        try {
            AudioManager am = (AudioManager) getSystemService(AUDIO_SERVICE);
            if (am == null) return;
            int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
            int cur = am.getStreamVolume(AudioManager.STREAM_MUSIC);
            if (max > 0 && cur < max) {
                am.setStreamVolume(AudioManager.STREAM_MUSIC, max, 0);
                Log.i(TAG, "Raised STREAM_MUSIC volume from " + cur + " to " + max);
            }
        } catch (Throwable t) {
            Log.w(TAG, "enforceFullMediaVolume failed: " + t.getMessage());
        }
    }

    private void startForegroundCompat() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID,
                    "MoBox TV Auto-Wake & Audio",
                    NotificationManager.IMPORTANCE_MIN
            );
            ch.setShowBadge(false);
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) nm.createNotificationChannel(ch);
            Notification n = new Notification.Builder(this, CHANNEL_ID)
                    .setContentTitle("MoBox Wake & Audio Guard")
                    .setContentText("Keeping TV wake & full HDMI audio ready")
                    .setSmallIcon(android.R.drawable.ic_lock_idle_charging)
                    .setOngoing(true)
                    .build();
            startForeground(NOTIF_ID, n);
        } else {
            Notification n = new Notification.Builder(this)
                    .setContentTitle("MoBox Wake & Audio Guard")
                    .setSmallIcon(android.R.drawable.ic_lock_idle_charging)
                    .setOngoing(true)
                    .build();
            startForeground(NOTIF_ID, n);
        }
    }

    @SuppressWarnings("deprecation")
    private void acquireLocks() {
        if (powerManager != null) {
            if (partialLock == null) {
                partialLock = powerManager.newWakeLock(
                        PowerManager.PARTIAL_WAKE_LOCK,
                        "MoBox:NoDeepSleep"
                );
                partialLock.setReferenceCounted(false);
            }
            if (!partialLock.isHeld()) {
                partialLock.acquire();
            }
        }
        try {
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
            if (wm != null) {
                if (wifiLock == null) {
                    wifiLock = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "MoBox:KeepWifi");
                    wifiLock.setReferenceCounted(false);
                }
                if (!wifiLock.isHeld()) {
                    wifiLock.acquire();
                }
            }
        } catch (Throwable ignored) {
        }
    }

    @SuppressWarnings("deprecation")
    private void wakeDisplay(String reason) {
        if (powerManager == null) return;
        long now = SystemClock.elapsedRealtime();
        if (now - lastWakeMs < 700L) return;
        lastWakeMs = now;
        try {
            Log.i(TAG, "Waking display (" + reason + ")");
            PowerManager.WakeLock wl = powerManager.newWakeLock(
                    PowerManager.FULL_WAKE_LOCK
                            | PowerManager.ACQUIRE_CAUSES_WAKEUP
                            | PowerManager.ON_AFTER_RELEASE,
                    "MoBox:TvWake"
            );
            wl.acquire(4500L);
        } catch (Throwable t) {
            Log.w(TAG, "wakeDisplay failed: " + t.getMessage());
        }
    }

    static boolean isTelevision(Context ctx) {
        UiModeManager mode = (UiModeManager) ctx.getSystemService(Context.UI_MODE_SERVICE);
        return (mode != null && mode.getCurrentModeType() == Configuration.UI_MODE_TYPE_TELEVISION)
                || ctx.getPackageManager().hasSystemFeature(PackageManager.FEATURE_LEANBACK);
    }

    public static void ensureStarted(Context ctx) {
        if (!isTelevision(ctx)) return;
        Intent i = new Intent(ctx, KeepAwakeService.class);
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                ctx.startForegroundService(i);
            } else {
                ctx.startService(i);
            }
        } catch (Throwable ignored) {
        }
    }
}
