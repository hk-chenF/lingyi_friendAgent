package com.aicompanion.mobile;

import android.content.Context;
import android.content.SharedPreferences;

import java.util.HashSet;
import java.util.Set;

/**
 * 前台服务的配置与去重状态持久化（SharedPreferences）。
 * JS 侧登录后写入 apiBase/token/voiceOn；服务每轮轮询直接读取，
 * 语音开关等变化无需重启服务即可生效。
 */
final class MonitorStore {

    static final String PREFS_NAME = "proactive_monitor";

    private static final String KEY_API_BASE = "api_base";
    private static final String KEY_TOKEN = "token";
    private static final String KEY_VOICE_ON = "voice_on";
    private static final String KEY_PERSONA_NAME = "persona_name";
    private static final String KEY_SEEN_IDS = "seen_ids";
    private static final String KEY_SEEN_INIT = "seen_init";

    private final SharedPreferences prefs;

    MonitorStore(Context context) {
        prefs = context.getApplicationContext().getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    String apiBase() {
        return prefs.getString(KEY_API_BASE, "");
    }

    String token() {
        return prefs.getString(KEY_TOKEN, "");
    }

    boolean voiceOn() {
        return prefs.getBoolean(KEY_VOICE_ON, true);
    }

    String personaName() {
        return prefs.getString(KEY_PERSONA_NAME, "零一");
    }

    /** 各项为 null 表示不更新（部分更新语义，与 JS updateConfig 对齐）。 */
    void saveConfig(String apiBase, String token, Boolean voiceOn, String personaName) {
        SharedPreferences.Editor editor = prefs.edit();
        if (apiBase != null) editor.putString(KEY_API_BASE, apiBase);
        if (token != null) editor.putString(KEY_TOKEN, token);
        if (voiceOn != null) editor.putBoolean(KEY_VOICE_ON, voiceOn);
        if (personaName != null) editor.putString(KEY_PERSONA_NAME, personaName);
        editor.apply();
    }

    Set<String> seenIds() {
        return new HashSet<>(prefs.getStringSet(KEY_SEEN_IDS, new HashSet<>()));
    }

    void saveSeenIds(Set<String> ids) {
        prefs.edit().putStringSet(KEY_SEEN_IDS, new HashSet<>(ids)).apply();
    }

    /** 首轮轮询是否已完成登记（首轮只登记不提醒，避免刚登录把历史 pending 全弹一遍） */
    boolean seenInitialized() {
        return prefs.getBoolean(KEY_SEEN_INIT, false);
    }

    void setSeenInitialized(boolean value) {
        prefs.edit().putBoolean(KEY_SEEN_INIT, value).apply();
    }

    void clearAll() {
        prefs.edit().clear().apply();
    }
}
