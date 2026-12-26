package com.eonest.app;

import android.app.Activity;
import android.content.ContentValues;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.provider.MediaStore;
import android.widget.Toast;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Locale;

/** 1.3.17：把共享相册里的照片存进系统相册 */
public class PhotoSaver {

    /** 单张图片内存上限，避免恶意/异常响应把 App 内存吃光 */
    private static final int MAX_BYTES = 25 * 1024 * 1024;

    public static void save(final Activity act, final String url, final String token, final Handler ui) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                String msg;
                try {
                    byte[] data = fetch(url, token, 0);
                    if (data == null || data.length < 32) {
                        msg = "这张图没取到";
                    } else {
                        insert(act.getApplicationContext(), data);
                        msg = "已存进相册";
                    }
                } catch (Exception e) {
                    msg = "保存失败，换一张试试";
                }
                final String m = msg;
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        Toast.makeText(act, m, Toast.LENGTH_SHORT).show();
                    }
                });
            }
        }).start();
    }

    /** 只接受 http/https；origin 由初始 URL 决定，跨源重定向后不再附带 Bearer */
    private static String originOf(URL u) {
        String scheme = u.getProtocol().toLowerCase(Locale.ROOT);
        int port = u.getPort();
        if (port == -1) port = u.getDefaultPort();
        return scheme + "://" + u.getHost().toLowerCase(Locale.ROOT) + ":" + port;
    }

    private static URL httpUrl(String raw) throws Exception {
        URL u = new URL(raw);
        String scheme = u.getProtocol().toLowerCase(Locale.ROOT);
        if (!scheme.equals("http") && !scheme.equals("https")) {
            throw new IllegalArgumentException("unsupported scheme");
        }
        return u;
    }

    static byte[] fetch(String url, String token, int depth) throws Exception {
        URL first = httpUrl(url);
        return fetch(first, token, depth, originOf(first));
    }

    private static byte[] fetch(URL current, String token, int depth, String tokenOrigin) throws Exception {
        if (depth > 3) return null;
        HttpURLConnection c = (HttpURLConnection) current.openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(30000);
        c.setInstanceFollowRedirects(false);
        c.setRequestProperty("Accept", "image/*");
        // 只在原始同源请求上带登录凭证，重定向到第三方主机绝不携带
        if (token != null && !token.isEmpty() && tokenOrigin.equals(originOf(current))) {
            c.setRequestProperty("Authorization", "Bearer " + token);
        }
        try {
            int code = c.getResponseCode();
            if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                String loc = c.getHeaderField("Location");
                if (loc == null || loc.trim().isEmpty()) return null;
                URL next = new URL(current, loc);
                String scheme = next.getProtocol().toLowerCase(Locale.ROOT);
                if (!scheme.equals("http") && !scheme.equals("https")) return null;
                return fetch(next, token, depth + 1, tokenOrigin);
            }
            if (code != 200) return null;
            InputStream in = c.getInputStream();
            try {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                int n;
                int total = 0;
                while ((n = in.read(buf)) > 0) {
                    total += n;
                    if (total > MAX_BYTES) throw new IllegalStateException("image too large");
                    out.write(buf, 0, n);
                }
                return out.toByteArray();
            } finally {
                try { in.close(); } catch (Exception ignored) {}
            }
        } finally {
            c.disconnect();
        }
    }

    static void insert(Context ctx, byte[] data) throws Exception {
        String name = "eonest-" + System.currentTimeMillis() + ".jpg";
        Bitmap bmp = BitmapFactory.decodeByteArray(data, 0, data.length);
        String mime = "image/jpeg";
        if (bmp != null) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            bmp.compress(Bitmap.CompressFormat.JPEG, 92, bos);
            data = bos.toByteArray();
        }
        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues v = new ContentValues();
            v.put(MediaStore.Images.Media.DISPLAY_NAME, name);
            v.put(MediaStore.Images.Media.MIME_TYPE, mime);
            v.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/与安时册");
            v.put(MediaStore.Images.Media.IS_PENDING, 1);
            Uri u = ctx.getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
            if (u == null) throw new Exception("no uri");
            OutputStream os = ctx.getContentResolver().openOutputStream(u);
            try {
                os.write(data);
            } finally {
                os.close();
            }
            v.clear();
            v.put(MediaStore.Images.Media.IS_PENDING, 0);
            ctx.getContentResolver().update(u, v, null, null);
        } else {
            File dir = new File(Environment.getExternalStoragePublicDirectory(
                    Environment.DIRECTORY_PICTURES), "与安时册");
            if (!dir.exists()) dir.mkdirs();
            File f = new File(dir, name);
            FileOutputStream fos = new FileOutputStream(f);
            try {
                fos.write(data);
            } finally {
                fos.close();
            }
            ContentValues v = new ContentValues();
            v.put(MediaStore.Images.Media.DATA, f.getAbsolutePath());
            v.put(MediaStore.Images.Media.DISPLAY_NAME, name);
            v.put(MediaStore.Images.Media.MIME_TYPE, mime);
            ctx.getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
        }
    }
}
