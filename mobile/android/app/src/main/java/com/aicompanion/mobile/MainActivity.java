package com.aicompanion.mobile;

import android.Manifest;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.webkit.PermissionRequest;

import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.getcapacitor.BridgeActivity;
import com.getcapacitor.BridgeWebChromeClient;

public class MainActivity extends BridgeActivity {

    private static final int REQ_RECORD_AUDIO = 7101;

    /** 等用户同意系统麦克风权限后，放行对应的 WebView getUserMedia 请求 */
    private PermissionRequest pendingAudioRequest;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        // 本地插件：主动呼唤前台服务桥（须在 super.onCreate 之前注册）
        registerPlugin(ProactiveMonitorPlugin.class);
        super.onCreate(savedInstanceState);
        // 语音对话录音（JS 端 navigator.mediaDevices.getUserMedia）：
        // WebView 默认拒绝 PermissionRequest，这里对「仅麦克风」请求先确保
        // Android 运行时权限 RECORD_AUDIO 已授予再放行。
        getBridge().getWebView().setWebChromeClient(
                new BridgeWebChromeClient(getBridge()) {
                    @Override
                    public void onPermissionRequest(PermissionRequest request) {
                        if (isMicrophoneOnly(request)) {
                            if (ContextCompat.checkSelfPermission(
                                            MainActivity.this, Manifest.permission.RECORD_AUDIO)
                                    == PackageManager.PERMISSION_GRANTED) {
                                request.grant(request.getResources());
                            } else {
                                pendingAudioRequest = request;
                                ActivityCompat.requestPermissions(
                                        MainActivity.this,
                                        new String[] {Manifest.permission.RECORD_AUDIO},
                                        REQ_RECORD_AUDIO);
                            }
                        } else {
                            super.onPermissionRequest(request);
                        }
                    }
                });
    }

    /** 仅申请音频采集（排除摄像头/定位等其它资源，避免一并放行） */
    private static boolean isMicrophoneOnly(PermissionRequest request) {
        String[] resources = request.getResources();
        if (resources == null || resources.length == 0) return false;
        for (String resource : resources) {
            if (!PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)) return false;
        }
        return true;
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_RECORD_AUDIO && pendingAudioRequest != null) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                pendingAudioRequest.grant(pendingAudioRequest.getResources());
            } else {
                pendingAudioRequest.deny();
            }
            pendingAudioRequest = null;
        }
    }
}