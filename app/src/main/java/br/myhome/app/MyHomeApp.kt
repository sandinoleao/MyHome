package br.myhome.app

import android.app.Application

/** Mantém configurações e dados do servidor vivos entre telas e rotações. */
class MyHomeApp : Application() {
    lateinit var settings: AppSettings
        private set
    lateinit var repo: HomeRepository
        private set

    override fun onCreate() {
        super.onCreate()
        settings = AppSettings(this)
        repo = HomeRepository(settings)
    }
}
