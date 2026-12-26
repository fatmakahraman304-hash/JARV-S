package com.aether.alici;

import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.PowerManager;
import android.provider.Settings;
import android.webkit.JavascriptInterface;

import org.json.JSONObject;

/**
 * What FRIDAY's brain (the same page as on every device, web/android.js) can do with
 * this phone: window.FridayAndroid in the page. Quick things answer at once with a
 * sentence; slow ones (a look at the screen, a job done on the screen) answer later
 * as an event (window.FridayAndroidEvents.emit).
 */
final class Bridge {
    private final FridayActivity act;
    private final Context ctx;
    private volatile ProjectorAgent agent;

    /*
     * addJavascriptInterface is visible in every WebView frame. Therefore the
     * secret is never returned by a JavaScript method: it is injected by
     * evaluateJavascript into the committed main-frame document only. A
     * cross-origin iframe cannot read a parent window property.
     */
    private volatile String nonce = null;
    private volatile String pageUrl = "";
    private volatile boolean trustedTop = false;

    Bridge(FridayActivity a) { act = a; ctx = a.getApplicationContext(); }

    static boolean trustedOrigin(Uri origin) {
        return origin != null
                && "https".equalsIgnoreCase(origin.getScheme())
                && ReceiverService.HOST.equalsIgnoreCase(origin.getHost())
                && (origin.getPort() == -1 || origin.getPort() == 443);
    }

    static boolean trusted(String url) {
        if (url == null) return false;
        try {
            Uri u = Uri.parse(url);
            String path = u.getPath();
            return trustedOrigin(u) && path != null && path.startsWith("/" + ReceiverService.REPO + "/");
        } catch (Exception e) {
            return false;
        }
    }

    /** Called only for a main-frame navigation; rotate the capability on every page load. */
    synchronized void pageStarted(String url) {
        pageUrl = url == null ? "" : url;
        trustedTop = trusted(pageUrl);
        if (!trustedTop) {
            nonce = null;
            return;
        }
        byte[] random = new byte[24];
        new java.security.SecureRandom().nextBytes(random);
        nonce = android.util.Base64.encodeToString(
                random, android.util.Base64.NO_WRAP | android.util.Base64.URL_SAFE);
    }

    /** Inject into WebView's main frame after commit; never callable from an iframe. */
    synchronized String pageNonceScript(String url) {
        if (!trustedTop || nonce == null || url == null || !pageUrl.equals(url)) return "";
        // nonce is URL-safe Base64 (letters, digits, '-' and '_'), so it is safe in this literal.
        return "(function(){window.__FRIDAY_ANDROID_NONCE='" + nonce
                + "';window.dispatchEvent(new Event('fridayandroidnonce'));})();";
    }

    private boolean allowed(String n) {
        String want = nonce;
        return trustedTop && want != null && n != null
                && java.security.MessageDigest.isEqual(
                        want.getBytes(java.nio.charset.StandardCharsets.UTF_8),
                        n.getBytes(java.nio.charset.StandardCharsets.UTF_8));
    }

    /** The one door: call(secret, method, [args…] as JSON). Unknown secret → refused, nothing done. */
    @JavascriptInterface public String call(String n, String method, String argsJson) {
        if (!allowed(n)) return "__refused__";
        try {
            org.json.JSONArray a = new org.json.JSONArray(argsJson == null || argsJson.isEmpty() ? "[]" : argsJson);
            switch (method == null ? "" : method) {
                case "version": return version();
                case "versionCode": return String.valueOf(versionCode());
                case "selfTest": return selfTest();
                case "info": return info();
                case "run": return run(a.optString(0));
                case "screen": screen(a.optString(0), a.optString(1)); return "";
                case "agent": return agent(a.optString(0), a.optString(1), a.optString(2));
                case "stopAgent": return stopAgent();
                case "setting": return setting(a.optString(0), a.optString(1));
                case "permissions": return permissions(a.optString(0));
                case "micState": micState(a.optBoolean(0)); return "";
                case "toBack": toBack(); return "";
                case "takeCall": return takeCall();
                case "ring": return ring(a.optString(0), a.optString(1), a.optDouble(2, 0));
                case "rings": return rings(a.optString(0));
                case "takeListen": return String.valueOf(takeListen());
                case "confirms": return "true";            // sms/reply ask on the phone itself
                default: return "__unknown__";
            }
        } catch (Exception e) {
            return "Telefonda olmadı: " + e.getMessage();
        }
    }

    /** A message to someone else leaves only after the user presses "Gönder" on the phone itself:
     *  the page (or anything that got into it) cannot press it. */
    private String confirmSend(String title, String detail, java.util.function.Supplier<String> send) {
        final java.util.concurrent.CountDownLatch done = new java.util.concurrent.CountDownLatch(1);
        final boolean[] ok = {false};
        act.toFront();                                   // the question must be seen, not hidden behind another app
        act.runOnUiThread(() -> {
            try {
                new android.app.AlertDialog.Builder(act)
                        .setTitle(title).setMessage(detail).setCancelable(true)
                        .setPositiveButton("Gönder", (d, w) -> { ok[0] = true; done.countDown(); })
                        .setNegativeButton("İptal", (d, w) -> done.countDown())
                        .setOnCancelListener(d -> done.countDown())
                        .show();
            } catch (Exception e) { done.countDown(); }
        });
        try {
            if (!done.await(90, java.util.concurrent.TimeUnit.SECONDS)) return "Onay gelmedi; mesaj gönderilmedi.";
        } catch (InterruptedException e) { return "Mesaj gönderilmedi."; }
        return ok[0] ? send.get() : "Kullanıcı iptal etti; mesaj gönderilmedi.";
    }

    public String version() {
        try { return ctx.getPackageManager().getPackageInfo(ctx.getPackageName(), 0).versionName; }
        catch (Exception e) { return ""; }
    }

    public int versionCode() {
        try { return ctx.getPackageManager().getPackageInfo(ctx.getPackageName(), 0).versionCode; }
        catch (Exception e) { return 0; }
    }

    /** The phone tries each of its own parts for the system audit — reads, never sends or rings:
     *  [{name, ok, detail}]. */
    public String selfTest() {
        org.json.JSONArray out = new org.json.JSONArray();
        java.util.function.BiConsumer<String, Object[]> add = (name, r) -> {
            try { out.put(new JSONObject().put("name", name).put("ok", (Boolean) r[0]).put("detail", String.valueOf(r[1]))); }
            catch (Exception ignored) { }
        };
        add.accept("Uygulama sürümü", new Object[]{true, version() + " (" + versionCode() + ")"});
        add.accept("Arka plan hizmeti", new Object[]{PhoneService.instance != null,
                PhoneService.instance != null ? "çalışıyor" : "kapalı — FRIDAY'i bir kez aç"});
        boolean wake = Hub.wake(ctx);
        String ws = PhoneService.wakeStatus();
        add.accept("'FRIDAY' ile uyanma", new Object[]{!wake || !(ws.contains("hata") || ws.contains("izni yok") || ws.contains("hazırlanamadı")),
                wake ? ws : "kapalı (ayardan açılır)"});
        add.accept("Mikrofon izni", new Object[]{Phone.has(ctx, Manifest.permission.RECORD_AUDIO), Phone.has(ctx, Manifest.permission.RECORD_AUDIO) ? "var" : "YOK"});
        int contacts = -1;
        if (Phone.has(ctx, Manifest.permission.READ_CONTACTS)) {
            try (android.database.Cursor c = ctx.getContentResolver().query(android.provider.ContactsContract.Contacts.CONTENT_URI,
                    new String[]{android.provider.ContactsContract.Contacts._ID}, null, null, null)) {
                contacts = c == null ? 0 : c.getCount();
            } catch (Exception e) { contacts = -2; }
        }
        add.accept("Rehber okuma", new Object[]{contacts >= 0, contacts >= 0 ? contacts + " kişi okundu" : contacts == -1 ? "izin YOK" : "okunamadı"});
        boolean call = Phone.has(ctx, Manifest.permission.CALL_PHONE), ans = Phone.has(ctx, Manifest.permission.ANSWER_PHONE_CALLS);
        add.accept("Arama yapma / cevaplama", new Object[]{call && ans, (call ? "arama var" : "arama YOK") + ", " + (ans ? "cevaplama var" : "cevaplama YOK")});
        add.accept("Gelen aramayı duyma", new Object[]{Phone.has(ctx, Manifest.permission.READ_PHONE_STATE),
                Phone.has(ctx, Manifest.permission.READ_PHONE_STATE) ? "var" : "telefon durumu izni YOK"});
        String calls = Phone.recentCalls(ctx, 1);
        add.accept("Arama geçmişi", new Object[]{!calls.startsWith("Bunun için") && !calls.startsWith("Arama geçmişi okunamadı"), calls.length() > 80 ? calls.substring(0, 80) : calls});
        add.accept("SMS izni", new Object[]{Phone.has(ctx, Manifest.permission.SEND_SMS), Phone.has(ctx, Manifest.permission.SEND_SMS) ? "var (denetim mesaj göndermez)" : "YOK"});
        boolean notif = Notifs.enabled(ctx);
        add.accept("Bildirimleri okuma", new Object[]{notif && Notifs.instance != null,
                !notif ? "bildirim erişimi KAPALI" : Notifs.instance == null ? "erişim açık ama hizmet bağlı değil" : "bağlı"});
        RemoteAccessibility a = RemoteAccessibility.instance;
        String text = a == null ? "" : a.screenText(300);
        add.accept("Ekranı okuma / dokunma", new Object[]{a != null && !text.isEmpty(),
                a == null ? "erişilebilirlik KAPALI" : text.isEmpty() ? "ekran okunamadı (kilitli olabilir)" : "okundu: " + text.split("\n")[0]});
        boolean shot = false;
        if (a != null && Build.VERSION.SDK_INT >= 30) shot = a.screenshotJpeg() != null;
        add.accept("Ekran görüntüsü", new Object[]{shot, Build.VERSION.SDK_INT < 30 ? "Android 11 gerekir" : a == null ? "erişilebilirlik KAPALI" : shot ? "alındı" : "alınamadı (ekran kilitli olabilir)"});
        add.accept("Arka planda kalma (pil)", new Object[]{batteryFree(), batteryFree() ? "pil kısıtlaması yok" : "pil kısıtlaması VAR — Android kapatabilir"});
        boolean full = true;
        if (Build.VERSION.SDK_INT >= 34) {
            try { full = ctx.getSystemService(android.app.NotificationManager.class).canUseFullScreenIntent(); } catch (Exception ignored) { }
        }
        add.accept("'FRIDAY arıyor' tam ekran", new Object[]{full, full ? "izinli (" + Ring.saved(ctx).length() + " kurulu arama)"
                : "tam ekran bildirim izni KAPALI — Ayarlar → Uygulamalar → FRIDAY Alıcı → Tam ekran bildirimler"});
        add.accept("Türkçe sesli okuma", new Object[]{Announcer.get(ctx).turkishReady(),
                Announcer.get(ctx).turkishReady() ? "var" : "Türkçe ses motoru yok — Ayarlar → Metin okuma → Google, Türkçe"});
        boolean sr = android.speech.SpeechRecognizer.isRecognitionAvailable(ctx);
        add.accept("Konuşma tanıma (arama cevabı)", new Object[]{sr, sr ? "var" : "yok — Google uygulamasını güncelle"});
        return out.toString();
    }

    /** Which permissions and settings are on, for the brain's "telefon durumu" and the setup screen. */
    public String info() {
        try {
            JSONObject p = new JSONObject()
                    .put("mic", Phone.has(ctx, Manifest.permission.RECORD_AUDIO))
                    .put("call", Phone.has(ctx, Manifest.permission.CALL_PHONE))
                    .put("answer", Phone.has(ctx, Manifest.permission.ANSWER_PHONE_CALLS))
                    .put("phone_state", Phone.has(ctx, Manifest.permission.READ_PHONE_STATE))
                    .put("contacts", Phone.has(ctx, Manifest.permission.READ_CONTACTS))
                    .put("call_log", Phone.has(ctx, Manifest.permission.READ_CALL_LOG))
                    .put("sms", Phone.has(ctx, Manifest.permission.SEND_SMS))
                    .put("notifications", Notifs.enabled(ctx))
                    .put("accessibility", RemoteAccessibility.instance != null)
                    .put("battery", batteryFree());
            JSONObject s = new JSONObject().put("wake", Hub.wake(ctx)).put("calls", Hub.announceCalls(ctx))
                    .put("messages", Hub.readMessages(ctx)).put("call_reply", Hub.callReply(ctx));
            return new JSONObject().put("version", version()).put("phone", DeviceOps.isPhone(ctx))
                    .put("android", Build.VERSION.RELEASE).put("model", Build.MANUFACTURER + " " + Build.MODEL)
                    .put("perms", p).put("settings", s).put("wake_status", PhoneService.wakeStatus())
                    .put("agent", agent == null ? "" : agent.status).toString();
        } catch (Exception e) { return "{}"; }
    }

    private boolean batteryFree() {
        try {
            PowerManager pm = (PowerManager) ctx.getSystemService(Context.POWER_SERVICE);
            return pm.isIgnoringBatteryOptimizations(ctx.getPackageName());
        } catch (Exception e) { return false; }
    }

    /** One quick thing: {"op": call|answer|reject|sms|reply|notifications|calls|app|url|search|key|type|screen_text, …}. */
    public String run(String json) {
        try {
            JSONObject c = new JSONObject(json);
            String op = c.optString("op");
            DeviceOps ops = new DeviceOps(ctx);
            switch (op) {
                case "call": return Phone.call(ctx, c.optString("who"));
                case "answer": return Phone.answer(ctx);
                case "reject": return Phone.reject(ctx, c.optString("number"), c.optBoolean("message") ? Hub.callReply(ctx) : c.optString("text"));
                case "sms": {
                    String who = c.optString("who"), text = c.optString("text");
                    return confirmSend("SMS gönderilsin mi?", who + "\n\n" + text, () -> Phone.sms(ctx, who, text));
                }
                case "reply": {
                    String who = c.optString("who"), app = c.optString("app"), text = c.optString("text");
                    return confirmSend("Mesaj gönderilsin mi?", who + (app.isEmpty() ? "" : " (" + app + ")") + "\n\n" + text,
                            () -> Notifs.reply(ctx, who, app, text));
                }
                case "notifications": return Notifs.list(ctx, c.optString("app"), c.optInt("limit", 10));
                case "calls": return Phone.recentCalls(ctx, c.optInt("limit", 8));
                case "app": act.toBack(); return ops.openApp(c.optString("app"));
                case "url": act.toBack(); return ops.openUrl(c.optString("url"));
                case "search": act.toBack(); return ops.search(c.optString("query"), c.optString("where", "youtube"));
                case "key": return ops.key(c.optString("key"));
                case "type": {
                    RemoteAccessibility a = RemoteAccessibility.instance;
                    return a == null ? ops.needA11y() : a.type(c.optString("text"), c.optBoolean("enter", false));
                }
                case "screen_text": {
                    RemoteAccessibility a = RemoteAccessibility.instance;
                    if (a == null) return ops.needA11y();
                    if (Hub.uiVisible && System.currentTimeMillis() - Hub.lastShotAt < 180000) return Hub.lastShotText;
                    return a.screenText(4000);
                }
                default: return "Bilinmeyen telefon işi: " + op;
            }
        } catch (Exception e) {
            return "Telefonda olmadı: " + e.getMessage();
        }
    }

    /** A picture of the screen the user means (the one under FRIDAY), sent back as an event. */
    public void screen(String question, String id) {
        new Thread(() -> {
            JSONObject ev = Hub.event("screen");
            try {
                ev.put("id", id).put("question", question);
                RemoteAccessibility a = RemoteAccessibility.instance;
                if (a == null) { ev.put("error", new DeviceOps(ctx).needA11y()); Hub.emit(ev); return; }
                if (Build.VERSION.SDK_INT < 30) { ev.put("error", "Ekran görüntüsü Android 11 ve üstünde alınabiliyor."); Hub.emit(ev); return; }
                String shot, text;
                if (Hub.uiVisible && Hub.lastShot != null && System.currentTimeMillis() - Hub.lastShotAt < 180000) {
                    shot = Hub.lastShot; text = Hub.lastShotText;
                } else if (Hub.uiVisible) {                 // FRIDAY covers it: step aside for a moment
                    act.toBack();
                    Thread.sleep(900);
                    shot = a.screenshotJpeg(); text = a.screenText(3000);
                    act.toFront();
                } else {
                    shot = a.screenshotJpeg(); text = a.screenText(3000);
                }
                if (shot == null) { ev.put("error", "Ekran görüntüsü alınamadı (ekran kilitli olabilir)."); Hub.emit(ev); return; }
                ev.put("data", shot).put("text", text);
            } catch (Exception e) {
                try { ev.put("error", "Ekrana bakılamadı: " + e.getMessage()); } catch (Exception ignored) { }
            }
            Hub.emit(ev);
        }, "friday-screen").start();
    }

    /** "telefonda YouTube'u aç ve X'i oynat": FRIDAY uses the phone's screen herself. */
    public String agent(String goal, String key, String model) {
        if (goal == null || goal.trim().isEmpty()) return "Ne yapayım?";
        DeviceOps ops = new DeviceOps(ctx);
        if (RemoteAccessibility.instance == null) return ops.needA11y();
        if (Build.VERSION.SDK_INT < 30) return "Telefonu kendim kullanmam için Android 11 gerekiyor.";
        if (agent != null) return "Telefonda zaten bir iş yapıyorum; önce 'dur' de.";
        ProjectorAgent.preferModel(model);
        ProjectorAgent a = new ProjectorAgent(goal.trim(), key, ops.agentOps(), text -> {
            agent = null;
            try {
                if (!Hub.emit(Hub.event("agent_done").put("goal", goal).put("text", text)))
                    Announcer.get(ctx).say(text, null);
            } catch (Exception ignored) { }
        }, true);
        a.onStep = (n, thought) -> {
            try { Hub.emit(Hub.event("agent_step").put("n", n).put("thought", thought)); } catch (Exception ignored) { }
        };
        agent = a;
        act.toBack();
        new Thread(() -> {
            try { Thread.sleep(700); } catch (InterruptedException ignored) { }
            a.run();
        }, "friday-phone-agent").start();
        return "Telefonda başladım: ekrana bakıp kendim dokunuyorum. Bitince söyleyeceğim; durdurmak için 'dur' de.";
    }

    public String stopAgent() {
        ProjectorAgent a = agent;
        if (a == null) return "Telefonda süren bir iş yok.";
        a.stop();
        return "Durduruyorum.";
    }

    /** wake | calls | messages: "true"/"false"; call_reply: the busy message. */
    public String setting(String name, String value) {
        android.content.SharedPreferences.Editor e = Hub.prefs(ctx).edit();
        switch (name) {
            case "wake": case "calls": case "messages":
                e.putBoolean(name, "true".equals(value)).apply();
                PhoneService.refresh(ctx);
                return "Tamam.";
            case "call_reply":
                if (value == null || value.trim().isEmpty()) return "Mesaj boş olamaz.";
                e.putString(name, value.trim()).apply();
                return "Meşgul mesajı: " + value.trim();
            default: return "Bilinmeyen ayar.";
        }
    }

    /** basic (runtime permissions) | notifications | accessibility | battery | restricted (app info). */
    public String permissions(String which) {
        try {
            switch (which == null ? "basic" : which) {
                case "notifications":
                    act.openSettings(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS));
                    return "Bildirim erişimi ekranını açtım: FRIDAY Alıcı'yı aç.";
                case "accessibility":
                    act.openSettings(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
                    return "Erişilebilirlik ekranını açtım: Yüklü uygulamalar → FRIDAY Alıcı'yı aç.";
                case "battery":
                    act.openSettings(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + ctx.getPackageName())));
                    return "Pil kısıtlamasını kaldırma sorusu açıldı: İzin ver'e dokun.";
                case "restricted":
                    act.openSettings(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + ctx.getPackageName())));
                    return "Uygulama bilgisi açıldı: sağ üstteki ⋮ → 'Kısıtlı ayarlara izin ver'.";
                default:
                    act.askRuntime();
                    return "İzinleri soruyorum: mikrofon, telefon, rehber, arama geçmişi ve SMS.";
            }
        } catch (Exception e) { return "Ayar ekranı açılamadı: " + e.getMessage(); }
    }

    /** The page's microphone is open (listening or talking): the wake word steps aside. */
    public void micState(boolean on) { Hub.webMic = on; }

    public void toBack() { act.toBack(); }

    /** The answered "FRIDAY arıyor" ({reason, text}) once, or "". */
    public String takeCall() {
        String c = Hub.answeredCall;
        Hub.answeredCall = null;
        return c == null ? "" : c;
    }

    /** "FRIDAY arıyor" now (seconds = 0) or later; action list | cancel. */
    public String ring(String reason, String text, double atMillis) {
        if (atMillis > System.currentTimeMillis() + 2000) return Ring.scheduleAt(ctx, reason, text, (long) atMillis);
        return Ring.ring(ctx, reason, text);
    }

    public String rings(String action) {
        return "cancel".equals(action) ? Ring.cancelAll(ctx) : Ring.list(ctx);
    }

    /** true once after "FRIDAY" was heard: the page then opens its microphone. */
    public boolean takeListen() {
        boolean p = Hub.listenPending;
        Hub.listenPending = false;
        return p;
    }
}
