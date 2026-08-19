package com.cp.coder9.voiceclient

import android.content.Context
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.Spinner
import android.widget.ArrayAdapter
import android.widget.Switch
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.*
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlin.coroutines.suspendCoroutine

class SettingsActivity : AppCompatActivity() {

    private lateinit var prefs: EncryptedSharedPreferences

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)

        // Use EncryptedSharedPreferences for sensitive settings
        val masterKey = MasterKey.Builder(this)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()

        val shared = EncryptedSharedPreferences.create(
            this,
            "secure_prefs",
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )

        prefs = shared

        val urlEdit = findViewById<EditText>(R.id.gatewayUrl)
        val authEdit = findViewById<EditText>(R.id.authToken)
        val transportSpinner = findViewById<Spinner>(R.id.transportSpinner)
        val tlsSwitch = findViewById<Switch>(R.id.tlsSwitch)
        val saveBtn = findViewById<Button>(R.id.saveButton)
        val testBtn = findViewById<Button>(R.id.testButton)
        val testResult = findViewById<TextView>(R.id.testResult)

        val gateway = prefs.getString("gateway_url", "wss://echo.websocket.events")
        val auth = prefs.getString("auth_token", "")
        val transport = prefs.getString("transport", "WebSocket")
        val useTls = prefs.getBoolean("use_tls", true)

        urlEdit.setText(gateway)
        authEdit.setText(auth)

        val transportOptions = arrayOf("WebSocket", "gRPC", "HTTP")
        transportSpinner.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, transportOptions)
        transportSpinner.setSelection(transportOptions.indexOf(transport))
        tlsSwitch.isChecked = useTls

        saveBtn.setOnClickListener {
            val editor = prefs.edit()
            editor.putString("gateway_url", urlEdit.text.toString())
            editor.putString("auth_token", authEdit.text.toString())
            editor.putString("transport", transportSpinner.selectedItem as String)
            editor.putBoolean("use_tls", tlsSwitch.isChecked)
            editor.apply()
            finish()
        }

        testBtn.setOnClickListener {
            val url = urlEdit.text.toString()
            val transportSel = transportSpinner.selectedItem as String
            testResult.text = "Testing..."
            lifecycleScope.launchWhenStarted {
                val ok = withContext(Dispatchers.IO) {
                    when (transportSel) {
                        "WebSocket" -> testWebSocket(url)
                        "HTTP" -> testHttp(url)
                        "gRPC" -> testGrpcPlaceholder(url)
                        else -> false
                    }
                }
                testResult.text = if (ok) "Connection successful" else "Connection failed"
                val dlg = AlertDialog.Builder(this@SettingsActivity)
                    .setTitle("Connection Test")
                    .setMessage(if (ok) "Connection successful" else "Connection failed")
                    .setPositiveButton("OK", null)
                    .create()
                dlg.show()
            }
        }
    }

    private suspend fun testHttp(url: String): Boolean {
        return try {
            val client = OkHttpClient.Builder()
                .callTimeout(5, TimeUnit.SECONDS)
                .build()
            val request = Request.Builder().url(url).get().build()
            val resp = client.newCall(request).execute()
            resp.isSuccessful
        } catch (e: Exception) {
            false
        }
    }

    private suspend fun testWebSocket(url: String): Boolean {
        val client = OkHttpClient.Builder()
            .connectTimeout(5, TimeUnit.SECONDS)
            .build()

        return withTimeoutOrNull(5000) {
            suspendCoroutine<Boolean> { cont ->
                try {
                    val req = Request.Builder().url(url).build()
                    val ws = client.newWebSocket(req, object : WebSocketListener() {
                        override fun onOpen(webSocket: WebSocket, response: Response) {
                            webSocket.send("ping")
                            webSocket.close(1000, "done")
                            cont.resume(true)
                        }

                        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                            cont.resume(false)
                        }

                        override fun onMessage(webSocket: WebSocket, text: String) {
                            // ignore
                        }
                    })
                } catch (e: Exception) {
                    cont.resume(false)
                }
            }
        } ?: false
    }

    private suspend fun testGrpcPlaceholder(url: String): Boolean {
        // Placeholder: actual gRPC test requires proto + stub. We just validate URL format and attempt an HTTP GET on the host.
        return try {
            val httpUrl = if (url.startsWith("grpc://")) url.replaceFirst("grpc://", "http://") else if (url.startsWith("grpcs://")) url.replaceFirst("grpcs://", "https://") else url
            testHttp(httpUrl)
        } catch (e: Exception) {
            false
        }
    }
}
