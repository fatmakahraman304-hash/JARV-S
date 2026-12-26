package com.aether.alici;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Message;
import android.view.WindowManager;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * FRIDAY on the phone: the same FRIDAY page as on the laptop's phone link, tablet and TV
 * (one brain: same memory, conversation, tasks), inside this app so she can also call,
 * read and answer messages, see the screen and use the phone herself (Bridge).
 *
 * The page keeps running when another app comes to the front — her job and her voice go
 * on — because PhoneService keeps the app alive and the page is never paused here.
 */
public class FridayActivity extends Activity {
    static final String LISTEN = "friday_listen";
    static final String CALL_REASON = "friday_call_reason", CALL_TEXT = "friday_call_text";
    static volatile FridayActivity instance;
    private WebView web;
    private Bridge bridge;
    private ValueCallback<Uri[]> picking;
    private PermissionRequest pendingWebPermission;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        CrashGuard.install(this);
        instance = this;
        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        // The app is HTTPS-only: local file/content URLs and mixed content are not needed.
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setAllowFileAccessFromFileURLs(false);
        s.setAllowUniversalAccessFromFileURLs(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        if (Build.VERSION.SDK_INT >= 26) s.setSafeBrowsingEnabled(true);
        s.setSupportMultipleWindows(true);
        s.setJavaScriptCanOpenWindowsAutomatically(true);
        bridge = new Bridge(this);
        s.setUserAgentString(s.getUserAgentString() + " FridayAndroid/" + bridge.version());
        // Every frame sees this object; Bridge.call() refuses anyone without the top page's secret.
        web.addJavascriptInterface(bridge, "FridayAndroidNative");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return r.isForMainFrame() ? outside(r.getUrl()) : false;
            }
            @Override public void onPageStarted(WebView v, String url, android.graphics.Bitmap icon) {
                bridge.pageStarted(url);
                super.onPageStarted(v, url, icon);
            }

            @Override public void onPageCommitVisible(WebView v, String url) {
                super.onPageCommitVisible(v, url);
                String script = bridge.pageNonceScript(url);
                if (!script.isEmpty()) v.evaluateJavascript(script, null);
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest r) { runOnUiThread(() -> webPermission(r)); }

            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (picking != null) picking.onReceiveValue(null);
                picking = cb;
                try { startActivityForResult(p.createIntent(), 7); }
                catch (Exception e) { picking = null; return false; }
                return true;
            }

            /** window.open: a link to elsewhere opens in its own app (YouTube, Chrome, Maps…). */
            @Override public boolean onCreateWindow(WebView v, boolean dialog, boolean gesture, Message msg) {
                WebView tmp = new WebView(FridayActivity.this);
                tmp.setWebViewClient(new WebViewClient() {
                    @Override public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest r) {
                        open(r.getUrl());
                        w.destroy();
                        return true;
                    }
                });
                ((WebView.WebViewTransport) msg.obj).setWebView(tmp);
                msg.sendToTarget();
                return true;
            }
        });
        Hub.sink = this::send;
        setContentView(web);
        web.loadUrl(ReceiverService.WEB + "?app=android");
        PhoneService.start(this);
        lockScreen(getIntent());
        if (b == null && !Hub.prefs(this).getBoolean("asked", false)) {
            Hub.prefs(this).edit().putBoolean("asked", true).apply();
            askRuntime();
        }
    }

    private boolean outside(Uri u) {
        String url = u.toString();
        if (url.startsWith(ReceiverService.WEB)) return false;
        // Only FRIDAY's own pages stay in here; anything else (an API host, a data: page) opens
        // outside, away from the phone bridge.
        if (url.equals("about:blank") || url.startsWith("blob:https://" + ReceiverService.HOST + "/")) return false;
        open(u);
        return true;
    }

    private void open(Uri u) {
        try {
            Intent i = "intent".equals(u.getScheme()) ? Intent.parseUri(u.toString(), Intent.URI_INTENT_SCHEME)
                    : new Intent(Intent.ACTION_VIEW, u);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
        } catch (Exception ignored) { }
    }

    /** The page's microphone / camera: allowed when Android has allowed them to the app. */
    private void webPermission(PermissionRequest r) {
        // A permission already granted to the app must not silently become permission
        // for an arbitrary cross-origin iframe embedded by the page.
        if (!Bridge.trustedOrigin(r.getOrigin())) {
            r.deny();
            return;
        }
        List<String> need = new ArrayList<>();
        for (String res : r.getResources()) {
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res)) {
                if (!Phone.has(this, Manifest.permission.RECORD_AUDIO)) need.add(Manifest.permission.RECORD_AUDIO);
            } else if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(res)) {
                if (!Phone.has(this, Manifest.permission.CAMERA)) need.add(Manifest.permission.CAMERA);
            } else {
                r.deny();
                return;
            }
        }
        if (need.isEmpty()) { r.grant(r.getResources()); return; }
        pendingWebPermission = r;
        requestPermissions(need.toArray(new String[0]), 9);
    }

    void askRuntime() {
        runOnUiThread(() -> {
            List<String> want = new ArrayList<>();
            String[] all = {Manifest.permission.RECORD_AUDIO, Manifest.permission.CALL_PHONE, Manifest.permission.READ_PHONE_STATE,
                    Manifest.permission.READ_CONTACTS, Manifest.permission.READ_CALL_LOG, Manifest.permission.SEND_SMS,
                    Manifest.permission.CAMERA};
            for (String p : all) if (!Phone.has(this, p)) want.add(p);
            if (Build.VERSION.SDK_INT >= 26 && !Phone.has(this, Manifest.permission.ANSWER_PHONE_CALLS))
                want.add(Manifest.permission.ANSWER_PHONE_CALLS);
            if (Build.VERSION.SDK_INT >= 33 && !Phone.has(this, "android.permission.POST_NOTIFICATIONS"))
                want.add("android.permission.POST_NOTIFICATIONS");
            if (!want.isEmpty()) requestPermissions(want.toArray(new String[0]), 8);
        });
    }

    @Override public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        super.onRequestPermissionsResult(code, perms, results);
        if (code == 9 && pendingWebPermission != null) {
            PermissionRequest r = pendingWebPermission;
            pendingWebPermission = null;
            List<String> ok = new ArrayList<>();
            for (String res : r.getResources()) {
                if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res) && Phone.has(this, Manifest.permission.RECORD_AUDIO)) ok.add(res);
                if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(res) && Phone.has(this, Manifest.permission.CAMERA)) ok.add(res);
            }
            if (ok.isEmpty()) r.deny(); else r.grant(ok.toArray(new String[0]));
        }
        PhoneService.refresh(this);
        send(Hub.event("permissions"));
    }

    void openSettings(Intent i) {
        runOnUiThread(() -> {
            try { startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); }
            catch (Exception e) {
                startActivity(new Intent(android.provider.Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            }
        });
    }

    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code == 7 && picking != null) {
            picking.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            picking = null;
        }
    }

    /** Called "FRIDAY" (or Konuş): show over the lock screen and open the page's microphone. */
    private void lockScreen(Intent i) {
        if (i == null) return;
        // CI only (debuggable builds): ring the call screen so the emulator test can see it
        String test = i.getStringExtra("friday_ring_test");
        if (test != null && (getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            i.removeExtra("friday_ring_test");
            Ring.ring(this, test, "");
        }
        String reason = i.getStringExtra(CALL_REASON);
        if (reason != null) {                         // the user answered "FRIDAY arıyor"
            try {
                Hub.answeredCall = new JSONObject().put("reason", reason)
                        .put("text", i.getStringExtra(CALL_TEXT) == null ? "" : i.getStringExtra(CALL_TEXT)).toString();
            } catch (Exception ignored) { }
            i.removeExtra(CALL_REASON);
            send(Hub.event("ring_answered"));
        }
        if (!i.getBooleanExtra(LISTEN, false)) return;
        if (Build.VERSION.SDK_INT >= 27) { setShowWhenLocked(true); setTurnScreenOn(true); }
        else getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON);
        i.removeExtra(LISTEN);
        Hub.listenPending = true;                     // a page still loading asks for it (Bridge.takeListen)
        send(Hub.event("listen"));
    }

    @Override protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        lockScreen(i);
    }

    /** One event to the page; false when the page cannot take it. */
    boolean send(JSONObject ev) {
        WebView w = web;
        if (w == null || isFinishing()) return false;
        String js = "window.FridayAndroidEvents&&window.FridayAndroidEvents.emit(" + ev.toString() + ")";
        runOnUiThread(() -> { try { w.evaluateJavascript(js, null); } catch (Exception ignored) { } });
        return true;
    }

    void toBack() { runOnUiThread(() -> moveTaskToBack(true)); }

    void toFront() {
        startActivity(new Intent(this, FridayActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT));
    }

    @Override protected void onResume() {
        super.onResume();
        Hub.uiVisible = true;
        send(Hub.event("visible"));
    }

    /** The page is NOT paused here: her answer and her job go on behind another app. */
    @Override protected void onPause() {
        super.onPause();
        Hub.uiVisible = false;
        if (Build.VERSION.SDK_INT >= 27) setShowWhenLocked(false);
    }

    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else moveTaskToBack(true);
    }

    @Override protected void onDestroy() {
        if (Hub.sink != null && instance == this) Hub.sink = null;
        if (instance == this) instance = null;
        Hub.uiVisible = false;
        if (web != null) { web.destroy(); web = null; }
        super.onDestroy();
    }
}
