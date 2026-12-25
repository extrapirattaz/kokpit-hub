package app.kokpithub.client;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Bundle;
import android.text.InputType;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/** A window on one Kokpit Hub server: asks its address once, then shows the whole app (the
 *  member edition: the member page). No native bridge: the page never calls the app; Watch rings for the owner. */
public class MainActivity extends Activity {
    private static final int PICK = 1, MIC = 2, NOTIFY = 3;
    /** The app is on screen: its page shows the news itself, Watch stays quiet. */
    static volatile boolean onScreen;
    private WebView web;
    private ValueCallback<Uri[]> picking;
    private PermissionRequest hearing;
    private boolean fresh;
    private boolean asking;
    private FrameLayout root;
    /** When Android last took the page away (little memory left). */
    private static long lostAt;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = new FrameLayout(this);
        getWindow().getDecorView().setBackgroundColor(0xFF09090B);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
            view.setPadding(i.left, i.top, i.right, i.bottom);
            return WindowInsets.CONSUMED;
        });
        web = new WebView(this);
        web.setBackgroundColor(0xFF09090B);
        root.addView(web);
        setContentView(root);

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (sameServer(request.getUrl())) return false;
                // the app never leaves the chosen server: a link the person tapped opens in the phone's browser
                String scheme = request.getUrl().getScheme();
                if (request.hasGesture() && request.isForMainFrame() && ("https".equals(scheme) || "http".equals(scheme) || "mailto".equals(scheme))) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, request.getUrl()));
                    } catch (android.content.ActivityNotFoundException e) {
                        say(text("noApp"));
                    }
                }
                return true;
            }

            /** Android took the page's memory back (a small phone, many apps open): the page starts again instead of
             *  the whole app closing. Twice within ten seconds, it would never end: the app closes. */
            @Override
            public boolean onRenderProcessGone(WebView view, android.webkit.RenderProcessGoneDetail detail) {
                long now = android.os.SystemClock.elapsedRealtime();
                boolean again = lostAt > 0 && now - lostAt < 10000;
                lostAt = now;
                Uri at = view.getUrl() == null ? null : Uri.parse(view.getUrl());
                if (at != null && sameServer(at) && at.getEncodedPath() != null)      // back on the same page
                    setIntent(new Intent(getIntent()).putExtra("open", at.getEncodedPath() + (at.getEncodedQuery() == null ? "" : "?" + at.getEncodedQuery())));
                root.removeView(view);
                view.destroy();
                web = null;
                if (again) finish();
                else recreate();
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();             // the pairing survives the app being killed
                view.evaluateJavascript(NAMES, null);
                bars();
                if (fresh) { view.clearHistory(); fresh = false; }  // after a change of server or mode: Back never returns to the old page
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) ask(text("unreachable"));
            }

            /** A home server signs with its own authority: its certificate is trusted once, by its fingerprint,
             *  after the person said yes; any other certificate is refused and asked about again. */
            @Override
            public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                String print = fingerprint(error.getCertificate());
                boolean ours = print != null && sameServer(Uri.parse(error.getUrl()));
                String pinned = pin();
                if (ours && print.equals(pinned)) { handler.proceed(); return; }
                handler.cancel();
                if (ours) trust(print, !pinned.isEmpty());
                else ask(text("unreachable"));
            }
        });
        web.setDownloadListener((url, agent, disposition, type, size) -> download(url, type));
        web.setWebChromeClient(new WebChromeClient() {          // also gives the page its confirm() dialogs
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (picking != null) picking.onReceiveValue(null);
                picking = callback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                startActivityForResult(intent, PICK);
                return true;
            }

            @Override
            public void onPermissionRequest(PermissionRequest request) {   // dictation: the microphone, for our server only
                boolean audio = java.util.Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE);
                if (!audio || !sameServer(request.getOrigin())) { request.deny(); return; }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                    return;
                }
                if (hearing != null) hearing.deny();
                hearing = request;
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, MIC);
            }
        });

        if (saved().isEmpty()) ask("");
        else web.loadUrl(opened(getIntent()));
        if (!memberOnly()) watch();
    }

    /** The whole app, or the member page in the member edition. */
    private String page() {
        return saved() + (memberOnly() ? "/kokpit/" : "/");
    }

    /** The page a tapped notification names (a path of the server only), else the usual page. */
    private String opened(Intent intent) {
        String path = intent == null ? null : intent.getStringExtra("open");
        return path != null && path.startsWith("/") && !path.startsWith("//") && !memberOnly() ? saved() + path : page();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (web != null && !saved().isEmpty() && intent.getStringExtra("open") != null) web.loadUrl(opened(intent));
    }

    /** The owner's news (Watch) every 15 minutes or so, even with the app closed; asks once to show notifications. */
    private void watch() {
        android.content.SharedPreferences prefs = getPreferences(MODE_PRIVATE);
        if (android.os.Build.VERSION.SDK_INT >= 33 && !prefs.getBoolean("askedNotify", false)
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            prefs.edit().putBoolean("askedNotify", true).apply();
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, NOTIFY);
        }
        try {
            android.app.job.JobScheduler jobs = getSystemService(android.app.job.JobScheduler.class);
            if (jobs.getPendingJob(Watch.JOB) == null)
                jobs.schedule(new android.app.job.JobInfo.Builder(Watch.JOB, new android.content.ComponentName(this, Watch.class))
                        .setPeriodic(15 * 60 * 1000L).setRequiredNetworkType(android.app.job.JobInfo.NETWORK_TYPE_ANY)
                        .setPersisted(true).build());
        } catch (RuntimeException e) {
            android.util.Log.w("Kokpit", "news check not scheduled: " + e);   // the window works without it
        }
    }

    /** The member edition (built with --member) only opens the member page. */
    private boolean memberOnly() {
        return getPackageName().endsWith(".member");
    }

    private String text(String key) {
        boolean fr = getResources().getConfiguration().getLocales().get(0).getLanguage().equals("fr");
        switch (key) {
            case "title": return fr ? "Adresse du serveur" : "Server address";
            case "looking": return fr ? "Recherche de ton Hub sur ce réseau…" : "Looking for your Hub on this network…";
            case "found": return fr ? "Trouvé sur ce réseau. Touche ton Hub, ou tape une autre adresse :" : "Found on this network. Tap your Hub, or type another address:";
            case "notFound": return fr ? "Aucun Hub trouvé sur ce réseau : tape son adresse." : "No Hub found on this network: type its address.";
            case "unreachable": return fr ? "Serveur injoignable." : "The server cannot be reached.";
            case "refused": return fr ? "En http, seule une adresse du réseau local est acceptée. Sinon utilise https."
                    : "Plain http is only accepted for a local network address. Use https otherwise.";
            case "trustTitle": return fr ? "Certificat de ce serveur" : "This server's certificate";
            case "trust": return fr ? "Ce serveur signe avec son propre certificat, inconnu du téléphone. Fais-lui confiance seulement si c'est ton serveur. Empreinte SHA-256 :"
                    : "This server signs with its own certificate, unknown to the phone. Trust it only if it is your server. SHA-256 fingerprint:";
            case "changed": return fr ? "ATTENTION : le certificat de ce serveur a changé depuis la dernière fois. Si tu ne l'as pas changé toi-même, refuse. Nouvelle empreinte SHA-256 :"
                    : "WARNING: this server's certificate changed since last time. Unless you changed it yourself, refuse. New SHA-256 fingerprint:";
            case "trustYes": return fr ? "Faire confiance" : "Trust it";
            case "noApp": return fr ? "Aucune application pour ouvrir ce lien." : "No app can open this link.";
            case "saving": return fr ? "Téléchargement…" : "Downloading…";
            case "kept": return fr ? "Dans Téléchargements : " : "In Downloads: ";
            case "notKept": return fr ? "Téléchargement impossible." : "The download failed.";
            case "other": return fr ? "Autre serveur" : "Other server";
            default: return fr ? "Quitter" : "Quit";
        }
    }

    private String saved() {
        return getPreferences(MODE_PRIVATE).getString("server", built("server"));
    }

    private String pin() {
        return getPreferences(MODE_PRIVATE).getString("pin", saved().equals(built("server")) ? built("pin") : "");
    }

    /** What a build for one person already knows (build.py --person): the server, and its certificate's fingerprint. */
    private String built(String key) {
        try {
            Bundle data = getPackageManager().getApplicationInfo(getPackageName(), PackageManager.GET_META_DATA).metaData;
            return data == null ? "" : data.getString("kokpit." + key, "");
        } catch (PackageManager.NameNotFoundException e) {
            return "";
        }
    }

    private boolean sameServer(Uri url) {
        Uri server = Uri.parse(saved());
        return url.getScheme() != null && url.getScheme().equals(server.getScheme())
                && url.getEncodedAuthority() != null && url.getEncodedAuthority().equals(server.getEncodedAuthority());
    }

    /** http travels in clear: keep it to this device, the local network and Tailscale. */
    static boolean isLocal(String host) {
        if (host.equals("localhost") || host.equals("::1") || host.equals("[::1]") || host.endsWith(".local") || host.endsWith(".ts.net")) return true;
        if (!host.matches("\\d{1,3}(\\.\\d{1,3}){3}")) return !host.contains(".") && !host.contains(":");
        String[] p = host.split("\\.");
        int a = Integer.parseInt(p[0]), b = Integer.parseInt(p[1]);
        return a == 10 || a == 127 || (a == 192 && b == 168) || (a == 172 && b >= 16 && b < 32)
                || (a == 100 && b >= 64 && b < 128);
    }

    private void ask(String why) {
        if (asking || isFinishing()) return;
        asking = true;
        EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field.setHint("https://my-server.example");
        field.setText(saved());
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(20 * getResources().getDisplayMetrics().density);
        form.setPadding(pad, 0, pad, 0);
        TextView looking = new TextView(this);
        looking.setText(text("looking"));
        LinearLayout found = new LinearLayout(this);
        found.setOrientation(LinearLayout.VERTICAL);
        form.addView(looking);
        form.addView(found);
        form.addView(field);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(text("title")).setMessage(why.isEmpty() ? null : why)
                .setView(form).setCancelable(false)
                .setPositiveButton(android.R.string.ok, (d, w) -> {
                    asking = false;
                    connect(field.getText().toString().trim());
                })
                .setNegativeButton(text("quit"), (d, w) -> finish()).create();
        dialog.show();
        new Thread(() -> {
            java.util.Map<String, String> hubs = hubs();
            runOnUiThread(() -> {
                looking.setText(text(hubs.isEmpty() ? "notFound" : "found"));
                hubs.forEach((url, name) -> {
                    Button one = new Button(this);
                    one.setAllCaps(false);
                    one.setText(name + "\n" + url);
                    one.setOnClickListener(v -> {
                        dialog.dismiss();
                        asking = false;
                        connect(url);
                    });
                    found.addView(one);
                });
            });
        }).start();
    }

    /** The Hubs of the home network that answer (server/maxxing/kokpit_lan.py): address -> name, so that nobody types one.
     *  An answer counts only for the address it comes from: a machine cannot send the person to another one. */
    private static java.util.Map<String, String> hubs() {
        java.util.Map<String, String> found = new java.util.LinkedHashMap<>();
        try (java.net.DatagramSocket socket = new java.net.DatagramSocket()) {
            socket.setBroadcast(true);
            socket.setSoTimeout(200);
            byte[] question = "KOKPIT?1".getBytes(java.nio.charset.StandardCharsets.US_ASCII), b = new byte[1024];
            for (java.net.NetworkInterface net : java.util.Collections.list(java.net.NetworkInterface.getNetworkInterfaces()))
                for (java.net.InterfaceAddress a : net.getInterfaceAddresses())
                    if (a.getBroadcast() != null) socket.send(new java.net.DatagramPacket(question, question.length, a.getBroadcast(), 8787));
            for (long end = System.nanoTime() + 1_500_000_000L; System.nanoTime() < end; ) {
                java.net.DatagramPacket got = new java.net.DatagramPacket(b, b.length);
                try {
                    socket.receive(got);
                    org.json.JSONObject hub = new org.json.JSONObject(new String(b, 0, got.getLength(), java.nio.charset.StandardCharsets.UTF_8));
                    Uri url = Uri.parse(hub.getString("url"));
                    String name = hub.getString("name"), host = got.getAddress().getHostAddress();
                    if (hub.getInt("kokpit") == 1 && name.length() <= 80 && host != null && host.equals(url.getHost()) && isLocal(host)
                            && ("http".equals(url.getScheme()) || "https".equals(url.getScheme())))
                        found.put(url.getScheme() + "://" + url.getEncodedAuthority(), name);
                } catch (java.net.SocketTimeoutException | org.json.JSONException e) {
                    // nobody yet, or not an answer of a Hub: the others are still waited for
                }
            }
        } catch (java.io.IOException e) {
            // no network: the address is typed
        }
        return found;
    }

    static String fingerprint(SslCertificate certificate) {
        try {
            return fingerprint(certificate.getX509Certificate().getEncoded());
        } catch (Exception e) {
            return null;
        }
    }

    /** SHA-256 of a certificate, as AA:BB:... (the form kept in "pin"). */
    static String fingerprint(byte[] der) throws java.security.NoSuchAlgorithmException {
        byte[] sum = java.security.MessageDigest.getInstance("SHA-256").digest(der);
        StringBuilder out = new StringBuilder();
        for (byte b : sum) out.append(out.length() > 0 ? ":" : "").append(String.format("%02X", b));
        return out.toString();
    }

    private void trust(String print, boolean changed) {
        if (asking || isFinishing()) return;
        asking = true;
        new AlertDialog.Builder(this).setTitle(text("trustTitle"))
                .setMessage(text(changed ? "changed" : "trust") + "\n\n" + print).setCancelable(false)
                .setPositiveButton(text("trustYes"), (d, w) -> {
                    asking = false;
                    getPreferences(MODE_PRIVATE).edit().putString("pin", print).apply();
                    web.loadUrl(page());
                })
                .setNegativeButton(text("other"), (d, w) -> { asking = false; ask(""); }).show();
    }

    private void connect(String typed) {
        Uri url = Uri.parse(typed.contains("://") ? typed : "https://" + typed);
        String scheme = url.getScheme(), host = url.getHost();
        if (host == null || host.isEmpty() || !("https".equals(scheme) || ("http".equals(scheme) && isLocal(host)))) {
            ask(text("refused"));
            return;
        }
        String address = scheme + "://" + url.getEncodedAuthority();
        android.content.SharedPreferences.Editor edit = getPreferences(MODE_PRIVATE).edit();
        if (!address.equals(saved())) edit.remove("pin");          // a trusted certificate belongs to one server
        edit.putString("server", address).apply();
        fresh = true;                       // the history is cleared once the new page has loaded (onPageFinished)
        web.loadUrl(page());
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request != PICK || picking == null) return;
        Uri[] chosen = null;
        if (result == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                chosen = new Uri[data.getClipData().getItemCount()];
                for (int i = 0; i < chosen.length; i++) chosen[i] = data.getClipData().getItemAt(i).getUri();
            } else if (data.getData() != null) {
                chosen = new Uri[]{data.getData()};
            }
        }
        picking.onReceiveValue(chosen);
        picking = null;
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        if (request != MIC || hearing == null) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED)
            hearing.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
        else hearing.deny();
        hearing = null;
    }

    @Override
    public void onBackPressed() {
        if (web == null) return;
        // an open menu, sheet or list closes first, as Escape does on a computer
        web.evaluateJavascript("(function(){var side=document.querySelector('#side.open');if(side){document.getElementById('menu').click();return true}"
                + "if(!document.querySelector('[role=dialog][data-state=open],[role=listbox],[role=menu]'))return false;"
                + "(document.activeElement||document.body).dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',code:'Escape',bubbles:true}));return true})()",
                closed -> { if (!"true".equals(closed)) back(); });
    }

    private void back() {
        String url = web.getUrl();
        boolean signIn = url != null && Uri.parse(url).getPath() != null && Uri.parse(url).getPath().startsWith("/login");
        if (web.canGoBack() && !signIn) web.goBack();   // the app has several screens
        else if (!built("server").isEmpty()) moveTaskToBack(true);   // made for one person: no server to choose
        else ask("");               // first screen or sign-in: Back offers to change server or quit
    }

    @Override
    protected void onResume() {
        super.onResume();
        onScreen = true;
        bars();
    }

    @Override
    protected void onPause() {
        onScreen = false;
        CookieManager.getInstance().flush();
        // Watch follows the page's switch (Réglages → Alertes), which lives in the page's storage
        if (web != null && !memberOnly()) web.evaluateJavascript("(function(){try{return JSON.parse(localStorage['mx-ui']).state.notifyAgents!==false}"
                + "catch(e){return true}})()", on -> getSharedPreferences("watch", MODE_PRIVATE).edit().putBoolean("off", "false".equals(on)).apply());
        super.onPause();
    }

    /** The status and navigation bars take the page's own colour (its theme-color), light or dark. */
    private void bars() {
        if (web == null) return;
        web.evaluateJavascript("(document.querySelector('meta[name=theme-color]')||{}).content||''", said -> {
            String hex = said == null ? "" : said.replace("\"", "");
            if (!hex.matches("#[0-9a-fA-F]{6}")) return;
            int color = android.graphics.Color.parseColor(hex);
            getWindow().getDecorView().setBackgroundColor(color);
            int light = android.graphics.Color.luminance(color) > 0.5 ? android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS : 0;
            android.view.WindowInsetsController look = getWindow().getInsetsController();
            if (look != null) look.setSystemBarsAppearance(light, android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
        });
    }

    /** The theme can change under a tap: the bars follow a moment later (the page has no way to call the app). */
    @Override
    public boolean dispatchTouchEvent(android.view.MotionEvent event) {
        if (event.getActionMasked() == android.view.MotionEvent.ACTION_UP) root.postDelayed(this::bars, 600);
        return super.dispatchTouchEvent(event);
    }

    private void say(String what) {
        if (isDestroyed()) return;
        android.widget.Toast.makeText(this, what, android.widget.Toast.LENGTH_LONG).show();
    }

    /** Remembers the name of each file asked for: Android does not give the one of a file made in the page. */
    private static final String NAMES = "if(!window.__kokpitNames){window.__kokpitNames={};document.addEventListener('click',function(e){"
            + "var a=e.target.closest&&e.target.closest('a[download]');if(a&&/^(blob|data):/.test(a.href))window.__kokpitNames[a.href]=a.download},true)}";
    /** shortcut: a file made in the page is handed over in one go, as text (base64), several copies in memory at once;
     *  larger ones need to be read in pieces. */
    private static final int PAGE_FILE_MAX = 8 << 20;
    private int pageFiles;

    /** A file asked for in the page, kept in the phone's Downloads. */
    private void download(String url, String type) {
        if (url.startsWith("blob:") || url.startsWith("data:")) {
            String slot = "__kokpitFile" + ++pageFiles;
            String quoted = org.json.JSONObject.quote(url);
            web.evaluateJavascript("(function(u){var all=window.__kokpitNames||{},name=all[u]||'';delete all[u];window." + slot + "='';fetch(u).then(function(r){return r.blob()}).then(function(b){if(b.size>" + PAGE_FILE_MAX
                    + ")throw 0;var f=new FileReader();f.onload=function(){window." + slot + "=JSON.stringify([name,f.result])};"
                    + "f.onerror=function(){window." + slot + "='x'};f.readAsDataURL(b)}).catch(function(){window." + slot + "='x'})})(" + quoted + ")", null);
            read(slot, type, 0);
            return;
        }
        if (!sameServer(Uri.parse(url))) return;
        say(text("saving"));
        String cookie = CookieManager.getInstance().getCookie(url), pin = pin();
        new Thread(() -> {
            try {
                java.net.HttpURLConnection c = (java.net.HttpURLConnection) new java.net.URL(url).openConnection();
                if (c instanceof javax.net.ssl.HttpsURLConnection && !pin.isEmpty()) Watch.pinned((javax.net.ssl.HttpsURLConnection) c, pin);
                if (cookie != null) c.setRequestProperty("Cookie", cookie);
                c.setInstanceFollowRedirects(false);    // the sign-in cookie never follows a redirect elsewhere
                c.setConnectTimeout(15000);
                c.setReadTimeout(60000);
                try {
                    if (c.getResponseCode() != 200) throw new java.io.IOException("status " + c.getResponseCode());
                    try (java.io.InputStream in = c.getInputStream()) {
                        keep(named(url, c.getHeaderField("Content-Disposition"), type), type, in);
                    }
                } finally {
                    c.disconnect();
                }
            } catch (Exception e) {
                android.util.Log.w("Kokpit", "download: " + e);
                runOnUiThread(() -> say(text("notKept")));
            }
        }).start();
    }

    private void read(String slot, String type, int tries) {
        if (web == null) return;
        web.evaluateJavascript("(function(){var f=window." + slot + ";if(f)delete window." + slot + ";return f||''})()", said -> {
            if ("\"\"".equals(said) && tries < 100) { root.postDelayed(() -> read(slot, type, tries + 1), 200); return; }
            new Thread(() -> {
                try {
                    org.json.JSONArray got = new org.json.JSONArray((String) new org.json.JSONTokener(said).nextValue());
                    String data = got.getString(1), name = got.getString(0);
                    byte[] bytes = android.util.Base64.decode(data.substring(data.indexOf(',') + 1), android.util.Base64.DEFAULT);
                    keep(name.isEmpty() ? named("kokpit", null, type) : name, type, new java.io.ByteArrayInputStream(bytes));
                } catch (Exception e) {
                    android.util.Log.w("Kokpit", "download: " + e);
                    runOnUiThread(() -> say(text("notKept")));
                }
            }).start();
        });
    }

    static String named(String url, String disposition, String type) {
        java.util.regex.Matcher real = java.util.regex.Pattern.compile("filename\\*=UTF-8''([^;]+)", java.util.regex.Pattern.CASE_INSENSITIVE)
                .matcher(disposition == null ? "" : disposition);
        return real.find() ? Uri.decode(real.group(1)) : android.webkit.URLUtil.guessFileName(url, disposition, type);
    }

    /** Written under a name of its own: MediaStore adds (1), (2)... and keeps it hidden until it is whole. */
    private void keep(String name, String type, java.io.InputStream in) throws java.io.IOException {
        android.content.ContentResolver files = getContentResolver();
        android.content.ContentValues about = new android.content.ContentValues();
        about.put(android.provider.MediaStore.Downloads.DISPLAY_NAME, name.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_"));
        if (type != null && type.contains("/")) about.put(android.provider.MediaStore.Downloads.MIME_TYPE, type.split(";")[0].trim());
        about.put(android.provider.MediaStore.Downloads.IS_PENDING, 1);
        Uri place = files.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, about);
        if (place == null) throw new java.io.IOException("no place in Downloads");
        try (java.io.OutputStream out = files.openOutputStream(place)) {
            byte[] buf = new byte[65536];
            for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
        } catch (java.io.IOException | RuntimeException e) {
            files.delete(place, null, null);        // half a file is worse than none
            throw e;
        }
        about.clear();
        about.put(android.provider.MediaStore.Downloads.IS_PENDING, 0);
        files.update(place, about, null, null);
        runOnUiThread(() -> say(text("kept") + name));
    }

    /** What reached the owner since the last look (GET /api/kokpit/news: an agent's answer, a notification), as
     *  system notifications, while the app is closed or in the background. Android runs it about every 15 minutes
     *  (later when the phone sleeps). Only the chosen server is asked, with the app's own sign-in and the
     *  certificate the person trusted; no push service is involved. */
    public static class Watch extends android.app.job.JobService {
        static final int JOB = 1, RING_MAX = 3, READ_MAX = 1 << 20;

        @Override
        public boolean onStartJob(android.app.job.JobParameters params) {
            android.content.SharedPreferences app = getSharedPreferences("MainActivity", MODE_PRIVATE);
            String server = app.getString("server", ""), pin = app.getString("pin", "");
            String cookie = server.isEmpty() ? null : CookieManager.getInstance().getCookie(server);  // on the main thread
            if (cookie == null) return false;
            new Thread(() -> {
                try {
                    look(server, pin, cookie);
                } catch (Exception e) {
                    android.util.Log.i("Kokpit", "news: " + e);   // the server is away: the next look
                }
                jobFinished(params, false);
            }).start();
            return true;
        }

        @Override
        public boolean onStopJob(android.app.job.JobParameters params) {
            return true;
        }

        private void look(String server, String pin, String cookie) throws Exception {
            android.content.SharedPreferences mine = getSharedPreferences("watch", MODE_PRIVATE);
            String since = mine.getString("since", "0");
            java.net.HttpURLConnection c = (java.net.HttpURLConnection) new java.net.URL(server + "/api/kokpit/news?since="
                    + Uri.encode(since)).openConnection();
            if (c instanceof javax.net.ssl.HttpsURLConnection && !pin.isEmpty()) pinned((javax.net.ssl.HttpsURLConnection) c, pin);
            c.setRequestProperty("Cookie", cookie);
            c.setInstanceFollowRedirects(false);    // the sign-in cookie never follows a redirect elsewhere
            c.setConnectTimeout(15000);
            c.setReadTimeout(30000);
            try {
                if (c.getResponseCode() != 200) return;
                java.io.ByteArrayOutputStream body = new java.io.ByteArrayOutputStream();
                try (java.io.InputStream in = c.getInputStream()) {
                    byte[] buf = new byte[8192];
                    for (int n; (n = in.read(buf)) > 0 && body.size() < READ_MAX; ) body.write(buf, 0, n);
                }
                org.json.JSONObject news = new org.json.JSONObject(body.toString("UTF-8"));
                org.json.JSONArray items = news.getJSONArray("items");
                // the first look only gives the date: old news never ring
                if (!"0".equals(since) && !onScreen && !mine.getBoolean("off", false))
                    for (int i = Math.max(0, items.length() - RING_MAX); i < items.length(); i++) ring(items.getJSONObject(i));
                mine.edit().putString("since", news.get("now").toString()).apply();
            } finally {
                c.disconnect();
            }
        }

        private void ring(org.json.JSONObject item) {
            boolean fr = getResources().getConfiguration().getLocales().get(0).getLanguage().equals("fr");
            android.app.NotificationManager nm = getSystemService(android.app.NotificationManager.class);
            nm.createNotificationChannel(new android.app.NotificationChannel("news", fr ? "Agents et notifications"
                    : "Agents and notifications", android.app.NotificationManager.IMPORTANCE_DEFAULT));
            String key = item.optString("key"), title = item.optString("title"), body = item.optString("body");
            int id = key.hashCode();
            Intent open = new Intent(this, MainActivity.class).putExtra("open", item.optString("url", "/"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            int icon = getResources().getIdentifier("notify", "drawable", getPackageName());
            nm.notify(id, new android.app.Notification.Builder(this, "news")
                    .setSmallIcon(icon != 0 ? icon : getApplicationInfo().icon).setColor(0xFFE8A33D)
                    .setContentTitle(title).setContentText(body).setStyle(new android.app.Notification.BigTextStyle().bigText(body))
                    .setContentIntent(android.app.PendingIntent.getActivity(this, id, open,
                            android.app.PendingIntent.FLAG_IMMUTABLE | android.app.PendingIntent.FLAG_UPDATE_CURRENT))
                    .setAutoCancel(true).build());
        }

        /** The server's own certificate, trusted once in the app (its fingerprint, "pin"), is accepted as the
         *  WebView accepts it; any other one must be trusted by the phone. */
        private static void pinned(javax.net.ssl.HttpsURLConnection c, String pin) throws Exception {
            javax.net.ssl.TrustManagerFactory f = javax.net.ssl.TrustManagerFactory.getInstance(javax.net.ssl.TrustManagerFactory.getDefaultAlgorithm());
            f.init((java.security.KeyStore) null);
            javax.net.ssl.X509TrustManager phone = (javax.net.ssl.X509TrustManager) f.getTrustManagers()[0];
            javax.net.ssl.X509TrustManager trust = new javax.net.ssl.X509TrustManager() {
                @Override
                public void checkClientTrusted(java.security.cert.X509Certificate[] chain, String auth) throws java.security.cert.CertificateException {
                    phone.checkClientTrusted(chain, auth);
                }

                @Override
                public void checkServerTrusted(java.security.cert.X509Certificate[] chain, String auth) throws java.security.cert.CertificateException {
                    if (chain.length > 0 && ours(chain[0], pin)) return;
                    phone.checkServerTrusted(chain, auth);
                }

                @Override
                public java.security.cert.X509Certificate[] getAcceptedIssuers() {
                    return phone.getAcceptedIssuers();
                }
            };
            javax.net.ssl.SSLContext tls = javax.net.ssl.SSLContext.getInstance("TLS");
            tls.init(null, new javax.net.ssl.TrustManager[]{trust}, null);
            c.setSSLSocketFactory(tls.getSocketFactory());
            javax.net.ssl.HostnameVerifier usual = javax.net.ssl.HttpsURLConnection.getDefaultHostnameVerifier();
            c.setHostnameVerifier((host, session) -> {
                try {
                    return ours(session.getPeerCertificates()[0], pin) || usual.verify(host, session);
                } catch (Exception e) {
                    return false;
                }
            });
        }

        private static boolean ours(java.security.cert.Certificate cert, String pin) {
            try {
                return pin.equals(fingerprint(cert.getEncoded()));
            } catch (Exception e) {
                return false;
            }
        }
    }
}
