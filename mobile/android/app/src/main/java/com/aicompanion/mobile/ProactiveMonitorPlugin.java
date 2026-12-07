package com.aicompanion.mobile;

import android.Manifest;
import android.content.Intent;
import android.os.Build;

import androidx.core.content.ContextCompat;

import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;

/**
 * JS ↔ 前台服务的桥（window.Capacitor.Plugins.ProactiveMonitor，见 mobile/src/lib/native.ts）：
 * - start：保存 apiBase/token/voiceOn 并拉起 ProactiveService
 * - stop：停止服务并清除保存的凭证
 * - updateConfig：部分更新配置（服务每轮轮询实时读取，无需重启）
 * - requestPermissions：Android 13+ 申请通知权限
 */
@CapacitorPlugin(
        name = "ProactiveMonitor",
        permissions = {
                @Permission(strings = {Manifest.permission.POST_NOTIFICATIONS}, alias = ProactiveMonitorPlugin.NOTIFY_ALIAS)
        }
)
public class ProactiveMonitorPlugin extends Plugin {

    static final String NOTIFY_ALIAS = "notifications";

    @PluginMethod
    public void start(PluginCall call) {
        String apiBase = call.getString("apiBase");
        String token = call.getString("token");
        if (apiBase == null || apiBase.isEmpty() || token == null || token.isEmpty()) {
            call.reject("apiBase 与 token 必填");
            return;
        }
        MonitorStore store = new MonitorStore(getContext());
        store.saveConfig(apiBase, token, call.getBoolean("voiceOn"), call.getString("personaName"));
        // 重新登录/换号：新一轮 pending 从当前状态重新登记
        store.setSeenInitialized(false);
        ContextCompat.startForegroundService(getContext(), new Intent(getContext(), ProactiveService.class));
        call.resolve();
    }

    @PluginMethod
    public void stop(PluginCall call) {
        getContext().stopService(new Intent(getContext(), ProactiveService.class));
        new MonitorStore(getContext()).clearAll();
        call.resolve();
    }

    @PluginMethod
    public void updateConfig(PluginCall call) {
        new MonitorStore(getContext()).saveConfig(
                call.getString("apiBase"),
                call.getString("token"),
                call.getBoolean("voiceOn"),
                call.getString("personaName"));
        call.resolve();
    }

    @PluginMethod
    public void requestPermissions(PluginCall call) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            JSObject result = new JSObject();
            result.put("granted", true); // 13 以下通知权限默认授予
            call.resolve(result);
            return;
        }
        if (getPermissionState(NOTIFY_ALIAS) == PermissionState.GRANTED) {
            JSObject result = new JSObject();
            result.put("granted", true);
            call.resolve(result);
            return;
        }
        requestPermissionForAlias(NOTIFY_ALIAS, call, "notifyPermissionResult");
    }

    @PermissionCallback
    private void notifyPermissionResult(PluginCall call) {
        JSObject result = new JSObject();
        result.put("granted", getPermissionState(NOTIFY_ALIAS) == PermissionState.GRANTED);
        call.resolve(result);
    }
}
