package app.kokpithub.client;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;

/** A window on one Kokpit Hub server: asks its address once, then shows the member page. No native bridge. */
public class MainActivity extends Activity {
    private static final int PICK = 1;
    private WebView web;
    private ValueCallback<Uri[]> picking;
    private boolean asking;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF1A1714);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
            view.setPadding(i.left, i.top, i.right, i.bottom);
            return WindowInsets.CONSUMED;
        });
        web = new WebView(this);
        web.setBackgroundColor(0xFF1A1714);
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
                return !sameServer(request.getUrl());            // the app never leaves the chosen server
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();             // the pairing survives the app being killed
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) ask(text("unreachable"));
            }
        });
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
        });

        String address = saved();
        if (address.isEmpty()) ask("");
        else web.loadUrl(address + "/kokpit/");
    }

    private String text(String key) {
        boolean fr = getResources().getConfiguration().getLocales().get(0).getLanguage().equals("fr");
        switch (key) {
            case "title": return fr ? "Adresse du serveur" : "Server address";
            case "unreachable": return fr ? "Serveur injoignable." : "The server cannot be reached.";
            case "refused": return fr ? "En http, seule une adresse du réseau local est acceptée. Sinon utilise https."
                    : "Plain http is only accepted for a local network address. Use https otherwise.";
            default: return fr ? "Quitter" : "Quit";
        }
    }

    private String saved() {
        return getPreferences(MODE_PRIVATE).getString("server", "");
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
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(text("title")).setMessage(why.isEmpty() ? null : why)
                .setView(field).setCancelable(false)
                .setPositiveButton(android.R.string.ok, (d, w) -> {
                    asking = false;
                    connect(field.getText().toString().trim());
                })
                .setNegativeButton(text("quit"), (d, w) -> finish()).create();
        dialog.show();
    }

    private void connect(String typed) {
        Uri url = Uri.parse(typed.contains("://") ? typed : "https://" + typed);
        String scheme = url.getScheme(), host = url.getHost();
        if (host == null || host.isEmpty() || !("https".equals(scheme) || ("http".equals(scheme) && isLocal(host)))) {
            ask(text("refused"));
            return;
        }
        String address = scheme + "://" + url.getEncodedAuthority();
        getPreferences(MODE_PRIVATE).edit().putString("server", address).apply();
        web.loadUrl(address + "/kokpit/");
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
    public void onBackPressed() {
        ask("");                // the member page is a single screen: Back offers to change server or quit
    }

    @Override
    protected void onPause() {
        CookieManager.getInstance().flush();
        super.onPause();
    }
}
