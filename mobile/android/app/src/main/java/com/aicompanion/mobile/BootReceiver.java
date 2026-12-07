package com.aicompanion.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import androidx.core.content.ContextCompat;

/**
 * 开机 / 应用更新后恢复前台服务（仅当仍保存着登录 token）。
 * BOOT_COMPLETED 属于系统豁免场景，允许从后台启动前台服务。
 */
public class BootReceiver extends BroadcastReceiver {

    @Override
    public void onReceive(Context context, Intent intent) {
        String action = intent.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(action)
                && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) {
            return;
        }
        MonitorStore store = new MonitorStore(context);
        if (store.token().isEmpty() || store.apiBase().isEmpty()) return;
        ContextCompat.startForegroundService(context, new Intent(context, ProactiveService.class));
    }
}
