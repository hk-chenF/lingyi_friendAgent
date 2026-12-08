package com.aicompanion.mobile;

import android.os.Bundle;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        // 本地插件：主动呼唤前台服务桥（须在 super.onCreate 之前注册）
        registerPlugin(ProactiveMonitorPlugin.class);
        super.onCreate(savedInstanceState);
        // 语音对话录音（WebView getUserMedia）：Capacitor 7 的 BridgeWebChromeClient
        // 已内置 onPermissionRequest 处理（自动申请 RECORD_AUDIO 并放行 AUDIO_CAPTURE），
        // 前提是清单声明 RECORD_AUDIO + MODIFY_AUDIO_SETTINGS，无需额外覆写。
    }
}
