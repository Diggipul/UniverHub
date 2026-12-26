package com.local.hub

import android.app.*
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.net.Inet4Address
import java.net.NetworkInterface

class ServerService : Service() {
    private var wakeLock: PowerManager.WakeLock? = null

    companion object {
        @Volatile var serverStarted = false
        @Volatile var serverUrl = "Запуск..."
        const val CHANNEL_ID = "localhub_channel"
    }

    override fun onCreate() {
        super.onCreate()
        createChannel()
        val ip = getLocalIp()
        serverUrl = "http://$ip:8080"

        val notif = NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("LocalHub работает")
            .setContentText(serverUrl)
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setOngoing(true)
            .build()

        startForeground(1, notif)

        try {
            val pm = getSystemService(POWER_SERVICE) as PowerManager
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "LocalHub::ServerLock")
            wakeLock?.acquire()
        } catch (_: Exception) {}

        if (!serverStarted) {
            serverStarted = true
            Thread {
                try {
                    if (!Python.isStarted()) {
                        Python.start(AndroidPlatform(applicationContext))
                    }
                    val py = Python.getInstance()
                    val mod = py.getModule("server")
                    mod.callAttr("start_server", filesDir.absolutePath, 8080)
                } catch (e: Throwable) {
                    serverUrl = "Ошибка:\n${e.message}"
                    serverStarted = false
                }
            }.start()
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        try { wakeLock?.release() } catch (_: Exception) {}
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(
                CHANNEL_ID,
                "LocalHub Server",
                NotificationManager.IMPORTANCE_LOW
            )
            getSystemService(NotificationManager::class.java).createNotificationChannel(ch)
        }
    }

    private fun getLocalIp(): String {
        try {
            val interfaces = NetworkInterface.getNetworkInterfaces()
            for (ni in interfaces) {
                if (ni.isLoopback || !ni.isUp) continue
                for (addr in ni.inetAddresses) {
                    if (!addr.isLoopbackAddress && addr is Inet4Address) {
                        return addr.hostAddress ?: "127.0.0.1"
                    }
                }
            }
        } catch (_: Exception) {}
        return "127.0.0.1"
    }
}
