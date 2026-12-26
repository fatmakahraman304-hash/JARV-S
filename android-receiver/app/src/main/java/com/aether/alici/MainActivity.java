package com.aether.alici;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.Context;
import android.content.ComponentName;
import android.database.Cursor;
import android.os.Environment;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.view.accessibility.AccessibilityManager;
import java.util.List;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.widget.Button;
import android.widget.EditText;
import android.widget.Toast;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.ImageView;

import org.json.JSONObject;

/**
 * One screen, easy with a TV remote: status, the setup (one tap from the
 * FRIDAY page on this device, or a pasted setup link), and a button to the
 * accessibility settings.
 */
public class MainActivity extends Activity {
    private TextView status;
    private LocalPairing pairing;
    private long updateDownloadId = -1;
    private boolean updateInstallLaunched = false;
    private static final String APK_URL = ReceiverService.DOWNLOADS + "friday-alici.apk";
    private final Handler ui = new Handler(Looper.getMainLooper());
    // Keep exactly one status refresh loop. Do not cancel the APK updater's
    // separate checkUpdateDownload callback (regression in older versions).
    private final Runnable refreshTask = this::refresh;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        CrashGuard.install(this);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(24), dp(28), dp(24), dp(28));
        root.setBackground(new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{Color.rgb(8, 36, 52), Color.rgb(2, 7, 13)}));

        TextView title = new TextView(this);
        try { title.setText("FRIDAY ALICI · v" + getPackageManager().getPackageInfo(getPackageName(), 0).versionName); }
        catch (Exception ignored) { title.setText("FRIDAY ALICI"); }
        title.setTextColor(Color.rgb(127, 227, 255));
        title.setLetterSpacing(.12f);
        title.setPadding(0, 0, 0, dp(12));
        title.setTextSize(getResources().getConfiguration().smallestScreenWidthDp >= 600 ? 36 : 28);
        root.addView(title);

        status = new TextView(this);
        status.setTextColor(Color.WHITE);
        status.setTextSize(16);
        status.setPadding(dp(18), dp(16), dp(18), dp(16));
        GradientDrawable statusCard = new GradientDrawable();
        statusCard.setColor(Color.rgb(6, 26, 38));
        statusCard.setCornerRadius(dp(18));
        statusCard.setStroke(dp(1), Color.rgb(24, 98, 128));
        status.setBackground(statusCard);
        TextView subtitle = new TextView(this);
        subtitle.setText("CİHAZ BAĞLANTISI  /  GÜVENLİ KUMANDA");
        subtitle.setTextColor(Color.rgb(127, 166, 189));
        subtitle.setTextSize(12);
        subtitle.setPadding(0, 0, 0, dp(20));
        root.addView(subtitle);
        root.addView(status);

        Button a11y = button("1) Erişilebilirlik iznini aç (kumanda tuşları, yazı, ekran görüntüsü)");
        a11y.setOnClickListener(v -> openAccessibility());
        root.addView(a11y);

        Button appSettings = button("İzin tekrar kapanıyorsa: FRIDAY uygulama kısıtlamaları");
        appSettings.setOnClickListener(v -> startActivity(
                new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.parse("package:" + getPackageName()))));
        root.addView(appSettings);

        // Projector ROMs often hide the "tap Build 7 times" switch; the developer screen
        // itself still opens when launched directly. There: USB / network debugging on.
        Button dev = button("Geliştirici ayarlarını aç (laptop izni için: USB / ağ hata ayıklama)");
        dev.setOnClickListener(v -> openDeveloper());
        root.addView(dev);

        final EditText link = new EditText(this);
        link.setHint("2) Kurulum bağlantısını buraya yapıştır (…#s=…)");
        link.setTextColor(Color.WHITE);
        link.setHintTextColor(Color.GRAY);
        root.addView(link);

        Button save = button("Kaydet ve başlat");
        save.setOnClickListener(v -> setup(link.getText().toString()));
        root.addView(save);

        Button qrButton = button("2) iPhone ile QR kodla bağla (aynı Wi-Fi)");
        root.addView(qrButton);
        qrButton.setOnClickListener(v -> {
            if (pairing != null) pairing.close();
            pairing = new LocalPairing(this::setup);
            try {
                String url = pairing.start(this);
                // A compact dialog keeps the QR visible even on low-resolution projectors.
                LinearLayout panel = new LinearLayout(this);
                panel.setOrientation(LinearLayout.VERTICAL);
                panel.setPadding(12, 8, 12, 8);
                int width = getResources().getDisplayMetrics().widthPixels;
                int height = getResources().getDisplayMetrics().heightPixels;
                int side = Math.max(160, Math.min(340, Math.min(width - 110, height - 150)));
                ImageView image = new ImageView(this);
                image.setImageBitmap(LocalPairing.qr(url));
                image.setScaleType(ImageView.ScaleType.FIT_CENTER);
                panel.addView(image, new LinearLayout.LayoutParams(side, side));
                TextView hint = new TextView(this);
                hint.setTextColor(Color.WHITE);
                hint.setTextSize(15);
                hint.setText("iPhone kamerasıyla QR kodu okut. Açılan sayfaya FRIDAY kurulum bağlantısını yapıştır.");
                panel.addView(hint);
                new AlertDialog.Builder(this)
                        .setTitle("iPhone ile bağla")
                        .setView(panel)
                        .setNegativeButton("Kapat", (dialog, which) -> pairing.close())
                        .show();
            } catch (Exception ex) {
                status.setText("QR eşleştirme açılamadı: " + ex.getMessage());
            }
        });

        Button lan = button("Wi-Fi kumanda bağlantısını göster");
        // A QR instead of a long address: the iPhone camera opens it, the page hands the
        // link to FRIDAY, and from then on commands travel the encrypted HTTPS relay
        // (no GitHub, so its hourly limit no longer matters).
        lan.setOnClickListener(v -> {
            String addr = ReceiverService.lanAddress == null ? "" : ReceiverService.lanAddress;
            if (!addr.startsWith("http")) {
                new AlertDialog.Builder(this).setTitle("Wi-Fi kumanda").setMessage(addr).setPositiveButton("Tamam", null).show();
                return;
            }
            try {
                int width = getResources().getDisplayMetrics().widthPixels;
                int height = getResources().getDisplayMetrics().heightPixels;
                int side = Math.max(160, Math.min(340, Math.min(width - 110, height - 150)));
                LinearLayout panel = new LinearLayout(this);
                panel.setOrientation(LinearLayout.VERTICAL);
                panel.setPadding(12, 8, 12, 8);
                ImageView image = new ImageView(this);
                image.setImageBitmap(LocalPairing.qr(addr));
                image.setScaleType(ImageView.ScaleType.FIT_CENTER);
                panel.addView(image, new LinearLayout.LayoutParams(side, side));
                TextView hint = new TextView(this);
                hint.setTextColor(Color.WHITE);
                hint.setTextSize(15);
                hint.setText("iPhone kamerasıyla okut, açılan sayfada FRIDAY'a geç. Bir kez yeterli.");
                panel.addView(hint);
                new AlertDialog.Builder(this).setTitle("Telefonu kumanda olarak bağla").setView(panel)
                        .setPositiveButton("Tamam", null).show();
            } catch (Exception ex) {
                status.setText("QR açılamadı: " + ex.getMessage());
            }
        });
        root.addView(lan);

        Button home = button("FRIDAY ana ekranını kullan (projeksiyonun ana ekranı olur)");
        home.setOnClickListener(v -> {
            try { HomeActivity.offerAsHome(this); }
            catch (Exception e) { startActivity(new Intent(this, HomeActivity.class)); }
        });
        root.addView(home);

        Button web = button("Projeksiyonda FRIDAY'ı aç");
        web.setOnClickListener(v -> startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(ReceiverService.WEB))));
        root.addView(web);

        Button update = button("↻ FRIDAY Alıcı'yı güncelle");
        update.setOnClickListener(v -> downloadUpdate());
        root.addView(update);
        updateButton = update;

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(root);
        setContentView(scroll);
        handle(getIntent());
        a11y.requestFocus();
    }

    @Override protected void onDestroy() {
        if (pairing != null) pairing.close();
        super.onDestroy();
    }

    /** Downloads the published APK and asks Android to install it over this app.
     * Android's package installer requires explicit user confirmation.
     */
    private void downloadUpdate() {
        if (updateDownloadId != -1) {
            new AlertDialog.Builder(this).setMessage("Güncelleme zaten indiriliyor.")
                    .setPositiveButton("Tamam", null).show();
            return;
        }
        try {
            DownloadManager manager = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
            DownloadManager.Request request = new DownloadManager.Request(Uri.parse(APK_URL))
                    .setTitle("FRIDAY Alıcı güncellemesi")
                    .setDescription("Yeni sürüm indiriliyor")
                    .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                    .setDestinationInExternalFilesDir(this, Environment.DIRECTORY_DOWNLOADS, "friday-receiver-update.apk");
            updateDownloadId = manager.enqueue(request);
            updateInstallLaunched = false;
            new AlertDialog.Builder(this).setMessage("Güncelleme indiriliyor. İndirme bitince Android kurulum onayı açılacak.")
                    .setPositiveButton("Tamam", null).show();
            ui.postDelayed(this::checkUpdateDownload, 1200);
        } catch (Exception e) {
            updateDownloadId = -1;
            new AlertDialog.Builder(this).setMessage("İndirme başlatılamadı: " + e.getMessage())
                    .setPositiveButton("Tamam", null).show();
        }
    }

    private void checkUpdateDownload() {
        if (updateDownloadId == -1 || isFinishing() || updateInstallLaunched) return;
        DownloadManager manager = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
        try (Cursor cursor = manager.query(new DownloadManager.Query().setFilterById(updateDownloadId))) {
            if (cursor == null || !cursor.moveToFirst()) {
                updateDownloadId = -1;
                return;
            }
            int state = cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
            if (state == DownloadManager.STATUS_SUCCESSFUL) {
                Uri apk = manager.getUriForDownloadedFile(updateDownloadId);
                updateDownloadId = -1;
                if (apk == null) throw new IllegalStateException("İndirilen APK bulunamadı");
                updateInstallLaunched = true;
                Intent install = new Intent(Intent.ACTION_VIEW)
                        .setDataAndType(apk, "application/vnd.android.package-archive")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(install);
                return;
            }
            if (state == DownloadManager.STATUS_FAILED) {
                int reason = cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_REASON));
                updateDownloadId = -1;
                new AlertDialog.Builder(this).setMessage("Güncelleme indirilemedi (kod " + reason + "). İnternet bağlantısını kontrol et.")
                        .setPositiveButton("Tamam", null).show();
                return;
            }
        } catch (Exception e) {
            updateDownloadId = -1;
            new AlertDialog.Builder(this).setMessage("Güncelleme kurulumu açılamadı: " + e.getMessage())
                    .setPositiveButton("Tamam", null).show();
            return;
        }
        ui.postDelayed(this::checkUpdateDownload, 1200);
    }

    private Button button(String text) {
        Button bt = new Button(this);
        bt.setText(text);
        bt.setAllCaps(false);
        bt.setTextSize(getResources().getConfiguration().smallestScreenWidthDp >= 600 ? 20 : 16);
        bt.setTextColor(Color.rgb(230, 247, 255));
        bt.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        bt.setMinHeight(dp(56));
        bt.setPadding(dp(18), dp(12), dp(18), dp(12));
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_focused}, buttonSurface(true));
        states.addState(new int[]{android.R.attr.state_pressed}, buttonSurface(true));
        states.addState(new int[]{}, buttonSurface(false));
        bt.setBackground(states);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        params.topMargin = dp(12);
        bt.setLayoutParams(params);
        return bt;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable buttonSurface(boolean focused) {
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(14));
        shape.setColor(focused ? Color.rgb(14, 66, 90) : Color.rgb(7, 28, 41));
        shape.setStroke(dp(focused ? 2 : 1), focused ? Color.rgb(127, 227, 255) : Color.rgb(24, 98, 128));
        return shape;
    }

    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); handle(i); }
    private Button updateButton;

    /** Is a newer Alıcı published? Then the update button says so (one press updates). */
    private void checkForUpdate() {
        new Thread(() -> {
            try {
                java.net.HttpURLConnection c = (java.net.HttpURLConnection) new java.net.URL(
                        ReceiverService.DOWNLOADS + "alici-version.txt").openConnection();
                c.setConnectTimeout(10000); c.setReadTimeout(10000);
                c.setInstanceFollowRedirects(true);
                if (c.getResponseCode() != 200) return;
                java.io.BufferedReader r = new java.io.BufferedReader(new java.io.InputStreamReader(c.getInputStream()));
                int latest = Integer.parseInt(r.readLine().trim());
                long mine = getPackageManager().getPackageInfo(getPackageName(), 0).versionCode;
                if (latest > mine && updateButton != null) {
                    ui.post(() -> {
                        updateButton.setText("⬆ Yeni FRIDAY Alıcı hazır — güncellemek için bas");
                        updateButton.setTextColor(Color.rgb(255, 179, 65));
                    });
                }
            } catch (Exception ignored) { }
        }, "alici-update-check").start();
    }

    @Override protected void onResume() {
        super.onResume();
        checkForUpdate();
        SelfHeal.ensure(this);
        ui.removeCallbacks(refreshTask);
        refresh();
    }
    @Override protected void onPause() {
        ui.removeCallbacks(refreshTask);
        super.onPause();
    }

    private void handle(Intent i) {
        Uri u = i == null ? null : i.getData();
        if (u != null && "aetheralici".equals(u.getScheme())) setup(u.toString());
        else ReceiverService.start(this);
    }

    private void setup(String text) {
        JSONObject j = Gist.parseSetup(text);
        if (j == null) { status.setText("Bu bir FRIDAY kurulum bağlantısı değil."); return; }

        String gist = j.optString("i");
        String current = ReceiverService.prefs(this).getString("gist", "");
        String message = "Bu cihazı aşağıdaki GitHub Gist'ine bağlamak üzeresin:\n\n"
                + gist
                + "\n\nBu Gist'e erişimi olan kişi Alıcı'ya uzaktan komut gönderebilir. "
                + "Yalnızca kendi FRIDAY kurulumundan oluşturduğun bağlantıyı onayla.";
        if (!current.isEmpty() && !current.equals(gist)) {
            message += "\n\nMevcut cihaz bağlantın değiştirilecek.";
        }
        new AlertDialog.Builder(this)
                .setTitle("FRIDAY Alıcı bağlantısını onayla")
                .setMessage(message)
                .setNegativeButton("İptal", (dialog, which) ->
                        status.setText("Eşleştirme iptal edildi. Mevcut bağlantı değişmedi."))
                .setPositiveButton("Bağlan", (dialog, which) -> applySetup(j))
                .setCancelable(true)
                .show();
    }

    private void applySetup(JSONObject j) {
        try {
            // Store the bearer token encrypted and commit the pairing details together.
            ReceiverTokenStore.save(this, j.optString("t"), j.optString("i"), j.optString("d"), j.optString("m"));
        } catch (Exception e) {
            status.setText("GitHub anahtarı güvenli saklanamadı; eşleştirme yapılmadı.");
            return;
        }
        stopService(new Intent(this, ReceiverService.class));
        ReceiverService.start(this);
        refresh();
    }

    /** Check Android's saved permission separately from service connectivity.
     * Android TVs sometimes leave the switch ON but kill the bound service;
     * getEnabledAccessibilityServiceList alone can misreport that as OFF.
     * Read only: never change Settings.Secure without the user's approval.
     */
    private boolean accessibilityEnabled() {
        try {
            String enabled = Settings.Secure.getString(getContentResolver(),
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
            if (enabled != null) {
                ComponentName mine = new ComponentName(this, RemoteAccessibility.class);
                for (String name : enabled.split(":")) {
                    ComponentName entry = ComponentName.unflattenFromString(name);
                    if (mine.equals(entry)) return true;
                }
                return false;
            }
        } catch (Exception ignored) { /* Fall back to AccessibilityManager. */ }
        AccessibilityManager manager = (AccessibilityManager) getSystemService(ACCESSIBILITY_SERVICE);
        if (manager == null) return RemoteAccessibility.instance != null;
        List<AccessibilityServiceInfo> services = manager.getEnabledAccessibilityServiceList(
                AccessibilityServiceInfo.FEEDBACK_ALL_MASK);
        for (AccessibilityServiceInfo service : services) {
            if (service.getResolveInfo() != null
                    && getPackageName().equals(service.getResolveInfo().serviceInfo.packageName)
                    && RemoteAccessibility.class.getName().equals(service.getResolveInfo().serviceInfo.name))
                return true;
        }
        return RemoteAccessibility.instance != null;
    }

    private void refresh() {
        SharedPreferences p = ReceiverService.prefs(this);
        boolean linked = !p.getString("gist", "").isEmpty();
        boolean a11yPermission = accessibilityEnabled();
        boolean a11yRunning = RemoteAccessibility.instance != null;
        String a11yStatus = a11yRunning ? "hizmet çalışıyor ✓"
                : a11yPermission ? "izin AÇIK, ancak Android hizmeti durdurmuş"
                : "Android izni KAPALI — Ayarlar → Erişilebilirlik → FRIDAY Alıcı";
        String lastEvent = p.getString(RemoteAccessibility.STATE_KEY, "Henüz bağlantı kaydı yok");
        String crash = p.getString(CrashGuard.KEY, "");
        if (!crash.isEmpty()) lastEvent = lastEvent + "\nSon hata: " + crash;
        long lastTime = p.getLong(RemoteAccessibility.TIME_KEY, 0);
        String when = lastTime > 0 ? new java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault())
                .format(new java.util.Date(lastTime)) : "";
        String a11yHelp = a11yRunning ? ""
                : a11yPermission
                    ? "\nAndroid izin anahtarını kapatmamış; hizmet kesilmiş. Uygulama kısıtlamalarını kontrol et."
                    : (SelfHeal.canHeal(this) ? "\nAndroid izni kapattı; Alıcı yeniden açıyor…" : "\nBu projeksiyon izni kendisi kapatıyor. Laptop açıkken telefonda 'FRIDAY Alıcı\'yı indir' düğmesine bas: laptop bir kez izin verir, sonra Alıcı izni kendisi açık tutar.");
        status.setText("Bağlantı: " + (linked ? "kurulu" : "kurulmadı — 2. adım") + "\n"
                + "Erişilebilirlik: " + a11yStatus + "\n"
                + "Son hizmet olayı: " + lastEvent + (when.isEmpty() ? "" : " (" + when + ")") + a11yHelp + "\n"
                + "Dinleme: " + ReceiverService.status + "\n"
                + "FRIDAY HTTPS köprüsü: " + RelayRemote.status + "\n"
                + "Wi-Fi kumanda: " + ReceiverService.lanAddress + "\n\n"
                + "Hazır olunca telefondaki FRIDAY'a: \"projeksiyonda YouTube aç\", \"sesi kıs\", \"projeksiyonda ne var?\"");
        ui.removeCallbacks(refreshTask);
        ui.postDelayed(refreshTask, 3000);
    }

    // Cheap projector launchers swallow the generic accessibility intent and drop the user
    // on the home screen, so the explicit Settings screens are tried first.
    private void openAccessibility() {
        Intent[] tries = {
            new Intent().setClassName("com.android.settings", "com.android.settings.Settings$AccessibilitySettingsActivity"),
            new Intent().setClassName("com.android.tv.settings", "com.android.tv.settings.system.AccessibilityActivity"),
            new Intent().setClassName("com.android.settings", "com.android.settings.Settings$AccessibilitySettingsActivity")
                .setAction(Intent.ACTION_MAIN),
            new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS),
            new Intent(Settings.ACTION_SETTINGS),
        };
        for (Intent it : tries) {
            try {
                it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(it);
                Toast.makeText(this, "Listede FRIDAY Alıcı → Aç. Yoksa: Ayarlar → Diğer/Gelişmiş → Erişilebilirlik",
                        Toast.LENGTH_LONG).show();
                return;
            } catch (Exception ignored) { }
        }
    }

    private void openDeveloper() {
        Intent[] tries = {
            new Intent().setClassName("com.android.tv.settings", "com.android.tv.settings.system.development.DevelopmentActivity"),
            new Intent().setClassName("com.android.settings", "com.android.settings.Settings$DevelopmentSettingsDashboardActivity"),
            new Intent().setClassName("com.android.settings", "com.android.settings.Settings$DevelopmentSettingsActivity"),
            new Intent().setClassName("com.android.settings", "com.android.settings.DevelopmentSettings"),
            new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS),
        };
        for (Intent it : tries) {
            try {
                it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(it);
                Toast.makeText(this, "En üstteki anahtarı aç, sonra USB hata ayıklama / ağ hata ayıklamayı aç", Toast.LENGTH_LONG).show();
                return;
            } catch (Exception ignored) { }
        }
        Toast.makeText(this, "Bu projeksiyonda geliştirici ekranı açılamadı", Toast.LENGTH_LONG).show();
    }
}
