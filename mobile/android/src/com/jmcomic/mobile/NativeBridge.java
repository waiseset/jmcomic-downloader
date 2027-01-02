package com.jmcomic.mobile;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.StrictMode;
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
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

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
    public boolean delete(String path) {
        try {
            File f = resolve(path);
            String cp = f.getCanonicalPath();
            // 绝不删除应用根目录或外部下载根目录本身
            if (cp.equals(rootDir.getCanonicalPath()) || cp.equals(extDir.getCanonicalPath())) return false;
            deleteRec(f);
            return !f.exists();
        } catch (Throwable t) { return false; }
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

    /** 打开目录：弹出系统「打开方式」选择器，由用户选择文件管理器等应用打开 */
    @JavascriptInterface
    public void openPath(String path) {
        final String p;
        try {
            File f = resolve(path);
            if (!f.isDirectory()) { toast("目录不存在（可能还未下载）"); return; }
            p = f.getCanonicalPath();
        } catch (Throwable t) { toast("目录不存在（可能还未下载）"); return; }
        main.post(new Runnable() { @Override public void run() { openDirChooser(p); } });
    }

    private void openDirChooser(String dir) {
        StrictMode.VmPolicy old = StrictMode.getVmPolicy();
        try {
            // 旧式 file:// 目录给第三方文件管理器时，临时放宽 FileUriExposure 检查
            StrictMode.setVmPolicy(new StrictMode.VmPolicy.Builder().build());
            Uri uri = Uri.fromFile(new File(dir));
            try {
                Intent i = new Intent(Intent.ACTION_VIEW);
                i.setDataAndType(uri, "resource/folder");
                i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                Intent c = Intent.createChooser(i, "选择打开方式");
                c.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                ctx.startActivity(c);
                return;
            } catch (Throwable ignored) { }
            try {
                Intent i = new Intent(Intent.ACTION_VIEW);
                i.setDataAndType(uri, "*/*");
                i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                Intent c = Intent.createChooser(i, "选择打开方式");
                c.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                ctx.startActivity(c);
                return;
            } catch (Throwable ignored) { }
            // 兜底：DocumentsProvider 目录 URI（部分 ROM 的文件管理器接受）
            File primary = Environment.getExternalStorageDirectory();
            if (primary != null) {
                String dp = new File(dir).getCanonicalPath();
                String pp = primary.getCanonicalPath();
                if (dp.startsWith(pp + "/")) {
                    String rel = dp.substring(pp.length() + 1);
                    Uri docUri = Uri.parse("content://com.android.externalstorage.documents/document/primary%3A" + Uri.encode(rel));
                    Intent i = new Intent(Intent.ACTION_VIEW);
                    i.setDataAndType(docUri, "vnd.android.document/directory");
                    i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    Intent c = Intent.createChooser(i, "选择打开方式");
                    c.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    ctx.startActivity(c);
                    return;
                }
            }
            toast("没有可用的文件管理器，目录：" + dir);
        } catch (Throwable t) {
            toast("没有可用的文件管理器，目录：" + dir);
        } finally {
            try { StrictMode.setVmPolicy(old); } catch (Throwable ignored) { }
        }
    }

    /** 给 LocalServer 用：换取应用目录内的本地文件（图片展示 / 本地观看） */
    public File localFile(String path) {
        try {
            File f = resolve(path);
            if (f.isFile() && f.length() > 0) return f;
        } catch (Throwable ignored) { }
        return null;
    }

    /* ======================================================================
     * 原生图片管线（封面 / 在线观看预览 / 下载）
     * JS 侧只传图片地址列表 + 参数；取图、解码、去乱序、转码、写盘全在 Java 线程完成，
     * 不再把图片字节 base64 来回搬进 WebView。
     * ====================================================================== */
    private static final int SCRAMBLE_220980 = 220980;
    private static final int SCRAMBLE_268850 = 268850;
    private static final int SCRAMBLE_421926 = 421926;
    private final AtomicInteger opCount = new AtomicInteger();

    @JavascriptInterface
    public boolean hasImageOps() { return true; }

    /** 图片分割数，与 jmcomic JmImageTool.get_num / mobile-net.js scrambleNum 保持一致 */
    public int scrambleNum(String pidStr, String filename) {
        long pid;
        try { pid = Long.parseLong(String.valueOf(pidStr).trim()); } catch (Throwable t) { return 0; }
        if (pid < SCRAMBLE_220980) return 0;
        if (pid < SCRAMBLE_268850) return 10;
        int x = pid < SCRAMBLE_421926 ? 10 : 8;
        String base = filename == null ? "" : filename.replaceAll("^.*[\\\\/]", "");
        int dot = base.lastIndexOf('.');
        if (dot >= 0) base = base.substring(0, dot);
        String hex = md5(String.valueOf(pid) + base);
        if (hex == null || hex.isEmpty()) return 0;
        int last = hex.charAt(hex.length() - 1);
        return (last % x) * 2 + 2;
    }

    private static byte[] encodeBitmap(Bitmap bmp, String suffix, int quality) {
        ByteArrayOutputStream bos = new ByteArrayOutputStream(262144);
        String suf = suffix == null ? ".jpg" : suffix.toLowerCase(Locale.ROOT);
        if (".png".equals(suf)) {
            bmp.compress(Bitmap.CompressFormat.PNG, 100, bos);
        } else if (".webp".equals(suf)) {
            if (Build.VERSION.SDK_INT >= 30) bmp.compress(Bitmap.CompressFormat.WEBP_LOSSY, quality, bos);
            else bmp.compress(Bitmap.CompressFormat.WEBP, quality, bos);
        } else {
            bmp.compress(Bitmap.CompressFormat.JPEG, quality, bos);
        }
        return bos.toByteArray();
    }

    private static Bitmap flattenWhite(Bitmap src) {
        int w = src.getWidth(), h = src.getHeight();
        Bitmap out = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(out);
        c.drawColor(0xFFFFFFFF);
        c.drawBitmap(src, 0, 0, null);
        return out;
    }

    private static Bitmap descramble(Bitmap src, int num) {
        if (num <= 1 || src == null) return src;
        int w = src.getWidth(), h = src.getHeight();
        if (h < num) return src;
        Bitmap dst = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Canvas cv = new Canvas(dst);
        int over = h % num, base = h / num;
        for (int i = 0; i < num; i++) {
            int move = base, ySrc = h - move * (i + 1) - over, yDst = move * i;
            if (i == 0) move += over; else yDst += over;
            if (move <= 0) continue;
            Rect r1 = new Rect(0, ySrc, w, ySrc + move);
            Rect r2 = new Rect(0, yDst, w, yDst + move);
            cv.drawBitmap(src, r1, r2, null);
        }
        return dst;
    }

    private static void applyHeaders(HttpURLConnection conn, JSONObject headers) {
        if (headers == null) return;
        java.util.Iterator<String> it = headers.keys();
        while (it.hasNext()) {
            String k = it.next();
            String lk = k.toLowerCase(Locale.ROOT);
            if (lk.equals("host") || lk.equals("content-length") || lk.equals("connection") || lk.equals("accept-encoding")) continue;
            conn.setRequestProperty(k, headers.optString(k));
        }
    }

    /** GET 原图字节；成功返回 200 响应内容，失败断开连接（避免坏连接留在池里） */
    private static byte[] fetchImageUrl(String url, JSONObject headers, int timeout) throws Exception {
        HttpURLConnection conn = null;
        try {
            if (!(url.startsWith("https://") || url.startsWith("http://"))) throw new Exception("不支持的地址");
            conn = (HttpURLConnection) new URL(url).openConnection();
            conn.setInstanceFollowRedirects(true);
            conn.setConnectTimeout(6000);
            conn.setReadTimeout(timeout);
            conn.setUseCaches(false);
            conn.setRequestProperty("Accept-Encoding", "identity");
            applyHeaders(conn, headers);
            int status = conn.getResponseCode();
            if (status != 200) throw new IOException("HTTP " + status);
            InputStream in = conn.getInputStream();
            try {
                ByteArrayOutputStream bos = new ByteArrayOutputStream(131072);
                byte[] buf = new byte[32768];
                int n;
                while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
                byte[] data = bos.toByteArray();
                if (data.length < 200) throw new IOException("图片数据为空");
                return data;
            } finally { try { in.close(); } catch (Throwable ignored) { } }
        } catch (Throwable t) {
            try { if (conn != null) conn.disconnect(); } catch (Throwable ignored) { }
            if (t instanceof Exception) throw (Exception) t;
            throw new Exception(String.valueOf(t.getMessage()));
        }
    }

    private static void prunePreviews(File dir, int maxFiles) {
        try {
            File[] list = dir.listFiles();
            if (list == null || list.length <= maxFiles) return;
            final java.util.HashMap<File, Long> mtimes = new java.util.HashMap<>();
            for (File f : list) mtimes.put(f, f.lastModified());
            Arrays.sort(list, new Comparator<File>() {
                @Override public int compare(File a, File b) {
                    long x = mtimes.get(a), y = mtimes.get(b);
                    return x < y ? -1 : (x == y ? 0 : 1);
                }
            });
            int keep = (int) (maxFiles * 0.6);
            for (int i = 0; i < list.length - keep; i++) {
                if (list[i].isFile()) {
                    //noinspection ResultOfMethodCallIgnored
                    list[i].delete();
                }
            }
        } catch (Throwable ignored) { }
    }

    /**
     * mode=cover    ：取原图字节写 dest（不做图片解码）
     * mode=preview  ：取图 → 去乱序 → JPEG(quality) 写入 dest（观看预览缓存）
     * mode=download ：取图 → 去乱序 → 按 suffix 转码写入 dest（下载）
     * 返回 {ok:true, path, url, bytes, ms} 或 {ok:false, error}
     */
    @JavascriptInterface
    public String imageOp(String reqJson) {
        JSONObject out = new JSONObject();
        long t0 = System.currentTimeMillis();
        try {
            JSONObject req = new JSONObject(reqJson);
            String mode = req.optString("mode", "preview");
            JSONArray urls = req.optJSONArray("urls");
            JSONObject headers = req.optJSONObject("headers");
            String pid = req.optString("pid", "");
            String filename = req.optString("filename", "");
            String dest = req.optString("dest", "");
            int timeout = req.optInt("timeout", 20000);
            int quality = Math.max(30, Math.min(100, req.optInt("quality", 86)));
            if (dest.isEmpty()) throw new Exception("缺少输出路径");
            File f = resolve(dest);
            String suffix = req.optString("suffix", ".jpg");
            byte[] raw = null;
            String lastErr = "";
            String cdnHost = "";
            if (urls != null) {
                for (int i = 0; i < urls.length(); i++) {
                    String u = urls.optString(i);
                    if (u == null || u.isEmpty()) continue;
                    try {
                        raw = fetchImageUrl(u, headers, timeout);
                        try { cdnHost = new URL(u).getHost(); } catch (Throwable ignored) { }
                        break;
                    }
                    catch (Throwable te) { lastErr = te.getClass().getSimpleName() + ": " + String.valueOf(te.getMessage()); }
                }
            }
            if (raw == null) throw new Exception("图床请求失败: " + lastErr);
            File parent = f.getParentFile();
            if (parent != null && !parent.exists()) parent.mkdirs();
            byte[] data;
            if ("cover".equals(mode)) {
                data = raw;
                FileOutputStream fo = new FileOutputStream(f, false);
                try { fo.write(data); } finally { fo.close(); }
            } else {
                Bitmap src = BitmapFactory.decodeByteArray(raw, 0, raw.length);
                if (src == null) throw new Exception("图片解码失败");
                int num = scrambleNum(pid, filename);
                Bitmap work = descramble(src, num);
                Bitmap flat = null;
                Bitmap toEncode = work;
                try {
                    if (!".png".equalsIgnoreCase(suffix)) { flat = flattenWhite(work); toEncode = flat; }
                    data = encodeBitmap(toEncode, suffix, quality);
                } finally {
                    try { if (flat != null && flat != work) flat.recycle(); } catch (Throwable ignored) { }
                    try { if (work != src) work.recycle(); } catch (Throwable ignored) { }
                    try { src.recycle(); } catch (Throwable ignored) { }
                }
                File tmp = new File(f.getAbsolutePath() + ".tmp");
                FileOutputStream fo = new FileOutputStream(tmp, false);
                try { fo.write(data); } finally { fo.close(); }
                if (f.exists()) {
                    //noinspection ResultOfMethodCallIgnored
                    f.delete();
                }
                if (!tmp.renameTo(f)) {
                    copyFile(tmp, f);
                    //noinspection ResultOfMethodCallIgnored
                    tmp.delete();
                }
                if ("preview".equals(mode)) {
                    File pdir = f.getParentFile();
                    if (pdir != null && opCount.incrementAndGet() % 40 == 0) prunePreviews(pdir, 1500);
                }
            }
            out.put("ok", true);
            out.put("path", f.getAbsolutePath());
            out.put("url", "/__img?p=" + URLEncoder.encode(f.getAbsolutePath(), "UTF-8"));
            out.put("cdn", cdnHost);
            out.put("bytes", f.length());
            out.put("ms", System.currentTimeMillis() - t0);
            return out.toString();
        } catch (Throwable t) {
            try {
                out.put("ok", false);
                out.put("error", t.getClass().getSimpleName() + ": " + String.valueOf(t.getMessage()));
                out.put("ms", System.currentTimeMillis() - t0);
                return out.toString();
            } catch (Throwable ignored) { return "{\"ok\":false,\"error\":\"image op failed\"}"; }
        }
    }

    /** 代发 HTTPS 请求：返回 {status, b64, setCookies} 或 {error} */
    public String proxy(String reqJson) {
        HttpURLConnection conn = null;
        try {
            JSONObject req = new JSONObject(reqJson);
            String url = req.getString("url");
            if (!(url.startsWith("https://") || url.startsWith("http://127.0.0.1"))) throw new Exception("不支持的地址");
            String method = req.optString("method", "GET");
            int timeout = req.optInt("timeout", 15000);
            int connectTimeout = req.optInt("connect_timeout", Math.min(timeout, 6000));
            conn = (HttpURLConnection) new URL(url).openConnection();
            conn.setInstanceFollowRedirects(true);
            conn.setConnectTimeout(connectTimeout);
            conn.setReadTimeout(timeout);
            conn.setUseCaches(false);
            conn.setRequestProperty("Accept-Encoding", "identity");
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
            // 失败时断开，避免坏连接留在池里；成功路径不断开，让 HttpURLConnection 复用 keep-alive 连接
            try { if (conn != null) conn.disconnect(); } catch (Throwable ignored) { }
            try {
                JSONObject o = new JSONObject();
                o.put("error", t.getClass().getSimpleName() + ": " + String.valueOf(t.getMessage()));
                return o.toString();
            } catch (Throwable ignored) { return "{\"error\":\"proxy failed\"}"; }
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
