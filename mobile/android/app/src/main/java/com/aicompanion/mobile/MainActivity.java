package com.aicompanion.mobile;

import android.os.Bundle;
import android.view.View;

import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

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

        // 软键盘遮挡修复：Android 15 强制 edge-to-edge 后 windowSoftInputMode=adjustResize
        // 失效，键盘直接盖住 WebView 底部输入框。改为监听 IME insets，键盘弹出时给内容视图
        // 加等高 padding（等效 resize 下推输入框），收起时清零。API < 30 查不到 ime insets
        //（恒为 0/不可见），低版本仍走系统 adjustResize，本监听无副作用。
        // 注：CapacitorWebView 的 insets 监听仅在 adjustMarginsForEdgeToEdge≠disable 时注册，
        // 默认关闭，与这里的 android.R.id.content 监听不冲突。
        View content = findViewById(android.R.id.content);
        ViewCompat.setOnApplyWindowInsetsListener(content, (v, windowInsets) -> {
            int bottom = windowInsets.isVisible(WindowInsetsCompat.Type.ime())
                ? windowInsets.getInsets(WindowInsetsCompat.Type.ime()).bottom
                : 0;
            if (v.getPaddingBottom() != bottom) {
                v.setPadding(0, 0, 0, bottom);
            }
            return windowInsets;
        });
    }
}
