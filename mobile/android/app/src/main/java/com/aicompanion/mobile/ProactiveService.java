package com.aicompanion.mobile;

import android.app.ActivityManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.PowerManager;
import android.util.Log;

import androidx.annotation.Nullable;
import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * 主动呼唤前台服务：App 退后台 / 锁屏后仍每 30s 轮询服务器，
 * 发现零一的新呼唤时弹系统通知；语音开关开启则调 /tts/synthesize 合成并朗读。
 *
 * 与 WebView 内 JS 轮询（ChatApp.tsx）的分工：
 * - App 在前台：JS 轮询负责页内横幅提醒，本服务发现新呼唤只登记不弹（避免重复）
 * - App 在后台：本服务弹系统通知 + 语音朗读（JS 定时器已被 WebView 挂起）
 *
 * 配置（apiBase/token/voiceOn）由 JS 侧经 ProactiveMonitorPlugin 写入 MonitorStore，
 * 每轮轮询实时读取，语音开关切换无需重启服务。
 */
public class ProactiveService extends android.app.Service {

    static final String TAG = "ProactiveService";

    /** 与前端 POLL_INTERVAL_MS 一致 */
    private static final long POLL_INTERVAL_MS = 30_000L;

    private static final String CHANNEL_MONITOR = "monitor";      // 常驻通知（低打扰）
    private static final String CHANNEL_INVITATION = "invitation"; // 呼唤提醒（响铃/振动）
    private static final int NOTIF_SERVICE_ID = 1;

    private MonitorStore store;
    private HandlerThread workerThread;
    private Handler worker;
    private PowerManager.WakeLock wakeLock;

    private final Runnable pollRunnable = new Runnable() {
        @Override
        public void run() {
            try {
                pollOnce();
            } catch (Throwable t) {
                Log.w(TAG, "poll failed", t); // 网络抖动等：静默跳过本轮
            }
            worker.postDelayed(this, POLL_INTERVAL_MS);
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        store = new MonitorStore(this);
        createNotificationChannels();
        workerThread = new HandlerThread("proactive-monitor");
        workerThread.start();
        worker = new Handler(workerThread.getLooper());
        PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "aicompanion::proactive");
        wakeLock.setReferenceCounted(false);
    }

    @Override
    public int onStartCommand(@Nullable Intent intent, int flags, int startId) {
        startAsForeground();
        if (store.token().isEmpty() || store.apiBase().isEmpty()) {
            // 未登录 / 已登出：不轮询
            stopSelf();
            return START_NOT_STICKY;
        }
        worker.removeCallbacks(pollRunnable);
        worker.post(pollRunnable);
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        worker.removeCallbacks(pollRunnable);
        workerThread.quitSafely();
        if (wakeLock.isHeld()) wakeLock.release();
        super.onDestroy();
    }

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void startAsForeground() {
        Notification notification = new NotificationCompat.Builder(this, CHANNEL_MONITOR)
                .setContentTitle(getString(R.string.app_name) + " 正在留意新消息")
                .setContentText("零一找你时会第一时间提醒你")
                .setSmallIcon(R.drawable.ic_notification)
                .setOngoing(true)
                .setSilent(true)
                .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
                .setContentIntent(mainActivityIntent())
                .build();
        // specialUse：陪伴类消息监听不属于系统预定义类型；dataSync 在 Android 15 有 6h/日限时。
        // Android 14 以下平台不认识该类型位，直接走两参 startForeground（类型声明在 manifest 里被忽略）
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            ServiceCompat.startForeground(
                    this, NOTIF_SERVICE_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(NOTIF_SERVICE_ID, notification);
        }
    }

    // ── 轮询与提醒 ──────────────────────────────────────────────

    private void pollOnce() throws Exception {
        wakeLock.acquire(90_000L); // 兜底超时，防泄漏
        try {
            String apiBase = store.apiBase();
            String token = store.token();
            HttpURLConnection conn = openConnection(apiBase + "/api/v1/proactive/invitations?status=pending", "GET");
            conn.setRequestProperty("Authorization", "Bearer " + token);

            int status = conn.getResponseCode();
            if (status == 401) {
                // token 过期：停止服务并清除，等用户重新登录后由 JS 侧再次 start
                Log.i(TAG, "401 unauthorized, stop service");
                store.clearAll();
                stopSelf();
                return;
            }
            if (status != 200) {
                conn.disconnect();
                return; // 其他错误：跳过本轮
            }

            byte[] body = readAll(conn.getInputStream());
            conn.disconnect();

            JSONArray items = new JSONArray(new String(body, StandardCharsets.UTF_8));
            Set<String> seen = store.seenIds();
            List<JSONObject> fresh = new ArrayList<>();
            for (int i = 0; i < items.length(); i++) {
                JSONObject item = items.getJSONObject(i);
                String id = item.optString("id");
                if (id.isEmpty() || seen.contains(id)) continue;
                seen.add(id);
                fresh.add(item);
            }
            store.saveSeenIds(seen);

            if (!store.seenInitialized()) {
                // 首轮只登记不提醒（与前端 seenInvitationIds 语义一致）
                store.setSeenInitialized(true);
                return;
            }
            if (fresh.isEmpty() || isAppInForeground()) return;

            for (JSONObject item : fresh) {
                String content = item.optString("content");
                String personaName = store.personaName();
                if (content.isEmpty()) continue;
                postInvitationNotification(item.optString("id"), personaName, content);
                if (store.voiceOn()) speak(personaName, content);
            }
        } finally {
            if (wakeLock.isHeld()) wakeLock.release();
        }
    }

    private void postInvitationNotification(String invitationId, String personaName, String content) {
        String body = content.length() > 100 ? content.substring(0, 100) + "…" : content;
        Notification notification = new NotificationCompat.Builder(this, CHANNEL_INVITATION)
                .setContentTitle(personaName)
                .setContentText(body)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(content))
                .setSmallIcon(R.drawable.ic_notification)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_MESSAGE)
                .setAutoCancel(true)
                .setContentIntent(mainActivityIntent())
                .build();
        int id = NOTIF_SERVICE_ID + 1 + (invitationId.isEmpty() ? 0 : invitationId.hashCode() & 0xFFFF);
        getSystemService(NotificationManager.class).notify(id, notification);
    }

    /** 合成并朗读一条呼唤（阻塞直到播完；在 worker 线程调用） */
    private void speak(String personaName, String content) {
        HttpURLConnection conn = null;
        MediaPlayer player = null;
        AudioManager audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        AudioFocusRequest focusRequest = null;
        AudioManager.OnAudioFocusChangeListener focusListener = focusChange -> { /* 短暂持有，不响应闪避 */ };
        try {
            conn = openConnection(store.apiBase() + "/api/v1/tts/synthesize", "POST");
            conn.setRequestProperty("Authorization", "Bearer " + store.token());
            conn.setRequestProperty("Content-Type", "application/json");
            conn.setDoOutput(true);
            JSONObject payload = new JSONObject();
            payload.put("text", content);
            try (OutputStream out = conn.getOutputStream()) {
                out.write(payload.toString().getBytes(StandardCharsets.UTF_8));
            }
            if (conn.getResponseCode() != 200) return; // 合成失败只弹通知不朗读

            byte[] wav = readAll(conn.getInputStream());
            File file = new File(getCacheDir(), "proactive_tts.wav");
            try (FileOutputStream fos = new FileOutputStream(file)) {
                fos.write(wav);
            }

            // 音频焦点：拿不到（通话中等）就跳过朗读，通知已经弹出
            AudioAttributes attrs = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build();
            int focusResult;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                        .setAudioAttributes(attrs)
                        .setOnAudioFocusChangeListener(focusListener, worker)
                        .build();
                focusResult = audioManager.requestAudioFocus(focusRequest);
            } else {
                focusResult = audioManager.requestAudioFocus(
                        focusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK);
            }
            if (focusResult != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) return;

            player = new MediaPlayer();
            player.setAudioAttributes(attrs);
            player.setDataSource(file.getAbsolutePath());
            CountDownLatch finished = new CountDownLatch(1);
            player.setOnCompletionListener(mp -> finished.countDown());
            player.setOnErrorListener((mp, what, extra) -> {
                finished.countDown();
                return true;
            });
            player.prepare();
            player.start();
            finished.await(3, TimeUnit.MINUTES); // 阻塞 worker 直到播完，多条呼唤顺序朗读
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (Exception e) {
            Log.w(TAG, "speak failed", e);
        } finally {
            if (player != null) player.release();
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && focusRequest != null) {
                audioManager.abandonAudioFocusRequest(focusRequest);
            } else {
                audioManager.abandonAudioFocus(focusListener);
            }
            if (conn != null) conn.disconnect();
        }
    }

    // ── 工具 ────────────────────────────────────────────────────

    /** WebView 可见 = App 在前台（前台服务本身不会让 importance 达到 FOREGROUND） */
    private boolean isAppInForeground() {
        ActivityManager.RunningAppProcessInfo info = new ActivityManager.RunningAppProcessInfo();
        ActivityManager.getMyMemoryState(info);
        return info.importance == ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND;
    }

    private PendingIntent mainActivityIntent() {
        Intent intent = new Intent(this, MainActivity.class);
        intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) flags |= PendingIntent.FLAG_IMMUTABLE;
        return PendingIntent.getActivity(this, 0, intent, flags);
    }

    private HttpURLConnection openConnection(String url, String method) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setRequestMethod(method);
        conn.setConnectTimeout(15_000);
        conn.setReadTimeout(60_000); // TTS 合成较慢
        return conn;
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        byte[] chunk = new byte[8192];
        int read;
        while ((read = in.read(chunk)) != -1) buffer.write(chunk, 0, read);
        in.close();
        return buffer.toByteArray();
    }

    private void createNotificationChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager manager = getSystemService(NotificationManager.class);

        NotificationChannel monitor = new NotificationChannel(
                CHANNEL_MONITOR, "后台守护", NotificationManager.IMPORTANCE_LOW);
        monitor.setDescription("保持与服务器的连接，留意零一的新消息");
        monitor.setShowBadge(false);
        manager.createNotificationChannel(monitor);

        NotificationChannel invitation = new NotificationChannel(
                CHANNEL_INVITATION, "零一的消息", NotificationManager.IMPORTANCE_HIGH);
        invitation.setDescription("零一主动找你时的提醒");
        invitation.enableVibration(true);
        manager.createNotificationChannel(invitation);
    }
}
