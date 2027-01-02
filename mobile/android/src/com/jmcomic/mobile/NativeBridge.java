package com.jmcomic.mobile;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import javax.crypto.Cipher;
import javax.crypto.spec.SecretKeySpec;

/** 暴露给 JS 的原生能力：文件读写、MD5、AES 解密、剪贴板、导出、网络代理 */
public class NativeBridge {
    private final Context ctx;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final File rootDir;
    private final File extDir;

    public NativeBridge(Context ctx) {
        this.ctx = ctx;
        this.rootDir = ctx.getFilesDir();
        File ext = ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        if (ext == null) ext = new File(rootDir, "downloads");
        this.extDir = ext;
    }

    private File resolve(String path) throws Exception {
        File f = new File(path);
        if (!f.isAbsolute()) f = new File(rootDir, path);
        String canon = f.getCanonicalPath();
        String r = rootDir.getCanonicalPath();
        String e = extDir.getCanonicalPath();
        if (!(canon.equals(r) || canon.startsWith(r + File.separator) || canon.equals(e) || canon.startsWith(e + File.separator))) {
            throw new SecurityException("路径不在应用目录内");
        }
        return new File(canon);
    }

    @JavascriptInterface
    public String info() {
        try {
            JSONObject o = new JSONObject();
            o.put("root", rootDir.getAbsolutePath());
            o.put("out", extDir.getAbsolutePath());
            return o.toString();
        } catch (Throwable t) { return "{}"; }
    }

    @JavascriptInterface
    public String md5(String text) {
        try {
            MessageDigest md = MessageDigest.getInstance("MD5");
            byte[] d = md.digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            for (byte b : d) sb.append(String.format(Locale.ROOT, "%02x", b & 0xff));
            return sb.toString();
        } catch (Throwable t) { return ""; }
    }

    @JavascriptInterface
    public String aesDecrypt(String data, String ts) {
        try {
            String keyHex = md5(ts + "185Hcomic3PAPP7R");
            Cipher c = Cipher.getInstance("AES/ECB/NoPadding");
            c.init(Cipher.DECRYPT_MODE, new SecretKeySpec(keyHex.getBytes(StandardCharsets.UTF_8), "AES"));
            byte[] out = c.doFinal(Base64.decode(data, Base64.DEFAULT));
            int len = out.length;
            if (len > 0) {
                int pad = out[len - 1] & 0xff;
                if (pad > 0 && pad <= 16 && pad <= len) len -= pad;
            }
            return new String(out, 0, len, StandardCharsets.UTF_8);
        } catch (Throwable t) {
            throw new RuntimeException("AES 解密失败: " + t.getMessage());
        }
    }

    @JavascriptInterface
    public String readText(String path) {
        try {
            File f = resolve(path);
            if (!f.exists() || f.isDirectory()) return null;
            FileInputStream in = new FileInputStream(f);
            try {
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                byte[] buf = new byte[16384]; int n;
                while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
                return new String(bos.toByteArray(), StandardCharsets.UTF_8);
            } finally { in.close(); }
        } catch (Throwable t) { return null; }
    }

    @JavascriptInterface
    public boolean writeText(String path, String text) {
        try {
            File f = resolve(path);
            File p = f.getParentFile();
            if (p != null && !p.exists()) p.mkdirs();
            FileOutputStream out = new FileOutputStream(f, false);
            try { out.write(text.getBytes(StandardCharsets.UTF_8)); } finally { out.close(); }
            return true;
        } catch (Throwable t) { return false; }
    }

    @JavascriptInterface
    public boolean exists(String path) { try { return resolve(path).exists(); } catch (Throwable t) { return false; } }

    @JavascriptInterface
    public boolean isDir(String path) { try { return resolve(path).isDirectory(); } catch (Throwable t) { return false; } }

    @JavascriptInterface
    public void mkdirs(String path) { try { resolve(path).mkdirs(); } catch (Throwable ignored) { } }

    @JavascriptInterface
    public String listDir(String path) {
        JSONArray arr = new JSONArray();
        try {
            File dir = resolve(path);
            File[] list = dir.listFiles();
            if (list != null) {
                for (File f : list) {
                    try {
                        JSONObject o = new JSONObject();
                        o.put("name", f.getName());
                        o.put("dir", f.isDirectory());
                        o.put("size", f.length());
                        arr.put(o);
                    } catch (Throwable ignored) { }
                }
            }
        } catch (Throwable ignored) { }
        return arr.toString();
    }

    @JavascriptInterface
    public void delete(String path) {
        try { deleteRec(resolve(path)); } catch (Throwable ignored) { }
    }

    private static void deleteRec(File f) {
        if (f == null || !f.exists()) return;
        if (f.isDirectory()) {
            File[] list = f.listFiles();
            if (list != null) for (File c : list) deleteRec(c);
        }
        //noinspection ResultOfMethodCallIgnored
        f.delete();
    }

    @JavascriptInterface
    public boolean move(String src, String dst) {
        try {
            File a = resolve(src); File b = resolve(dst);
            File p = b.getParentFile();
            if (p != null && !p.exists()) p.mkdirs();
            if (b.exists()) deleteRec(b);
            if (a.renameTo(b)) return true;
            // 兜底：复制后删除
            if (a.isDirectory()) { copyDir(a, b); deleteRec(a); return true; }
            copyFile(a, b);
            //noinspection ResultOfMethodCallIgnored
            a.delete();
            return true;
        } catch (Throwable t) { return false; }
    }

    private static void copyFile(File a, File b) throws Exception {
        FileInputStream in = new FileInputStream(a); FileOutputStream out = new FileOutputStream(b);
        try { byte[] buf = new byte[16384]; int n; while ((n = in.read(buf)) > 0) out.write(buf, 0, n); } finally { in.close(); out.close(); }
    }
    private static void copyDir(File a, File b) throws Exception {
        //noinspection ResultOfMethodCallIgnored
        b.mkdirs();
        File[] list = a.listFiles();
        if (list == null) return;
        for (File f : list) { File t = new File(b, f.getName()); if (f.isDirectory()) copyDir(f, t); else copyFile(f, t); }
    }

    @JavascriptInterface
    public String readBytes(String path) {
        try {
            File f = resolve(path);
            FileInputStream in = new FileInputStream(f);
            try {
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                byte[] buf = new byte[65536]; int n;
                while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
                return Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP);
            } finally { in.close(); }
        } catch (Throwable t) { return null; }
    }

    @JavascriptInterface
    public boolean writeBytes(String path, String b64) {
        try {
            File f = resolve(path);
            File p = f.getParentFile();
            if (p != null && !p.exists()) p.mkdirs();
            byte[] data = Base64.decode(b64, Base64.DEFAULT);
            FileOutputStream out = new FileOutputStream(f, false);
            try { out.write(data); } finally { out.close(); }
            return true;
        } catch (Throwable t) { return false; }
    }

    @JavascriptInterface
    public long size(String path) { try { return resolve(path).length(); } catch (Throwable t) { return 0; } }

    @JavascriptInterface
    public void toast(String msg) {
        try { main.post(new Runnable() { @Override public void run() { Toast.makeText(ctx, msg, Toast.LENGTH_SHORT).show(); } }); }
        catch (Throwable ignored) { }
        // 捕获 msg 的 final 副本
    }

    @JavascriptInterface
    public void copyText(String text) {
        try {
            ClipboardManager cm = (ClipboardManager) ctx.getSystemService(Context.CLIPBOARD_SERVICE);
            cm.setPrimaryClip(ClipData.newPlainText("JMComic", text == null ? "" : text));
            toast("已复制");
        } catch (Throwable ignored) { }
    }

    @JavascriptInterface
    public String exportRecords(String jsonText, String csvText) {
        String path = "";
        try {
            String sub = "JMComic";
            if (Build.VERSION.SDK_INT >= 29) {
                path = Environment.DIRECTORY_DOWNLOADS + "/" + sub + "/jmcomic_records.json";
                saveMedia29("jmcomic_records.json", "application/json", jsonText, sub);
                saveMedia29("jmcomic_records.csv", "text/csv", csvText, sub);
                path = "/sdcard/" + path;
            } else {
                File dir = new File(extDir, "exports");
                //noinspection ResultOfMethodCallIgnored
                dir.mkdirs();
                writeRaw(new File(dir, "jmcomic_records.json"), jsonText);
                writeRaw(new File(dir, "jmcomic_records.csv"), csvText);
                path = dir.getAbsolutePath();
            }
        } catch (Throwable t) {
            try {
                File dir = new File(extDir, "exports");
                //noinspection ResultOfMethodCallIgnored
                dir.mkdirs();
                writeRaw(new File(dir, "jmcomic_records.json"), jsonText);
                writeRaw(new File(dir, "jmcomic_records.csv"), csvText);
                path = dir.getAbsolutePath();
            } catch (Throwable t2) { path = ""; }
        }
        try {
            JSONObject o = new JSONObject();
            o.put("path", path);
            return o.toString();
        } catch (Throwable t) { return "{\"path\":\"\"}"; }
    }

    private void saveMedia29(String name, String mime, String content, String sub) throws Exception {
        ContentValues v = new ContentValues();
        v.put(MediaStore.Downloads.DISPLAY_NAME, name);
        v.put(MediaStore.Downloads.MIME_TYPE, mime);
        v.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/" + sub);
        Uri uri = ctx.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
        if (uri == null) throw new Exception("MediaStore 插入失败");
        OutputStream os = ctx.getContentResolver().openOutputStream(uri);
        if (os == null) throw new Exception("无法打开输出流");
        try { os.write(content.getBytes(StandardCharsets.UTF_8)); } finally { os.close(); }
    }

    private static void writeRaw(File f, String content) throws Exception {
        FileOutputStream out = new FileOutputStream(f, false);
        try { out.write(content.getBytes(StandardCharsets.UTF_8)); } finally { out.close(); }
    }

    @JavascriptInterface
    public void openPath(String path) { toast("目录：" + path); }

    /** 代发 HTTPS 请求：返回 {status, b64, setCookies} 或 {error} */
    public String proxy(String reqJson) {
        HttpURLConnection conn = null;
        try {
            JSONObject req = new JSONObject(reqJson);
            String url = req.getString("url");
            if (!(url.startsWith("https://") || url.startsWith("http://127.0.0.1"))) throw new Exception("不支持的地址");
            String method = req.optString("method", "GET");
            int timeout = req.optInt("timeout", 15000);
            conn = (HttpURLConnection) new URL(url).openConnection();
            conn.setInstanceFollowRedirects(true);
            conn.setConnectTimeout(timeout);
            conn.setReadTimeout(timeout);
            conn.setUseCaches(false);
            conn.setRequestMethod(method);
            JSONObject headers = req.optJSONObject("headers");
            if (headers != null) {
                java.util.Iterator<String> it = headers.keys();
                while (it.hasNext()) {
                    String k = it.next();
                    String lk = k.toLowerCase(Locale.ROOT);
                    if (lk.equals("host") || lk.equals("content-length") || lk.equals("connection")) continue;
                    conn.setRequestProperty(k, headers.optString(k));
                }
            }
            if (!"GET".equals(method)) {
                byte[] body = req.optString("body", "").getBytes(StandardCharsets.UTF_8);
                conn.setDoOutput(true);
                conn.setFixedLengthStreamingMode(body.length);
                OutputStream os = conn.getOutputStream();
                try { os.write(body); } finally { os.close(); }
            }
            int status = conn.getResponseCode();
            InputStream in = status >= 400 ? conn.getErrorStream() : conn.getInputStream();
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            if (in != null) {
                try {
                    byte[] buf = new byte[32768]; int n;
                    while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
                } finally { in.close(); }
            }
            JSONObject out = new JSONObject();
            out.put("status", status);
            out.put("b64", Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP));
            JSONArray sc = new JSONArray();
            Map<String, List<String>> hf = conn.getHeaderFields();
            if (hf != null) {
                for (Map.Entry<String, List<String>> e : hf.entrySet()) {
                    if ("Set-Cookie".equalsIgnoreCase(e.getKey()) && e.getValue() != null) {
                        for (String v : e.getValue()) sc.put(v);
                    }
                }
            }
            out.put("setCookies", sc);
            return out.toString();
        } catch (Throwable t) {
            try {
                JSONObject o = new JSONObject();
                o.put("error", t.getClass().getSimpleName() + ": " + String.valueOf(t.getMessage()));
                return o.toString();
            } catch (Throwable ignored) { return "{\"error\":\"proxy failed\"}"; }
        } finally {
            try { if (conn != null) conn.disconnect(); } catch (Throwable ignored) { }
        }
    }

    /** 文本型请求（JS 侧不使用，保留给本地调试） */
    public String proxyText(String reqJson) {
        String raw = proxy(reqJson);
        try {
            JSONObject o = new JSONObject(raw);
            if (o.has("b64")) {
                o.put("text", new String(Base64.decode(o.getString("b64"), Base64.DEFAULT), StandardCharsets.UTF_8));
                o.remove("b64");
            }
            return o.toString();
        } catch (Throwable t) { return raw; }
    }
}
