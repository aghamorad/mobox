package com.morad.mobox;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothClass;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothProfile;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Classic Bluetooth discovery & pairing helper designed specifically for
 * AA-Battery Apple Magic Mouse 1 (A1296) on Android TV 9 (Mi Box 4).
 *
 * Android TV's built-in "Add accessory" screen frequently fails on legacy
 * Bluetooth 2.0 PIN "0000" devices like the Magic Mouse 1. This helper:
 *   1. Scans Classic Bluetooth (BR/EDR) via BluetoothAdapter.startDiscovery()
 *   2. Detects Apple Magic Mouse / Bluetooth mice immediately
 *   3. Calls createBond() and intercepts ACTION_PAIRING_REQUEST at high priority
 *      to supply PIN "0000" automatically
 *   4. Connects the HID_HOST profile (profile id 4) once bonded
 */
public class MagicMousePairer {
    private static final String TAG = "MoBoxMagicMouse";
    private static final int PROFILE_HID_HOST = 4;

    public interface Listener {
        void onStatus(String message);
        void onDevicesChanged(List<BluetoothDevice> found, List<BluetoothDevice> bonded);
    }

    private final Context ctx;
    private final Listener listener;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final BluetoothAdapter adapter;
    private final Map<String, BluetoothDevice> foundMap = new LinkedHashMap<>();
    private boolean registered = false;
    private boolean autoPairMagicMouse = true;
    private boolean pendingDiscoveryAfterEnable = false;
    private String pairingAddress = "";

    private final BroadcastReceiver btReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (intent == null || intent.getAction() == null) return;
            String action = intent.getAction();
            try {
                if (BluetoothAdapter.ACTION_STATE_CHANGED.equals(action)) {
                    int state = intent.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR);
                    if (state == BluetoothAdapter.STATE_ON && pendingDiscoveryAfterEnable) {
                        pendingDiscoveryAfterEnable = false;
                        beginDiscoveryInternal();
                    }
                } else if (BluetoothDevice.ACTION_FOUND.equals(action)) {
                    BluetoothDevice dev = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                    if (dev == null || dev.getAddress() == null) return;
                    String addr = dev.getAddress();
                    foundMap.put(addr, dev);
                    String name = safeName(dev);
                    Log.i(TAG, "Found BT device: " + name + " [" + addr + "]");
                    notifyDevices();

                    if (autoPairMagicMouse && isLikelyMagicMouse(dev) && pairingAddress.isEmpty()) {
                        postStatus("Found " + name + " (" + addr + ") — pairing with PIN 0000…");
                        pairDevice(dev);
                    }
                } else if (BluetoothAdapter.ACTION_DISCOVERY_STARTED.equals(action)) {
                    postStatus("Scanning Bluetooth for Apple Magic Mouse (make sure green light is blinking)…");
                } else if (BluetoothAdapter.ACTION_DISCOVERY_FINISHED.equals(action)) {
                    if (pairingAddress.isEmpty()) {
                        int n = foundMap.size();
                        postStatus(n > 0
                                ? "Scan finished (" + n + " device" + (n == 1 ? "" : "s") + " found). Select your Magic Mouse below or scan again."
                                : "No Bluetooth devices found yet. Turn your Magic Mouse off, wait 3 sec, turn it ON (blinking green), and tap Scan Again.");
                    }
                } else if (BluetoothDevice.ACTION_PAIRING_REQUEST.equals(action)) {
                    BluetoothDevice dev = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                    if (dev == null) return;
                    int variant = intent.getIntExtra(BluetoothDevice.EXTRA_PAIRING_VARIANT, -1);
                    String name = safeName(dev);
                    Log.i(TAG, "PAIRING_REQUEST from " + name + " variant=" + variant);
                    if (dev.getAddress().equals(pairingAddress) || isLikelyMagicMouse(dev)) {
                        if (variant == BluetoothDevice.PAIRING_VARIANT_PIN) {
                            byte[] pin = "0000".getBytes(StandardCharsets.UTF_8);
                            boolean ok = dev.setPin(pin);
                            Log.i(TAG, "Auto-supplied PIN 0000 for " + name + " ok=" + ok);
                            postStatus("Sent legacy PIN 0000 to " + name + "…");
                            try { abortBroadcast(); } catch (Throwable ignored) {}
                        } else if (variant == BluetoothDevice.PAIRING_VARIANT_PASSKEY_CONFIRMATION) {
                            boolean ok = dev.setPairingConfirmation(true);
                            Log.i(TAG, "Auto-confirmed pairing for " + name + " ok=" + ok);
                            postStatus("Confirmed pairing with " + name + "…");
                            try { abortBroadcast(); } catch (Throwable ignored) {}
                        }
                    }
                } else if (BluetoothDevice.ACTION_BOND_STATE_CHANGED.equals(action)) {
                    BluetoothDevice dev = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                    if (dev == null) return;
                    int state = intent.getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, BluetoothDevice.ERROR);
                    String name = safeName(dev);
                    Log.i(TAG, "BOND_STATE_CHANGED " + name + " -> " + state);
                    if (state == BluetoothDevice.BOND_BONDING) {
                        postStatus("Pairing with " + name + "…");
                    } else if (state == BluetoothDevice.BOND_BONDED) {
                        pairingAddress = "";
                        postStatus("Paired " + name + "! Connecting mouse pointer…");
                        connectHidProfile(dev);
                        notifyDevices();
                    } else if (state == BluetoothDevice.BOND_NONE) {
                        if (dev.getAddress().equals(pairingAddress)) {
                            pairingAddress = "";
                            postStatus("Pairing cancelled or timed out for " + name + ". Make sure Mac Bluetooth is OFF and mouse is blinking green, then try again.");
                        }
                        notifyDevices();
                    }
                }
            } catch (Throwable t) {
                Log.w(TAG, "BT receiver error: " + t.getMessage());
                postStatus("Bluetooth error: " + t.getMessage());
            }
        }
    };

    public MagicMousePairer(Context context, Listener listener) {
        this.ctx = context.getApplicationContext();
        this.listener = listener;
        this.adapter = BluetoothAdapter.getDefaultAdapter();
    }

    public void startScan(boolean autoPair) {
        if (adapter == null) {
            postStatus("No Bluetooth radio found on this device.");
            return;
        }
        this.autoPairMagicMouse = autoPair;
        this.pairingAddress = "";
        registerIfNeeded();
        foundMap.clear();
        notifyDevices();

        try {
            if (!adapter.isEnabled()) {
                pendingDiscoveryAfterEnable = true;
                postStatus("Turning on Bluetooth (may take a few seconds)…");
                adapter.enable();
            } else {
                pendingDiscoveryAfterEnable = false;
                beginDiscoveryInternal();
            }
        } catch (SecurityException se) {
            postStatus("Bluetooth/Location permission needed: " + se.getMessage());
        }
    }

    private void beginDiscoveryInternal() {
        try {
            if (adapter.isDiscovering()) {
                adapter.cancelDiscovery();
            }
            boolean started = adapter.startDiscovery();
            Log.i(TAG, "beginDiscoveryInternal startDiscovery() -> " + started);
            if (!started) {
                postStatus("Could not start Bluetooth scan. Try opening Android TV Accessories instead.");
            }
        } catch (Throwable t) {
            Log.w(TAG, "beginDiscoveryInternal error: " + t.getMessage());
            postStatus("Scan error: " + t.getMessage());
        }
    }

    public void pairDevice(BluetoothDevice dev) {
        if (adapter == null || dev == null) return;
        registerIfNeeded();
        try {
            if (adapter.isDiscovering()) {
                adapter.cancelDiscovery();
            }
            pairingAddress = dev.getAddress();
            if (dev.getBondState() == BluetoothDevice.BOND_BONDED) {
                postStatus(safeName(dev) + " is already paired — connecting mouse pointer…");
                connectHidProfile(dev);
                return;
            }
            boolean started = dev.createBond();
            postStatus(started
                    ? "Pairing with " + safeName(dev) + " (auto PIN 0000 ready)…"
                    : "Could not start pairing with " + safeName(dev) + ".");
        } catch (Throwable t) {
            postStatus("Pairing error: " + t.getMessage());
        }
    }

    public void connectHidProfile(final BluetoothDevice dev) {
        if (adapter == null || dev == null) return;
        try {
            adapter.getProfileProxy(ctx, new BluetoothProfile.ServiceListener() {
                @Override
                public void onServiceConnected(int profile, BluetoothProfile proxy) {
                    try {
                        Method connect = proxy.getClass().getMethod("connect", BluetoothDevice.class);
                        Object res = connect.invoke(proxy, dev);
                        Log.i(TAG, "HID_HOST connect(" + safeName(dev) + ") -> " + res);
                        postStatus("Apple Magic Mouse connected! Move the mouse on your desk to see the pointer.");
                    } catch (Throwable t) {
                        Log.w(TAG, "HID_HOST connect reflection: " + t.getMessage());
                        postStatus("Paired " + safeName(dev) + "! Click the mouse once to wake the pointer.");
                    } finally {
                        try { adapter.closeProfileProxy(profile, proxy); } catch (Throwable ignored) {}
                    }
                }

                @Override
                public void onServiceDisconnected(int profile) {}
            }, PROFILE_HID_HOST);
        } catch (Throwable t) {
            Log.w(TAG, "getProfileProxy HID_HOST failed: " + t.getMessage());
        }
    }

    public void stop() {
        try {
            if (adapter != null && adapter.isDiscovering()) {
                adapter.cancelDiscovery();
            }
        } catch (Throwable ignored) {}
        if (registered) {
            try { ctx.unregisterReceiver(btReceiver); } catch (Throwable ignored) {}
            registered = false;
        }
    }

    private void registerIfNeeded() {
        if (registered) return;
        IntentFilter f = new IntentFilter();
        f.setPriority(IntentFilter.SYSTEM_HIGH_PRIORITY);
        f.addAction(BluetoothAdapter.ACTION_STATE_CHANGED);
        f.addAction(BluetoothDevice.ACTION_FOUND);
        f.addAction(BluetoothAdapter.ACTION_DISCOVERY_STARTED);
        f.addAction(BluetoothAdapter.ACTION_DISCOVERY_FINISHED);
        f.addAction(BluetoothDevice.ACTION_PAIRING_REQUEST);
        f.addAction(BluetoothDevice.ACTION_BOND_STATE_CHANGED);
        if (Build.VERSION.SDK_INT >= 33) {
            ctx.registerReceiver(btReceiver, f, Context.RECEIVER_EXPORTED);
        } else {
            ctx.registerReceiver(btReceiver, f);
        }
        registered = true;
    }

    public List<BluetoothDevice> getBondedDevices() {
        List<BluetoothDevice> list = new ArrayList<>();
        if (adapter == null) return list;
        try {
            Set<BluetoothDevice> bonded = adapter.getBondedDevices();
            if (bonded != null) list.addAll(bonded);
        } catch (Throwable ignored) {}
        return list;
    }

    private void notifyDevices() {
        final List<BluetoothDevice> found = new ArrayList<>(foundMap.values());
        final List<BluetoothDevice> bonded = getBondedDevices();
        mainHandler.post(() -> listener.onDevicesChanged(found, bonded));
    }

    private void postStatus(final String msg) {
        mainHandler.post(() -> listener.onStatus(msg));
    }

    public static String safeName(BluetoothDevice dev) {
        if (dev == null) return "Unknown";
        try {
            String n = dev.getName();
            if (n != null && !n.trim().isEmpty()) return n.trim();
        } catch (Throwable ignored) {}
        return dev.getAddress();
    }

    public static boolean isLikelyMagicMouse(BluetoothDevice dev) {
        if (dev == null) return false;
        String name = safeName(dev).toLowerCase();
        if (name.contains("magic mouse") || (name.contains("apple") && name.contains("mouse"))) {
            return true;
        }
        try {
            BluetoothClass bc = dev.getBluetoothClass();
            if (bc != null) {
                int major = bc.getMajorDeviceClass();
                int minor = bc.getDeviceClass() & 0xFF;
                if (major == BluetoothClass.Device.Major.PERIPHERAL && (minor & 0x80) != 0) {
                    return name.contains("mouse");
                }
            }
        } catch (Throwable ignored) {}
        return false;
    }
}
