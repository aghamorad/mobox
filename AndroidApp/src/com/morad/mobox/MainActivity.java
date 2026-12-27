package com.morad.mobox;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.pm.PackageInfo;
import android.bluetooth.BluetoothDevice;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.media.AudioManager;
import android.net.Uri;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.StatFs;
import android.provider.Settings;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;

/**
 * 100% native Android UI (no WebView) so D-Pad remotes (OK / Enter),
 * Bluetooth mice, and phone touchscreens all focus and click reliably.
 */
public class MainActivity extends Activity {

    private static final String[][] CORE_APPS = new String[][] {
        {
            "mytv",
            "TV Live (use your own sources)",
            "com.github.mytv.android",
            "https://github.com/mytv-android/mytv-android/releases/download/V2.2.0.219/mytv-android-tv-2.2.0.219-all-sdk23-original.apk",
            "https://github.com/mytv-android/mytv-android/releases/download/V2.2.0.219/mytv-android-tv-2.2.0.219-all-sdk23-original.apk"
        },
        {
            "smarttube",
            "SmartTube (Ad-Free YouTube)",
            "org.smarttube.stable",
            "https://github.com/yuliskov/SmartTube/releases/download/32.56s/SmartTube_stable_32.56_armeabi-v7a.apk",
            "https://github.com/yuliskov/SmartTube/releases/download/32.56s/SmartTube_stable_32.56_arm64-v8a.apk"
        },
        {
            "tvbro",
            "TV Bro 3.0.5 (TV Web Browser)",
            "com.phlox.tvwebbrowser",
            "https://github.com/truefedex/tv-bro/releases/download/v3.0.5/tvbro-3.0.5-generic-geckoExcluded.apk",
            "https://github.com/truefedex/tv-bro/releases/download/v3.0.5/tvbro-3.0.5-generic-geckoExcluded.apk"
        },
        {
            "matvt",
            "MATVT (Remote Mouse & Scroll Helper)",
            "io.github.virresh.matvt",
            "https://github.com/virresh/matvt/releases/download/v1.0.6/matvt-app-release-v1.0.6.apk",
            "https://github.com/virresh/matvt/releases/download/v1.0.6/matvt-app-release-v1.0.6.apk"
        },
        {
            "aerialviews",
            "Aerial Views (4K Space & Nature Slideshow)",
            "com.neilturner.aerialviews",
            "https://github.com/theothernt/AerialViews/releases/download/1.8.5/aerial-views-1.8.5.apk",
            "https://github.com/theothernt/AerialViews/releases/download/1.8.5/aerial-views-1.8.5.apk"
        }
    };

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private TextView statusTitle;
    private TextView statusBody;
    private ProgressBar progressBar;
    private Button heroButton;
    private LinearLayout appsContainer;
    private TextView btStatusText;
    private LinearLayout btDevicesContainer;
    private TextView audioStatusText;
    private LinearLayout selfUpdateCard;
    private TextView selfUpdateText;
    private Button selfUpdateBtn;
    private UpdateRelease pendingUpdate; // Main-thread owned; workers capture a single verified offer.
    private MagicMousePairer magicMousePairer;
    private volatile boolean busy = false;
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        KeepAwakeService.ensureStarted(this);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        if (isTvDevice()) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Color.parseColor("#0D0F14"));
        scroll.setFillViewport(true);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(24);
        root.setPadding(pad, pad, pad, dp(40));
        scroll.addView(root);

        // Header
        TextView title = new TextView(this);
        title.setText("MoBox");
        title.setTextColor(Color.parseColor("#F4F1EA"));
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 28);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        root.addView(title);

        TextView sub = new TextView(this);
        String kind = isTvDevice() ? "Mi Box / Android TV" : "Android Phone / Tablet";
        String arch = is64Bit() ? "64-bit (arm64-v8a)" : "32-bit (armeabi-v7a)";
        sub.setText(Build.MANUFACTURER + " " + Build.MODEL + " (" + kind + ")  •  " + arch + "  •  " + getFreeStorageMb() + " MB free");
        sub.setTextColor(Color.parseColor("#949DB0"));
        sub.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        sub.setPadding(0, dp(4), 0, dp(18));
        root.addView(sub);

        // 0. Quiet In-App Self-Update Card (appears automatically when a newer MoBox release is ready)
        selfUpdateCard = makeCard();
        selfUpdateCard.setVisibility(View.GONE);
        root.addView(selfUpdateCard, cardLp());

        selfUpdateText = new TextView(this);
        selfUpdateText.setText("A new MoBox update is ready to install.");
        selfUpdateText.setTextColor(Color.parseColor("#5CE092"));
        selfUpdateText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        selfUpdateText.setTypeface(Typeface.DEFAULT_BOLD);
        selfUpdateText.setPadding(0, 0, 0, dp(8));
        selfUpdateCard.addView(selfUpdateText);

        selfUpdateBtn = makeButton("Update & Install MoBox Now", "#32B868", "#FFFFFF");
        selfUpdateBtn.setOnClickListener(v -> installSelfUpdateAsync());
        selfUpdateCard.addView(selfUpdateBtn);

        checkSelfUpdateAsync();

        // 1. Apple Magic Mouse & Loud HDMI Audio Card (TOP on TV so zero scrolling needed!)
        LinearLayout mouseAudioCard = makeCard();
        root.addView(mouseAudioCard, cardLp());

        TextView maTitle = new TextView(this);
        maTitle.setText("1. Apple Magic Mouse & HDMI Audio");
        maTitle.setTextColor(Color.parseColor("#F4F1EA"));
        maTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        maTitle.setTypeface(Typeface.DEFAULT_BOLD);
        mouseAudioCard.addView(maTitle);

        audioStatusText = new TextView(this);
        audioStatusText.setTextColor(Color.parseColor("#5CE092"));
        audioStatusText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        audioStatusText.setPadding(0, dp(6), 0, dp(6));
        mouseAudioCard.addView(audioStatusText);
        refreshAudioStatus();
        if (!isTvDevice()) audioStatusText.setVisibility(View.GONE);

        Button btnMaxVol = makeButton("Boost HDMI Audio to 100% (15/15)", "#32B868", "#FFFFFF");
        btnMaxVol.setOnClickListener(v -> {
            setMaxHdmiVolume();
            refreshAudioStatus();
        });
        if (isTvDevice()) mouseAudioCard.addView(btnMaxVol, btnLp());

        btStatusText = new TextView(this);
        btStatusText.setText("Magic Mouse (AA batteries): Flip switch OFF → ON (blinking green; Mac Bluetooth OFF), then press Scan & Pair. Auto-enters PIN 0000.");
        btStatusText.setTextColor(Color.parseColor("#A9B2C6"));
        btStatusText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        btStatusText.setPadding(0, dp(12), 0, dp(6));
        mouseAudioCard.addView(btStatusText);

        Button btnPairMagic = makeButton("Scan & Pair Apple Magic Mouse (Auto PIN 0000)", "#E5A913", "#0D0F14");
        btnPairMagic.setOnClickListener(v -> startMagicMouseScan());
        mouseAudioCard.addView(btnPairMagic, btnLp());

        Button btnTvBt = makeButton("Open Android TV Accessories Screen", "#1C212D", "#F4F1EA");
        btnTvBt.setOnClickListener(v -> openTvAccessoriesScreen());
        mouseAudioCard.addView(btnTvBt, btnLp());

        btDevicesContainer = new LinearLayout(this);
        btDevicesContainer.setOrientation(LinearLayout.VERTICAL);
        mouseAudioCard.addView(btDevicesContainer, btnLp());

        magicMousePairer = new MagicMousePairer(this, new MagicMousePairer.Listener() {
            @Override
            public void onStatus(String message) {
                if (btStatusText != null) btStatusText.setText(message);
            }

            @Override
            public void onDevicesChanged(List<BluetoothDevice> found, List<BluetoothDevice> bonded) {
                rebuildBluetoothList(found, bonded);
            }
        });
        rebuildBluetoothList(new ArrayList<>(), magicMousePairer.getBondedDevices());

        // 2. Primary 1-Click Setup Card
        LinearLayout heroCard = makeCard();
        root.addView(heroCard, cardLp());

        statusTitle = new TextView(this);
        statusTitle.setText("2. Set Up Everything in One Click");
        statusTitle.setTextColor(Color.parseColor("#F4F1EA"));
        statusTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        statusTitle.setTypeface(Typeface.DEFAULT_BOLD);
        heroCard.addView(statusTitle);

        statusBody = new TextView(this);
        statusBody.setText("Requests missing TV Live, SmartTube, TV Bro, MATVT and Aerial Views apps. Android asks before installing. No channels or launcher are included.");
        statusBody.setTextColor(Color.parseColor("#A9B2C6"));
        statusBody.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        statusBody.setPadding(0, dp(6), 0, dp(14));
        heroCard.addView(statusBody);

        heroButton = makeButton("Set Up Mi Box Now (All-in-One)", "#32B868", "#FFFFFF");
        heroButton.setOnClickListener(v -> runOneClickSetup());
        heroCard.addView(heroButton);

        progressBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progressBar.setMax(CORE_APPS.length + 1);
        progressBar.setProgress(0);
        LinearLayout.LayoutParams pbLp = new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, dp(10));
        pbLp.topMargin = dp(12);
        heroCard.addView(progressBar, pbLp);

        // 3. Quick TV Settings Card
        LinearLayout tvCard = makeCard();
        root.addView(tvCard, cardLp());

        TextView tvTitle = new TextView(this);
        tvTitle.setText("3. Quick TV Controls");
        tvTitle.setTextColor(Color.parseColor("#F4F1EA"));
        tvTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        tvTitle.setTypeface(Typeface.DEFAULT_BOLD);
        tvTitle.setPadding(0, 0, 0, dp(10));
        tvCard.addView(tvTitle);

        TextView lists = new TextView(this);
        lists.setText("No channels are bundled. Open your TV player and select your own local playlist.");
        lists.setTextColor(Color.parseColor("#A9B2C6"));
        tvCard.addView(lists);

        Button btnScreensaver = makeButton("Pick 4K Space & Nature Screensaver (Aerial Views)", "#1C212D", "#F4F1EA");
        btnScreensaver.setOnClickListener(v -> openSystemScreen(Settings.ACTION_DREAM_SETTINGS));
        tvCard.addView(btnScreensaver, btnLp());

        Button btnHome = makeButton("Pick Home Screen (Hume Launcher)", "#1C212D", "#F4F1EA");
        btnHome.setOnClickListener(v -> openSystemScreen(Settings.ACTION_HOME_SETTINGS));
        tvCard.addView(btnHome, btnLp());

        Button btnAccessibility = makeButton("Turn On MATVT Remote Mouse & Scroll Helper", "#1C212D", "#F4F1EA");
        btnAccessibility.setOnClickListener(v -> openSystemScreen(Settings.ACTION_ACCESSIBILITY_SETTINGS));
        tvCard.addView(btnAccessibility, btnLp());

        TextView companionNotice = new TextView(this);
        companionNotice.setText("For phone remote control, open the private link from the Mac app. Unpaired air mouse and router configuration are not available in this preview.");
        companionNotice.setTextColor(Color.parseColor("#A9B2C6"));
        root.addView(companionNotice);

        // 4. Individual Apps Card
        LinearLayout appsCard = makeCard();
        root.addView(appsCard, cardLp());

        TextView appsTitle = new TextView(this);
        appsTitle.setText("4. Individual Apps (" + arch + ")");
        appsTitle.setTextColor(Color.parseColor("#F4F1EA"));
        appsTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        appsTitle.setTypeface(Typeface.DEFAULT_BOLD);
        appsTitle.setPadding(0, 0, 0, dp(8));
        appsCard.addView(appsTitle);

        appsContainer = new LinearLayout(this);
        appsContainer.setOrientation(LinearLayout.VERTICAL);
        appsCard.addView(appsContainer);
        // onResume populates package state once the screen becomes visible.

        // Footer
        TextView footer = new TextView(this);
        String version = "";
        try { version = " v" + getPackageManager().getPackageInfo(getPackageName(), 0).versionName; }
        catch (PackageManager.NameNotFoundException ignored) {}
        footer.setText("Made by Morad  •  MoBox" + version + " (Native Android TV + Phone)");
        footer.setTextColor(Color.parseColor("#5E677A"));
        footer.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        footer.setGravity(Gravity.CENTER_HORIZONTAL);
        footer.setPadding(0, dp(14), 0, 0);
        root.addView(footer);

        setContentView(scroll);
        btnPairMagic.requestFocus();

        Intent launchIntent = getIntent();
        if (launchIntent != null && ("com.morad.mobox.ACTION_PAIR_MAGIC_MOUSE".equals(launchIntent.getAction())
                || launchIntent.getBooleanExtra("pair_magic_mouse", false))) {
            mainHandler.postDelayed(this::startMagicMouseScan, 350L);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (intent != null && ("com.morad.mobox.ACTION_PAIR_MAGIC_MOUSE".equals(intent.getAction())
                || intent.getBooleanExtra("pair_magic_mouse", false))) {
            startMagicMouseScan();
        }
    }

    @Override
    protected void onDestroy() {
        mainHandler.removeCallbacksAndMessages(null);
        if (magicMousePairer != null) {
            magicMousePairer.stop();
        }
        super.onDestroy();
    }

    private void refreshAudioStatus() {
        if (audioStatusText == null) return;
        try {
            AudioManager am = (AudioManager) getSystemService(AUDIO_SERVICE);
            if (am != null) {
                int cur = am.getStreamVolume(AudioManager.STREAM_MUSIC);
                int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
                audioStatusText.setText("HDMI Media Volume: " + cur + " / " + max
                        + (cur >= max ? " (100% — Full loudness)" : " (Low — tap below to raise to 100%)"));
                audioStatusText.setTextColor(Color.parseColor(cur >= max ? "#5CE092" : "#E5A913"));
            }
        } catch (Throwable ignored) {}
    }

    private void setMaxHdmiVolume() {
        try {
            AudioManager am = (AudioManager) getSystemService(AUDIO_SERVICE);
            if (am != null) {
                int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
                am.setStreamVolume(AudioManager.STREAM_MUSIC, max, 0);
            }
        } catch (Throwable ignored) {}
    }

    private void startMagicMouseScan() {
        if (magicMousePairer != null) {
            magicMousePairer.startScan(true);
        }
    }

    private void openTvAccessoriesScreen() {
        try {
            Intent i = new Intent("com.google.android.intent.action.CONNECT_INPUT");
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
            return;
        } catch (Exception ignored) {}
        try {
            Intent i = new Intent();
            i.setClassName("com.android.tv.settings", "com.android.tv.settings.accessories.AddAccessoryActivity");
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
            return;
        } catch (Exception ignored) {}
        openSystemScreen(Settings.ACTION_BLUETOOTH_SETTINGS);
    }

    private void rebuildBluetoothList(List<BluetoothDevice> found, List<BluetoothDevice> bonded) {
        if (btDevicesContainer == null) return;
        btDevicesContainer.removeAllViews();
        List<BluetoothDevice> named = new ArrayList<>();
        for (BluetoothDevice dev : found) {
            String rawName = null;
            try { rawName = dev.getName(); } catch (Throwable ignored) {}
            if (rawName != null && !rawName.trim().isEmpty()) {
                if (MagicMousePairer.isLikelyMagicMouse(dev)) {
                    named.add(0, dev);
                } else {
                    named.add(dev);
                }
            }
        }
        for (final BluetoothDevice dev : named) {
            String name = MagicMousePairer.safeName(dev);
            boolean isMagic = MagicMousePairer.isLikelyMagicMouse(dev);
            String label = (isMagic ? "[Pair Magic Mouse]  " : "[Pair]  ") + name + " (" + dev.getAddress() + ")";
            Button b = makeButton(label, isMagic ? "#32B868" : "#1C212D", "#FFFFFF");
            b.setOnClickListener(v -> {
                if (magicMousePairer != null) magicMousePairer.pairDevice(dev);
            });
            btDevicesContainer.addView(b, btnLp());
        }
        for (final BluetoothDevice dev : bonded) {
            String name = MagicMousePairer.safeName(dev);
            Button b = makeButton("[Paired — Tap to Connect]  " + name + " (" + dev.getAddress() + ")", "#151922", "#5CE092");
            b.setOnClickListener(v -> {
                if (magicMousePairer != null) magicMousePairer.connectHidProfile(dev);
            });
            btDevicesContainer.addView(b, btnLp());
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        rebuildAppButtons();
    }

    private void rebuildAppButtons() {
        if (appsContainer == null) return;
        appsContainer.removeAllViews();
        boolean arm64 = is64Bit();
        for (final String[] row : CORE_APPS) {
            final String key = row[0];
            final String title = row[1];
            final String pkg = row[2];
            final String url = arm64 ? row[4] : row[3];
            boolean installed = isPackageInstalled(pkg);
            String label = (installed ? "[Installed]  " : "[Install]  ") + title;
            Button b = makeButton(label, installed ? "#151922" : "#1C212D", installed ? "#5CE092" : "#F4F1EA");
            b.setOnClickListener(v -> installSingleAsync(title, key, pkg, url));
            appsContainer.addView(b, btnLp());
        }
    }

    // ------------------------------------------------------------------ UI Helpers

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private LinearLayout.LayoutParams cardLp() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(14);
        return lp;
    }

    private LinearLayout.LayoutParams btnLp() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(8);
        return lp;
    }

    private LinearLayout makeCard() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(18), dp(18), dp(18), dp(18));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor("#151922"));
        bg.setCornerRadius(dp(14));
        bg.setStroke(dp(1), Color.parseColor("#2A3142"));
        card.setBackground(bg);
        return card;
    }

    private Button makeButton(String text, String fillHex, String textHex) {
        Button btn = new Button(this);
        btn.setText(text);
        btn.setAllCaps(false);
        btn.setTextColor(Color.parseColor(textHex));
        btn.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        btn.setTypeface(Typeface.DEFAULT_BOLD);
        btn.setPadding(dp(16), dp(12), dp(16), dp(12));
        btn.setMinimumHeight(dp(50));
        btn.setFocusable(true);
        btn.setFocusableInTouchMode(false);

        GradientDrawable normal = new GradientDrawable();
        normal.setColor(Color.parseColor(fillHex));
        normal.setCornerRadius(dp(10));
        normal.setStroke(dp(1), Color.parseColor("#353D52"));

        GradientDrawable focused = new GradientDrawable();
        focused.setColor(Color.parseColor(fillHex));
        focused.setCornerRadius(dp(10));
        focused.setStroke(dp(3), Color.parseColor("#E5A913")); // Bold Paul Rand gold focus ring for TV remote!

        GradientDrawable pressed = new GradientDrawable();
        pressed.setColor(Color.parseColor("#E84A27"));
        pressed.setCornerRadius(dp(10));
        pressed.setStroke(dp(3), Color.WHITE);

        StateListDrawable states = new StateListDrawable();
        states.addState(new int[] { android.R.attr.state_pressed }, pressed);
        states.addState(new int[] { android.R.attr.state_focused }, focused);
        states.addState(new int[] { android.R.attr.state_selected }, focused);
        states.addState(new int[] {}, normal);
        btn.setBackground(states);
        return btn;
    }

    private void setStatus(final String title, final String body, final int step) {
        mainHandler.post(() -> {
            if (title != null) statusTitle.setText(title);
            if (body != null) statusBody.setText(body);
            if (step >= 0) progressBar.setProgress(step);
        });
    }

    // ------------------------------------------------------------------ Actions

    private void runOneClickSetup() {
        if (busy) return;
        busy = true;
        heroButton.setEnabled(false);
        new Thread(() -> {
            try {
                boolean arm64 = is64Bit();
                int step = 0;
                for (String[] row : CORE_APPS) {
                    step++;
                    String key = row[0];
                    String title = row[1];
                    String pkg = row[2];
                    String url = arm64 ? row[4] : row[3];
                    if (isPackageInstalled(pkg)) {
                        setStatus("Checking apps (" + step + "/" + CORE_APPS.length + ")", "Keeping existing " + title, step);
                        Thread.sleep(200);
                        continue;
                    }
                    setStatus("Downloading (" + step + "/" + CORE_APPS.length + ")", "Downloading " + title + "…", step);
                    File apk = downloadToCache(url);
                    setStatus("Installing (" + step + "/" + CORE_APPS.length + ")", "Tap Install on the screen for " + title, step);
                    try { installApkSession(apk, pkg, null); } finally { apk.delete(); }
                    Thread.sleep(1600);
                }
                setStatus("Install requests submitted", "Confirm each Android install prompt. No channel list was installed. Use TV settings to choose your existing home screen and screensaver.", CORE_APPS.length + 1);
            } catch (Exception e) {
                setStatus("Setup Note", "Stopped: " + e.getMessage(), -1);
            } finally {
                busy = false;
                mainHandler.post(() -> {
                    heroButton.setEnabled(true);
                    rebuildAppButtons();
                });
            }
        }).start();
    }

    private void installSingleAsync(final String title, final String key, final String pkg, final String url) {
        if (busy) {
            setStatus(null, "Please wait for the current install to finish…", -1);
            return;
        }
        busy = true;
        new Thread(() -> {
            try {
                setStatus("Downloading " + title, "Fetching APK from GitHub…", 1);
                File apk = downloadToCache(url);
                setStatus("Installing " + title, "Approve the install prompt on screen.", 2);
                try { installApkSession(apk, pkg, null); } finally { apk.delete(); }
            } catch (Exception e) {
                setStatus("Install Note", "Could not download " + title + ": " + e.getMessage(), -1);
            } finally {
                busy = false;
                mainHandler.post(this::rebuildAppButtons);
            }
        }).start();
    }

    private void openSystemScreen(String action) {
        try {
            Intent intent = new Intent(action);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(intent);
        } catch (Exception e) {
            try {
                Intent fallback = new Intent(Settings.ACTION_SETTINGS);
                fallback.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(fallback);
            } catch (Exception ignored) {}
        }
    }

    private boolean isTvDevice() {
        return KeepAwakeService.isTelevision(this);
    }

    private boolean is64Bit() {
        for (String abi : Build.SUPPORTED_ABIS) {
            if ("arm64-v8a".equals(abi) || "x86_64".equals(abi)) return true;
        }
        return false;
    }

    private boolean isPackageInstalled(String pkg) {
        try {
            getPackageManager().getPackageInfo(pkg, 0);
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private long getFreeStorageMb() {
        try {
            StatFs stat = new StatFs(Environment.getDataDirectory().getPath());
            return (stat.getAvailableBlocksLong() * stat.getBlockSizeLong()) / (1024L * 1024L);
        } catch (Exception e) {
            return 0;
        }
    }

    private String getWifiIp() {
        try {
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm != null) {
                WifiInfo info = wm.getConnectionInfo();
                int ip = info.getIpAddress();
                if (ip != 0) {
                    return String.format("%d.%d.%d.%d",
                        (ip & 0xff), (ip >> 8 & 0xff), (ip >> 16 & 0xff), (ip >> 24 & 0xff));
                }
            }
        } catch (Exception ignored) {}
        return "";
    }

    private void installApkSession(File apkFile, String expectedPackage, String updateVersion) throws Exception {
        PackageInfo archive = getPackageManager().getPackageArchiveInfo(apkFile.getAbsolutePath(), 0);
        if (archive == null || !expectedPackage.equals(archive.packageName))
            throw new IOException("Downloaded package does not match the selected app.");
        if (updateVersion != null) {
            PackageInfo installed = getPackageManager().getPackageInfo(getPackageName(), 0);
            long next = Build.VERSION.SDK_INT >= 28 ? archive.getLongVersionCode() : archive.versionCode;
            long old = Build.VERSION.SDK_INT >= 28 ? installed.getLongVersionCode() : installed.versionCode;
            if (!updateVersion.equals(archive.versionName) || next <= old)
                throw new IOException("Downloaded APK does not match the offered upgrade.");
        }
        if (Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls()) {
            throw new IOException("Allow this app to request installs in Android Settings, then retry.");
        }
        PackageInstaller installer = getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params =
            new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(expectedPackage);
        int sessionId = installer.createSession(params);
        boolean committed = false;
        try (PackageInstaller.Session session = installer.openSession(sessionId)) {
            try (InputStream in = new FileInputStream(apkFile);
                 OutputStream out = session.openWrite("package.apk", 0, apkFile.length())) {
                byte[] buf = new byte[65536];
                int n;
                while ((n = in.read(buf)) != -1) out.write(buf, 0, n);
                session.fsync(out);
            }
            Intent callback = new Intent(this, InstallResultActivity.class);
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
            PendingIntent pi = PendingIntent.getActivity(this, sessionId, callback, flags);
            session.commit(pi.getIntentSender());
            committed = true;
        } finally {
            if (!committed) installer.abandonSession(sessionId);
        }
    }

    private File downloadToCache(String urlStr) throws Exception {
        File dir = new File(getCacheDir(), "apks");
        if (!dir.isDirectory() && !dir.mkdirs() && !dir.isDirectory()) throw new IOException("Cannot stage download.");
        File dest = File.createTempFile("mobox-", ".apk", dir);
        boolean complete = false;
        HttpURLConnection conn = null;
        try {
            conn = githubDownload(urlStr);
            try (InputStream in = conn.getInputStream(); OutputStream out = new FileOutputStream(dest)) {
                byte[] buf = new byte[65536];
                int n;
                while ((n = in.read(buf)) != -1) out.write(buf, 0, n);
            }
            complete = true;
            return dest;
        } finally {
            if (conn != null) conn.disconnect();
            if (!complete) dest.delete();
        }
    }

    // Follow only known HTTPS GitHub delivery hosts. No credentials in this path.
    private static HttpURLConnection githubDownload(String address) throws Exception {
        URL url = new URL(address);
        for (int hop = 0; hop <= 5; hop++) {
            String host = url.getHost();
            if (!"https".equals(url.getProtocol()) || url.getUserInfo() != null ||
                (url.getPort() != -1 && url.getPort() != 443) ||
                !(host.equals("github.com") || host.equals("raw.githubusercontent.com") ||
                  host.equals("release-assets.githubusercontent.com") || host.equals("objects.githubusercontent.com") ||
                  host.equals("github-releases.githubusercontent.com")))
                throw new IOException("Download left the approved HTTPS delivery hosts.");
            HttpURLConnection conn = (HttpURLConnection)url.openConnection();
            boolean handedOff = false;
            try {
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(15000); conn.setReadTimeout(60000);
                int status = conn.getResponseCode();
                if (status == 200) {handedOff = true; return conn;}
                if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                    String target = conn.getHeaderField("Location");
                    if (target == null) throw new IOException("Missing redirect destination.");
                    url = new URL(url, target);
                } else throw new IOException("Download failed (HTTP " + status + ").");
            } finally {if (!handedOff) conn.disconnect();}
        }
        throw new IOException("Too many download redirects.");
    }

    private static String readStream(InputStream in) throws Exception {
        return SafePayload.utf8(in, SafePayload.METADATA_BYTES);
    }

    private static String sha256FileHex(File file) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        try (FileInputStream fis = new FileInputStream(file)) {
            byte[] buf = new byte[65536];
            int n;
            while ((n = fis.read(buf)) != -1) md.update(buf, 0, n);
        }
        StringBuilder sb = new StringBuilder();
        for (byte b : md.digest()) sb.append(String.format("%02x", b));
        return sb.toString();
    }

    private static boolean isNewerVersion(String remote, String local) {
        if (remote == null || remote.isEmpty()) return false;
        if (local == null || local.isEmpty()) return true;
        String[] a = remote.replaceFirst("^[vV]", "").split("\\.");
        String[] b = local.replaceFirst("^[vV]", "").split("\\.");
        int len = Math.max(a.length, b.length);
        for (int i = 0; i < len; i++) {
            int av = i < a.length ? parseIntPrefix(a[i]) : 0;
            int bv = i < b.length ? parseIntPrefix(b[i]) : 0;
            if (av != bv) return av > bv;
        }
        return false;
    }

    private static int parseIntPrefix(String s) {
        StringBuilder digits = new StringBuilder();
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c >= '0' && c <= '9') digits.append(c);
            else break;
        }
        return digits.length() == 0 ? 0 : Integer.parseInt(digits.toString());
    }

    private void checkSelfUpdateAsync() {
        new Thread(() -> {
            HttpURLConnection conn = null;
            try {
                String current = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
                conn = (HttpURLConnection)new URL("https://api.github.com/repos/aghamorad/mobox/releases/latest").openConnection();
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(8000); conn.setReadTimeout(8000);
                conn.setRequestProperty("Accept", "application/vnd.github+json");
                conn.setRequestProperty("User-Agent", "MoBox-Android/" + current);
                if (conn.getResponseCode() != 200) return;
                JSONObject json = new JSONObject(readStream(conn.getInputStream()));
                if (json.optBoolean("draft") || json.optBoolean("prerelease")) return;
                UpdateRelease offer = new UpdateRelease(json.optString("tag_name", ""));
                JSONArray assets = json.optJSONArray("assets");
                if (assets == null) return;
                for (int i=0; i<assets.length(); i++) {
                    JSONObject a = assets.optJSONObject(i);
                    if (a != null) offer.add(a.optString("name"), a.optString("browser_download_url"));
                }
                if (!offer.ready() || !isNewerVersion(offer.version, current)) return;
                mainHandler.post(() -> {
                    if (isDestroyed() || isFinishing()) return;
                    pendingUpdate = offer;
                    selfUpdateText.setText("MoBox v" + offer.version + " is ready to download.");
                    selfUpdateBtn.setText("Update & Install MoBox v" + offer.version);
                    selfUpdateCard.setVisibility(View.VISIBLE);
                });
            } catch (Exception ignored) {
                // Incomplete or unavailable release information is not an install offer.
            } finally {if (conn != null) conn.disconnect();}
        }, "MoBoxUpdateCheck").start();
    }

    private void installSelfUpdateAsync() {
        final UpdateRelease offer = pendingUpdate;
        if (busy || offer == null || !offer.ready()) return;
        busy = true;
        selfUpdateBtn.setEnabled(false);
        selfUpdateText.setText("Verifying MoBox v" + offer.version + "…");
        new Thread(() -> {
            File apk = null;
            try {
                HttpURLConnection sc = githubDownload(offer.checksumUrl());
                String expected;
                try {expected = UpdateRelease.expectedHash(SafePayload.utf8(sc.getInputStream(), 128 * 1024));}
                finally {sc.disconnect();}
                apk = downloadToCache(offer.apkUrl());
                if (!expected.equalsIgnoreCase(sha256FileHex(apk)))
                    throw new IOException("Download failed SHA-256 verification.");
                installApkSession(apk, getPackageName(), offer.version);
                mainHandler.post(() -> selfUpdateText.setText("Submitted to Android. Confirm the upgrade on screen."));
            } catch (Exception e) {
                mainHandler.post(() -> {
                    selfUpdateText.setText("Update could not finish: " + e.getMessage());
                    selfUpdateBtn.setEnabled(true);
                });
            } finally {if (apk != null) apk.delete(); busy = false;}
        }, "MoBoxUpdateInstall").start();
    }
}
