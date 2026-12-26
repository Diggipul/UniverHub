package com.local.hub

import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val s = Intent(this, ServerService::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            startForegroundService(s)
        } else {
            startService(s)
        }

        val tv = TextView(this).apply {
            text = ServerService.serverUrl
            textSize = 24f
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.parseColor("#0f0f12"))
            gravity = Gravity.CENTER
            setTextIsSelectable(true)
        }
        setContentView(tv)
    }
}
