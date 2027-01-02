package com.jmcomic.mobile;

import android.content.res.AssetManager;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadFactory;

/**
 * 仅监听 127.0.0.1 的极简 HTTP 服务：
 *   GET  /...        → assets/ui 下的静态文件（界面）
 *   POST /__proxy    → 由 NativeBridge 代发 HTTPS 请求（绕过 WebView CORS，统一网络出口）
 */
public class LocalServer {
    private final AssetManager assets;
    private final NativeBridge bridge;
    private ServerSocket socket;
    private Thread acceptThread;
    private ExecutorService pool;
    private volatile boolean running = false;

    public LocalServer(AssetManager assets, NativeBridge bridge) {
        this.assets = assets;
        this.bridge = bridge;
    }

    public void start() {
        try {
            socket = new ServerSocket(0, 32, InetAddress.getByName("127.0.0.1"));
        } catch (IOException e) {
            throw new IllegalStateException("无法启动本地服务: " + e.getMessage());
        }
        pool = Executors.newCachedThreadPool(new ThreadFactory() {
            @Override public Thread newThread(Runnable r) { Thread t = new Thread(r, "jm-http"); t.setDaemon(true); return t; }
        });
        running = true;
        acceptThread = new Thread(new Runnable() {
            @Override public void run() {
                while (running) {
                    try {
                        final Socket s = socket.accept();
                        pool.submit(new Runnable() { @Override public void run() { handle(s); } });
                    } catch (IOException e) {
                        if (!running) break;
                    }
                }
            }
        }, "jm-accept");
        acceptThread.setDaemon(true);
        acceptThread.start();
    }

    public int getPort() { return socket == null ? 0 : socket.getLocalPort(); }

    public void stop() {
        running = false;
        try { if (socket != null) socket.close(); } catch (IOException ignored) { }
        try { if (pool != null) pool.shutdownNow(); } catch (Throwable ignored) { }
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        int c;
        while ((c = in.read()) != -1) {
            if (c == '\n') break;
            if (c != '\r') bos.write(c);
        }
        if (c == -1 && bos.size() == 0) return null;
        return new String(bos.toByteArray(), StandardCharsets.UTF_8);
    }

    private void handle(Socket sock) {
        try {
            sock.setSoTimeout(60000);
            InputStream in = new BufferedInputStream(sock.getInputStream(), 16384);
            String requestLine = readLine(in);
            if (requestLine == null || requestLine.isEmpty()) { sock.close(); return; }
            String[] parts = requestLine.split(" ");
            String method = parts.length > 0 ? parts[0] : "GET";
            String target = parts.length > 1 ? parts[1] : "/";
            int contentLength = 0;
            String line;
            while ((line = readLine(in)) != null && !line.isEmpty()) {
                int idx = line.indexOf(':');
                if (idx > 0) {
                    String k = line.substring(0, idx).trim().toLowerCase(Locale.ROOT);
                    if (k.equals("content-length")) {
                        try { contentLength = Integer.parseInt(line.substring(idx + 1).trim()); } catch (NumberFormatException ignored) { }
                    }
                }
            }
            if (method.equals("POST")) {
                byte[] body = new byte[contentLength];
                int off = 0;
                while (off < contentLength) {
                    int n = in.read(body, off, contentLength - off);
                    if (n < 0) break;
                    off += n;
                }
                String reqText = new String(body, 0, off, StandardCharsets.UTF_8);
                if (target.startsWith("/__proxy")) {
                    String resp = bridge.proxy(reqText);
                    send(sock.getOutputStream(), 200, "application/json; charset=utf-8", resp.getBytes(StandardCharsets.UTF_8));
                } else if (target.startsWith("/__op")) {
                    String resp = bridge.imageOp(reqText);
                    send(sock.getOutputStream(), 200, "application/json; charset=utf-8", resp.getBytes(StandardCharsets.UTF_8));
                } else {
                    send(sock.getOutputStream(), 404, "text/plain; charset=utf-8", "not found".getBytes(StandardCharsets.UTF_8));
                }
                return;
            }
            // GET /__img?p=... 或 /__local?p=...  → 应用目录内的图片文件（观看预览缓存 / 本地已下载漫画）
            if (target.startsWith("/__img") || target.startsWith("/__local")) {
                String filePath = queryParam(target, "p");
                File f = bridge.localFile(filePath);
                if (f == null) {
                    send(sock.getOutputStream(), 404, "text/plain; charset=utf-8", "not found".getBytes(StandardCharsets.UTF_8));
                    return;
                }
                byte[] data = readFile(f);
                send(sock.getOutputStream(), 200, mimeOf(f.getName()), data, "private, max-age=86400");
                return;
            }
            // GET 静态资源
            String path = target;
            int q = path.indexOf('?');
            if (q >= 0) path = path.substring(0, q);
            if (path.equals("/")) path = "/index.html";
            if (path.contains("..")) { send(sock.getOutputStream(), 403, "text/plain", "forbidden".getBytes(StandardCharsets.UTF_8)); return; }
            String assetPath = "ui" + path;
            InputStream is = null;
            try { is = assets.open(assetPath); } catch (IOException e) { is = null; }
            if (is == null) {
                send(sock.getOutputStream(), 404, "text/plain; charset=utf-8", "not found".getBytes(StandardCharsets.UTF_8));
                return;
            }
            byte[] data;
            try {
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                byte[] buf = new byte[16384];
                int n;
                while ((n = is.read(buf)) > 0) bos.write(buf, 0, n);
                data = bos.toByteArray();
            } finally { try { is.close(); } catch (IOException ignored) { } }
            send(sock.getOutputStream(), 200, mimeOf(path), data);
        } catch (Throwable ignored) {
        } finally {
            try { sock.close(); } catch (IOException ignored) { }
        }
    }

    private static String queryParam(String target, String key) {
        try {
            int q = target.indexOf('?');
            if (q < 0) return "";
            String query = target.substring(q + 1);
            for (String kv : query.split("&")) {
                int eq = kv.indexOf('=');
                String k = eq >= 0 ? kv.substring(0, eq) : kv;
                if (k.equals(key)) {
                    String v = eq >= 0 ? kv.substring(eq + 1) : "";
                    return URLDecoder.decode(v, "UTF-8");
                }
            }
        } catch (Throwable ignored) { }
        return "";
    }

    private static byte[] readFile(File f) throws IOException {
        FileInputStream fis = new FileInputStream(f);
        try {
            ByteArrayOutputStream bos = new ByteArrayOutputStream((int) Math.max(1024, f.length()));
            byte[] buf = new byte[32768];
            int n;
            while ((n = fis.read(buf)) > 0) bos.write(buf, 0, n);
            return bos.toByteArray();
        } finally { try { fis.close(); } catch (IOException ignored) { } }
    }

    private static String mimeOf(String path) {
        String p = path.toLowerCase(Locale.ROOT);
        if (p.endsWith(".html")) return "text/html; charset=utf-8";
        if (p.endsWith(".css")) return "text/css; charset=utf-8";
        if (p.endsWith(".js")) return "application/javascript; charset=utf-8";
        if (p.endsWith(".json")) return "application/json; charset=utf-8";
        if (p.endsWith(".png")) return "image/png";
        if (p.endsWith(".jpg") || p.endsWith(".jpeg")) return "image/jpeg";
        if (p.endsWith(".webp")) return "image/webp";
        if (p.endsWith(".gif")) return "image/gif";
        if (p.endsWith(".bmp")) return "image/bmp";
        if (p.endsWith(".svg")) return "image/svg+xml";
        if (p.endsWith(".ico")) return "image/x-icon";
        if (p.endsWith(".woff2")) return "font/woff2";
        return "application/octet-stream";
    }

    private static void send(OutputStream os, int status, String contentType, byte[] body) throws IOException {
        send(os, status, contentType, body, "no-store");
    }

    private static void send(OutputStream os, int status, String contentType, byte[] body, String cacheControl) throws IOException {
        String head = "HTTP/1.1 " + status + (status == 200 ? " OK" : " ERR") + "\r\n"
                + "Content-Type: " + contentType + "\r\n"
                + "Content-Length: " + body.length + "\r\n"
                + "Cache-Control: " + cacheControl + "\r\n"
                + "Connection: close\r\n\r\n";
        os.write(head.getBytes(StandardCharsets.UTF_8));
        os.write(body);
        os.flush();
    }
}
