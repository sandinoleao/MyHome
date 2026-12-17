package br.myhome.app

import android.content.Context

/** Servidor e sessão guardados no aparelho. */
class AppSettings(context: Context) {
    private val prefs = context.getSharedPreferences("settings", Context.MODE_PRIVATE)

    var serverUrl: String
        get() = prefs.getString("server_url", "") ?: ""
        set(v) = prefs.edit().putString("server_url", v.trim()).apply()

    /** Chave de API gerada no login (revogável no servidor, em Conta › Chaves de API). */
    var apiKey: String
        get() = prefs.getString("api_key", "") ?: ""
        set(v) = prefs.edit().putString("api_key", v.trim()).apply()

    var username: String
        get() = prefs.getString("username", "") ?: ""
        set(v) = prefs.edit().putString("username", v).apply()

    var displayName: String
        get() = prefs.getString("display_name", "") ?: ""
        set(v) = prefs.edit().putString("display_name", v).apply()

    var isAdmin: Boolean
        get() = prefs.getBoolean("is_admin", false)
        set(v) = prefs.edit().putBoolean("is_admin", v).apply()

    val loggedIn: Boolean get() = serverUrl.isNotBlank() && apiKey.isNotBlank()

    fun clearSession() {
        prefs.edit().remove("api_key").remove("display_name").remove("is_admin").apply()
    }

    companion object {
        const val DEFAULT_URL = "http://192.168.1.3:8099"
    }
}
