package com.aicompanion.mobile;

import android.os.Bundle;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        // 本地插件：主动呼唤前台服务桥（须在 super.onCreate 之前注册）
        registerPlugin(ProactiveMonitorPlugin.class);
        super.onCreate(savedInstanceState);
    }
}
