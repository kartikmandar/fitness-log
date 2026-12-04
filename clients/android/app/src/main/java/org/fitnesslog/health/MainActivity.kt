package org.fitnesslog.health

import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.SharedPreferences
import android.graphics.Color
import android.graphics.Rect
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
import androidx.lifecycle.Lifecycle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.net.URI
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.temporal.ChronoUnit

class MainActivity : ComponentActivity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var repository: PairingRepository
    private lateinit var queueRepository: HealthQueueRepository
    private lateinit var automaticStore: AutomaticSyncStore
    private lateinit var originField: EditText
    private lateinit var zoneField: EditText
    private lateinit var tokenField: EditText
    private lateinit var saveButton: Button
    private lateinit var disconnectButton: Button
    private lateinit var accessButton: Button
    private lateinit var settingsButton: Button
    private lateinit var sleepStageSwitch: Switch
    private lateinit var timezoneReviewButton: Button
    private lateinit var timezoneReviewText: TextView
    private lateinit var weightTimezoneReviewButton: Button
    private lateinit var reviewButton: Button
    private lateinit var historyButton: Button
    private lateinit var historyAccessButton: Button
    private lateinit var weightCorrectionsButton: Button
    private lateinit var automaticButton: Button
    private lateinit var automaticText: TextView
    private lateinit var uploadButton: Button
    private lateinit var resumeButton: Button
    private lateinit var discardButton: Button
    private lateinit var historyPanel: LinearLayout
    private lateinit var historyText: TextView
    private lateinit var historyProgress: ProgressBar
    private lateinit var resumeHistoryButton: Button
    private lateinit var pauseHistoryButton: Button
    private lateinit var endHistoryButton: Button
    private lateinit var providerText: TextView
    private lateinit var pairingText: TextView
    private lateinit var enrollmentStatus: TextView
    private lateinit var previewText: TextView
    private lateinit var status: TextView
    private var paired: PairingSettings? = null
    private var queue: PairedQueue? = null
    private var pairingReady = false
    private var prepared: Review? = null
    private var busy = false
    private var availability = HealthConnectClient.SDK_UNAVAILABLE
    private var historyAvailable = false
    private var backgroundAvailable = false
    private var automaticPromptScope: String? = null
    private var lastHistoryRange: HistoryDateRange? = null
    private var historyRunning = false
    @Volatile private var historyPauseRequested = false

    private data class Review(
        val settings: PairingSettings,
        val days: Map<LocalDate, DailyTotals>,
        val requiresHistoryAccess: Boolean,
        val weightCorrection: ReviewedWeightCorrection? = null,
    )

    private data class ReviewedWeightCorrection(val expected: HealthQueueState, val providerReview: WeightCorrectionResult.Review)

    private data class PairedQueue(val identity: HealthQueueIdentity, val state: HealthQueueState)

    private data class TimezoneProposal(
        val settings: PairingSettings,
        val queue: PairedQueue,
        val connection: String,
        val timezone: ZoneId,
        val expectedSequence: Long?,
    )

    private val permissionRequest =
        registerForActivityResult(PermissionController.createRequestPermissionResultContract()) { granted ->
            clearReview()
            status.text = if (granted.isEmpty()) {
                "Health access is off. Choose read access when you want to review totals."
            } else {
                val automatic = automaticStore.current()
                if (automatic != null && granted.any { it in HealthConnectReader.permissions && it !in automatic.measurements }) {
                    "Read access updated. Turn automatic sync off and on to include newly allowed types."
                } else "Read access updated. Review uses the types you allowed."
            }
            updateControls()
        }

    private val historyPermissionRequest =
        registerForActivityResult(PermissionController.createRequestPermissionResultContract()) { granted ->
            clearReview()
            status.text = if (PERMISSION_READ_HEALTH_DATA_HISTORY in granted) {
                "Older records are available for the types you allowed. Choose dates or resume your saved import."
            } else {
                "Health Connect kept its default history limits. Recent reports are available."
            }
            updateControls()
        }

    private val backgroundPermissionRequest =
        registerForActivityResult(PermissionController.createRequestPermissionResultContract()) { granted ->
            val requestedScope = automaticPromptScope
            automaticPromptScope = null
            if (requestedScope == null) return@registerForActivityResult
            if (PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND !in granted) {
                status.text = "Background access is off. You can still review and upload manually."
            } else if (busy || !pairingReady) {
                status.text = "Background access is ready. Tap Turn on automatic sync to start."
            } else enableAutomaticSync(requestedScope)
        }

    private val automaticChanges = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
        updateControls()
        if (key == "status") refreshQueueAfterAutomaticWork()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        repository = PairingRepository(applicationContext)
        queueRepository = HealthQueueRepository(applicationContext)
        automaticStore = AutomaticSyncStore(applicationContext)
        automaticPromptScope = savedInstanceState?.getString("automaticPromptScope")
        paired = runCatching { repository.read() }.getOrNull()
        val page = healthPage()
        page.heading(applicationInfo.loadLabel(packageManager).toString(), 30f)
        page.paragraph("Review recent totals or import selected Health Connect history into your self-hosted Fitness Log.")
        page.heading("Server")
        originField = page.field("HTTPS server origin", "https://fitness.example.org")
        originField.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        originField.setText(paired?.origin?.toString().orEmpty())
        page.paragraph("Create a Health Connect pairing code in Fitness Log Settings. A code uses the server’s reporting timezone.")
        tokenField = page.field("Pairing code or device key", "Paste a code or existing sync key")
        tokenField.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        tokenField.importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        tokenField.isSaveEnabled = false
        zoneField = page.field("Reporting timezone", "e.g. Europe/Rome")
        zoneField.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        zoneField.setText(paired?.zone?.id ?: ZoneId.systemDefault().id)
        pairingText = page.paragraph("")
        saveButton = page.button("Save server", ::savePairing)
        timezoneReviewButton = page.button("Review server reporting timezone", ::reviewReportingTimezone)
        enrollmentStatus = page.paragraph("")
        enrollmentStatus.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        disconnectButton = page.button("Disconnect this phone", ::disconnect)

        page.heading("Health Connect")
        providerText = page.paragraph("")
        accessButton = page.button("Choose read access", ::choosePermissions)
        settingsButton = page.button("Open Health Connect settings", ::openHealthSettings)
        sleepStageSwitch = Switch(this).apply {
            setText(R.string.share_sleep_stages)
            setTextColor(ink)
            minHeight = (48 * resources.displayMetrics.density).toInt()
            setOnClickListener { toggleSleepStages(isChecked) }
        }
        page.addView(sleepStageSwitch)
        page.paragraph(getString(R.string.share_sleep_stages_description))

        page.heading("Automatic sync")
        automaticText = page.paragraph("")
        automaticText.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        automaticButton = page.button("Turn on automatic sync", ::toggleAutomaticSync)

        page.heading("Send a report")
        page.paragraph("Review the last seven completed days. A device key also lets you choose earlier dates.")
        reviewButton = page.button("Review recent totals") { review() }
        historyButton = page.button("Review a date range") { chooseHistoryRange() }
        historyAccessButton = page.button("Allow older Health Connect data", ::chooseHistoryPermission)
        weightCorrectionsButton = page.button("Review weight corrections", ::reviewWeightCorrections)
        timezoneReviewText = page.paragraph("")
        weightTimezoneReviewButton = page.button("Review prior weight dates") { chooseHistoryRange(weightReview = true) }
        previewText = page.paragraph("")
        uploadButton = page.button("Upload reviewed totals", ::upload)
        resumeButton = page.button("Resume at server sequence", ::resume)
        historyPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            page.addView(this)
            heading("History import")
            historyText = paragraph("")
            historyProgress = ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal).apply {
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            }
            addView(historyProgress, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            ))
            resumeHistoryButton = button("Resume history import", ::resumeHistory)
            pauseHistoryButton = button("Pause after this batch", ::pauseHistory)
            endHistoryButton = button("End saved import", ::confirmEndHistory)
        }
        discardButton = page.button("Discard saved batch and disconnect", ::discard)
        status = page.paragraph("")
        status.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        page.button("Privacy and permission use") {
            startActivity(Intent(this, PrivacyActivity::class.java))
        }
        automaticStore.listen(automaticChanges)
        updatePairingText()
        refreshAvailability()
        restoreQueue()
    }

    override fun onResume() {
        super.onResume()
        refreshAvailability()
        refreshQueueAfterAutomaticWork()
    }

    override fun onStop() {
        if (historyRunning) pauseHistory()
        super.onStop()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        outState.putString("automaticPromptScope", automaticPromptScope)
        super.onSaveInstanceState(outState)
    }

    override fun onDestroy() {
        automaticStore.stopListening(automaticChanges)
        scope.cancel()
        super.onDestroy()
    }

    private fun restoreQueue() {
        val settings = paired ?: return
        runOperation("Opening saved pairing…", "The saved pairing could not be opened. Check your device key or disconnect this phone.") {
            queue = withContext(Dispatchers.IO) { readQueue(settings, repository.token(settings)) }
            pairingReady = true
            val savedQueue = queue
            val consent = automaticStore.current()
            if (savedQueue != null && consent?.scope == automaticScope(settings, savedQueue.identity)) {
                try {
                    scheduleAutomaticHealthSync(applicationContext, consent)
                    if (automaticStore.current() == null) cancelAutomaticHealthSync(applicationContext)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    automaticStore.record(consent, AutomaticSyncStatus.RETRYING)
                }
            } else if (consent != null) {
                automaticStore.disable()
                cancelAutomaticHealthSync(applicationContext)
            }
            updatePairingText()
            refreshPreview()
            status.text = when {
                queue?.state?.historyImport != null -> "Your history import is paused. Resume it when you’re ready."
                queue?.state?.pending != null -> "A reviewed upload is saved on this phone."
                else -> ""
            }
        }
    }

    private fun readQueue(settings: PairingSettings, token: String): PairedQueue? =
        healthDeviceId(token)?.let { device ->
            val identity = HealthQueueIdentity(settings.origin.toASCIIString(), device)
            PairedQueue(identity, queueRepository.read(identity)).also {
                it.state.pending?.coverage(settings.zone)
                require(it.state.historyImport?.zoneId?.let { zone -> zone == settings.zone.id } != false) {
                    "The saved history import uses a different reporting timezone."
                }
            }
        }

    private fun reviewReportingTimezone() {
        val settings = paired ?: return
        val identity = queue?.identity ?: return
        runOperation("Checking the server’s reporting timezone…", "Could not verify the reporting timezone. Saved uploads are kept.") {
            val (token, saved) = withContext(Dispatchers.IO) {
                val key = repository.token(settings)
                key to readQueue(settings, key)
            }
            check(saved?.identity == identity) { "The saved pairing changed." }
            probeReportingTimezone(settings, token, checkNotNull(saved))?.let(::confirmReportingTimezone)
        }
    }

    private suspend fun probeReportingTimezone(
        settings: PairingSettings,
        token: String,
        saved: PairedQueue,
    ): TimezoneProposal? {
        queue = saved
        val connection = withContext(Dispatchers.IO) { repository.confirmedTimezoneConnection(settings, token) }
        var current = saved
        val pending = saved.state.pending
        var completedHistory: HistoryImportProgress? = null
        if (pending != null) {
            val client = HealthConnectClient.getOrCreate(this)
            val progress = saved.state.historyImport
            val stages = pending.coverage(settings.zone).sleepStageDays > 0
            val receipt = try {
                HealthUploader.uploadVersioned(settings, token, pending, readPermissions = {
                    val grants = client.permissionController.getGrantedPermissions()
                    if ((progress != null && !grants.containsAll(progress.allowedMeasurements)) ||
                        (stages && !repository.sharesSleepStages(settings, saved.identity))) throw HealthReadAccessChanged()
                    grants
                })
            } catch (error: HealthReportingTimezoneChanged) {
                return TimezoneProposal(settings, saved, connection, error.reportingTimezone, error.expectedSequence)
            } catch (_: HealthReadAccessChanged) {
                status.text = "Restore the permissions used by the saved batch before checking its reporting timezone."
                return null
            }
            current = when (receipt) {
                is HealthBatchResult.Accepted -> {
                    val settled = if (progress == null) saved.state.recordResult(receipt) else saved.state.advanceHistoryChunk(receipt)
                    if (settled.historyImport == null) completedHistory = progress
                    updateQueue(saved, if (completedHistory == null) settled else settled.copy(historyTimezoneReview = completedHistory))
                }
                is HealthBatchResult.Conflict -> {
                    val held = updateQueue(saved, saved.state.recordResult(receipt))
                    status.text = conflictMessage(held.state)
                    return null
                }
            }
            status.text = "The original upload was acknowledged. Checking the server’s current reporting timezone…"
        }
        val target = HealthUploader.readResumableHistoryCapabilities(settings, token).reportingTimezone
        if (target == null || target == settings.zone) {
            if (target == settings.zone && completedHistory != null) {
                updateQueue(current, current.state.copy(historyTimezoneReview = saved.state.historyTimezoneReview))
            }
            status.text = when {
                pending != null -> "The original upload was acknowledged. The saved reporting timezone did not change."
                target == null -> "This server does not report its timezone. The saved settings were kept."
                else -> "This phone already uses ${settings.zone.id}, the server’s reporting timezone."
            }
            return null
        }
        return TimezoneProposal(settings, current, connection, target, null)
    }

    private fun confirmReportingTimezone(proposal: TimezoneProposal) {
        if (!lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) return
        val state = proposal.queue.state
        status.text = "Review the server’s reporting timezone change."
        AlertDialog.Builder(this).setTitle("Change reporting timezone?")
            .setMessage(buildString {
                append("${proposal.settings.origin}\n${proposal.settings.zone.id} → ${proposal.timezone.id}\n\n")
                if (state.pending != null) append("The server declined this saved upload. This will check it again before replacing it. ")
                append("This keeps the same device key and previously accepted uploads. New totals will be read from Health Connect.")
                val history = state.historyImport ?: state.historyTimezoneReview
                if (history != null) append("\n\nReview the original history dates ${history.first} to ${history.last} in the new timezone before importing again.")
                if (state.weightMonitor != null || state.weightTimezoneReview != null) {
                    append("\n\nWeight changes will need a new review. Prior corrections will not be sent in the new timezone.")
                }
            })
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Use server timezone") { _, _ -> adoptReportingTimezone(proposal) }
            .show()
    }

    private fun adoptReportingTimezone(proposal: TimezoneProposal) {
        runOperation("Verifying the reporting timezone again…", "Could not save this timezone safely. Review the current pairing and saved batch again.") {
            val settings = proposal.settings
            val (token, live) = withContext(Dispatchers.IO) {
                val key = repository.token(settings)
                val live = readQueue(settings, key)
                check(repository.confirmedTimezoneConnection(settings, key) == proposal.connection && live == proposal.queue) {
                    "The saved pairing or queue changed."
                }
                key to checkNotNull(live)
            }
            val fresh = probeReportingTimezone(settings, token, live) ?: return@runOperation
            if (fresh != proposal) {
                confirmReportingTimezone(fresh)
                return@runOperation
            }
            val updated = withContext(Dispatchers.IO) {
                val binding = repository.confirmedTimezoneConnection(settings, token)
                check(binding == proposal.connection) { "The saved pairing changed." }
                val next = live.state.adoptReportingTimezone(binding, settings.zone, fresh.timezone,
                    live.state.pending, fresh.expectedSequence)
                val nextSettings = PairingSettings.parse(settings.origin.toASCIIString(), fresh.timezone.id)
                queueRepository.write(live.identity, live.state, next)
                nextSettings to live.copy(state = next)
            }
            applySavedPairing(updated.first, updated.second)
            lastHistoryRange = null
            status.text = "Reporting timezone updated to ${updated.first.zone.id}. Review new totals before uploading."
        }
    }

    private suspend fun verifyReportingTimezone(settings: PairingSettings, token: String): HealthCapabilities? {
        val capabilities = HealthUploader.readResumableHistoryCapabilities(settings, token)
        val target = capabilities.reportingTimezone
        if (target == null || target == settings.zone) return capabilities
        clearReview()
        status.text = "The server now reports in ${target.id}. Choose Review server reporting timezone before syncing."
        return null
    }

    private fun savePairing() {
        val entered = tokenField.text.toString().trim()
        enrollmentStatus.text = ""
        if (isHealthPairingCode(entered)) {
            if (queue?.state?.historyImport != null) {
                enrollmentStatus.text = "Finish or end the saved history import before pairing another device key."
                return
            }
            confirmEnrollment(entered)
            return
        }
        val settings = try {
            PairingSettings.parse(originField.text.toString(), zoneField.text.toString())
        } catch (error: IllegalArgumentException) {
            status.text = error.message ?: "Check the server origin and reporting timezone."
            return
        }
        runOperation("Saving server settings…", "Server settings could not be saved.") {
            val (nextQueue, replacedKey) = try {
                withContext(Dispatchers.IO) {
                    val previous = paired
                    val currentQueue = queue
                    val key = if (entered.isEmpty()) {
                        require(previous?.origin == settings.origin) { "Enter a sync token when pairing with a server." }
                        repository.token(requireNotNull(previous))
                    } else {
                        entered
                    }
                    val live = currentQueue?.let { queueRepository.read(it.identity) }
                    if (currentQueue != null && (live?.pending != null || live?.historyImport != null)) {
                        require(
                            settings.origin.toASCIIString() == currentQueue.identity.origin &&
                                healthDeviceId(key) == currentQueue.identity.deviceId && previous?.zone == settings.zone,
                        ) {
                            if (live.historyImport != null) {
                                "Finish or end the saved history import before changing its server, device or timezone."
                            } else {
                                "Retry the saved batch or discard it and disconnect before changing its server, device or timezone."
                            }
                        }
                    }
                    val candidate = readQueue(settings, key)
                    val replaced = entered.isNotEmpty() && previous == settings && currentQueue != null &&
                        candidate?.identity == currentQueue.identity &&
                        runCatching { repository.token(settings) }.getOrNull()?.let { it != key } == true
                    repository.save(settings, entered)
                    candidate to replaced
                }
            } catch (error: IllegalArgumentException) {
                status.text = error.message ?: "Check the device sync token."
                return@runOperation
            }
            applySavedPairing(settings, nextQueue)
            if (replacedKey && nextQueue != null) {
                automaticStore.clearKeyRejection(automaticScope(settings, nextQueue.identity))
            }
            status.text = when {
                queue?.state?.historyImport != null -> "Server saved. Resume the saved history import when ready."
                queue?.state?.pending != null -> "Server saved. The existing batch is ready to retry."
                else -> "Server saved. Review recent totals when ready."
            }
        }
    }

    private fun confirmEnrollment(code: String) {
        val origin = try {
            PairingSettings.parseOrigin(originField.text.toString())
        } catch (error: IllegalArgumentException) {
            enrollmentStatus.text = error.message
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Pair this phone?")
            .setMessage("Use this one-time code with ${origin.toASCIIString()}? The phone will use this server’s reporting timezone.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Pair phone") { _, _ -> enrollPhone(origin, code) }
            .show()
    }

    private fun enrollPhone(origin: URI, code: String) {
        if (busy) return
        tokenField.text.clear()
        runOperation("Pairing this phone…", "Could not save this pairing. Open Fitness Log and create a fresh code before trying again.", enrollmentStatus) {
            val saved = try {
                withContext(Dispatchers.IO) {
                    val previous = repository.read()
                    val currentQueue = previous?.let { readQueue(it, repository.token(it)) }
                    require(currentQueue?.state?.historyImport == null) {
                        "Finish or end the saved history import before pairing this phone again."
                    }
                    require(currentQueue?.state?.pending == null) {
                        "Retry the saved batch or discard it and disconnect before pairing this phone again."
                    }
                    val receipt = HealthUploader.redeemPairingCode(origin, code)
                    val nextQueue = readQueue(receipt.settings, receipt.token)
                    repository.save(receipt.settings, receipt.token)
                    receipt.settings to nextQueue
                }
            } catch (error: HealthEnrollmentFailure) {
                enrollmentStatus.text = error.message
                return@runOperation
            } catch (error: IllegalArgumentException) {
                enrollmentStatus.text = error.message ?: "Check the saved pairing before trying again."
                return@runOperation
            }
            applySavedPairing(saved.first, saved.second)
            enrollmentStatus.text = "Phone paired. Choose read access when you want to share measurements."
        }
    }

    private fun applySavedPairing(settings: PairingSettings, nextQueue: PairedQueue?) {
        paired = settings
        pairingReady = true
        queue = nextQueue
        clearReview()
        originField.setText(settings.origin.toString())
        zoneField.setText(settings.zone.id)
        tokenField.text.clear()
        updatePairingText()
        automaticStore.current()?.let { consent ->
            if (nextQueue == null || consent.scope != automaticScope(settings, nextQueue.identity)) {
                automaticStore.disable()
                cancelAutomaticHealthSync(applicationContext)
            }
        }
    }

    private fun disconnect() {
        if (queue?.state?.historyImport != null) {
            status.text = "Finish or end the saved history import before disconnecting."
            return
        }
        if (queue?.state?.pending != null) {
            status.text = "Retry the saved batch, or use Discard saved batch and disconnect."
            return
        }
        unpair()
    }

    private fun discard() {
        val saved = queue?.takeIf { it.state.pending != null } ?: return
        if (saved.state.historyImport == null) {
            unpair(discarded = saved)
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Discard saved batch and disconnect?")
            .setMessage(
                "Remove this phone’s saved batch, remaining import dates, and pairing? A batch whose response was lost may " +
                    "already be on the server. All totals accepted by the server stay there.",
            )
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Discard and disconnect") { _, _ -> unpair(discarded = saved) }
            .show()
    }

    private fun unpair(discarded: PairedQueue? = null) {
        runOperation("Disconnecting…", "The saved pairing could not be removed.") {
            val live = queue?.let { saved ->
                withContext(Dispatchers.IO) { saved.copy(state = queueRepository.read(saved.identity)) }
            }
            if (live?.state?.historyImport != null && discarded == null) {
                queue = live
                clearReview()
                status.text = "Finish or end the saved history import before disconnecting."
                return@runOperation
            }
            if ((discarded == null && live?.state?.pending != null) || (discarded != null && live != discarded)) {
                queue = live
                clearReview()
                status.text = "The upload queue changed. Check the saved batch before disconnecting."
                return@runOperation
            }
            withContext(Dispatchers.IO) {
                if (discarded != null) queueRepository.clear(discarded.identity, discarded.state)
                automaticStore.disable()
                repository.clear()
            }
            cancelAutomaticHealthSync(applicationContext)
            paired = null
            pairingReady = false
            queue = null
            clearReview()
            originField.text.clear()
            tokenField.text.clear()
            enrollmentStatus.text = ""
            updatePairingText()
            status.text = "Phone disconnected. Health Connect access can be changed in its settings."
        }
    }

    private fun choosePermissions() {
        try {
            permissionRequest.launch(HealthConnectReader.permissions)
        } catch (_: ActivityNotFoundException) {
            status.text = "Health Connect permission controls are unavailable."
            refreshAvailability()
        }
    }

    private fun toggleAutomaticSync() {
        if (automaticStore.current() != null) {
            try {
                automaticStore.disable()
                cancelAutomaticHealthSync(applicationContext)
                status.text = "Automatic sync is off. Saved batches remain available for manual retry."
            } catch (_: Exception) {
                status.text = "Could not update automatic sync. Open this screen and check again."
            }
            updateControls()
            refreshQueueAfterAutomaticWork()
            return
        }
        val settings = paired ?: return
        val saved = queue ?: return
        refreshAvailability()
        if (!backgroundAvailable || !pairingReady || busy) return
        automaticPromptScope = automaticScope(settings, saved.identity)
        try {
            backgroundPermissionRequest.launch(setOf(PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND))
        } catch (_: ActivityNotFoundException) {
            automaticPromptScope = null
            status.text = "Open Health Connect settings to change background access."
        }
    }

    private fun enableAutomaticSync(requestedScope: String) {
        runOperation("Turning on automatic sync…", "Automatic sync could not start. Check your pairing and try again.") {
            val settings = paired ?: return@runOperation
            val saved = withContext(Dispatchers.IO) { readQueue(settings, repository.token(settings)) }
                ?: return@runOperation
            if (automaticScope(settings, saved.identity) != requestedScope) {
                status.text = "The pairing changed. Turn on automatic sync for this server again."
                return@runOperation
            }
            val client = HealthConnectClient.getOrCreate(this)
            val granted = client.permissionController.getGrantedPermissions()
            if (!HealthConnectReader.backgroundAvailable(client) || !hasBackgroundReadAccess(granted)) {
                status.text = "Allow background access and at least one measurement type to turn on automatic sync."
                return@runOperation
            }
            val consent = withContext(Dispatchers.IO) { automaticStore.enable(settings, saved.identity, granted) }
            if (automaticStore.current() != consent) return@runOperation
            try {
                scheduleAutomaticHealthSync(applicationContext, consent)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                automaticStore.disable()
                throw error
            }
            if (automaticStore.current() != consent) {
                cancelAutomaticHealthSync(applicationContext)
                return@runOperation
            }
            status.text = "Automatic sync is on for this server. Android chooses when it can run."
        }
    }

    private fun refreshQueueAfterAutomaticWork() {
        val settings = paired ?: return
        if (busy || !pairingReady) return
        scope.launch {
            healthSyncMutex.withLock {
                if (busy || paired != settings) return@withLock
                val latest = try {
                    withContext(Dispatchers.IO) { readQueue(settings, repository.token(settings)) }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    return@withLock
                }
                if (busy || paired != settings) return@withLock
                queue = latest
                if (latest?.state?.pending != null || latest?.state?.historyImport != null) prepared = null
                refreshPreview()
                updateControls()
            }
        }
    }

    private fun chooseHistoryPermission() {
        refreshAvailability()
        if (!historyAvailable) return
        try {
            historyPermissionRequest.launch(setOf(PERMISSION_READ_HEALTH_DATA_HISTORY))
        } catch (_: ActivityNotFoundException) {
            status.text = "Open Health Connect settings to change access to past data."
        }
    }

    private fun chooseHistoryRange(weightReview: Boolean = false) {
        val settings = paired ?: return
        if (queue == null || queue?.state?.historyImport != null) return
        val priorHistory = queue?.state?.historyTimezoneReview
        val priorWeight = if (weightReview) queue?.state?.weightTimezoneReview else null
        val today = LocalDate.now(settings.zone)
        val priorEnd = today.minusDays(8)
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val spacing = (24 * resources.displayMetrics.density).toInt()
            setPadding(spacing, 0, spacing, 0)
        }
        form.paragraph(
            if (weightReview) "Choose up to $MAX_HEALTH_BATCH_DAYS completed days in ${settings.zone.id} to review current weights. " +
                "Previous removals will not be sent again."
            else "Choose completed dates in ${settings.zone.id}. Ranges up to $MAX_HEALTH_BATCH_DAYS days get a report preview. " +
                "For longer ranges, confirm what to share once and import in batches. Health Connect may limit older dates.",
        )
        val first = form.field("Start date", "YYYY-MM-DD")
        val last = form.field("End date", "YYYY-MM-DD")
        first.setText((priorWeight?.first ?: lastHistoryRange?.first ?: priorHistory?.first ?: priorEnd.minusDays(20)).toString())
        last.setText((priorWeight?.last ?: lastHistoryRange?.last ?: priorHistory?.last ?: priorEnd).toString())
        val validation = form.paragraph("")
        validation.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        val dialog = AlertDialog.Builder(this).setTitle("Choose Health Connect dates")
            .setView(form).setNegativeButton("Cancel", null).setPositiveButton("Continue", null).show()
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val firstDate = first.text.toString()
            val lastDate = last.text.toString()
            val currentDay = LocalDate.now(settings.zone)
            val range = try {
                HistoryDateRange.parse(firstDate, lastDate, currentDay)
            } catch (error: IllegalArgumentException) {
                validation.text = error.message
                return@setOnClickListener
            }
            if (weightReview && range.dayCount > MAX_HEALTH_BATCH_DAYS) {
                validation.text = "Choose up to $MAX_HEALTH_BATCH_DAYS days at a time to review current weights."
                return@setOnClickListener
            }
            lastHistoryRange = range
            dialog.dismiss()
            if (range.dayCount <= MAX_HEALTH_BATCH_DAYS) {
                review(ReportingDateRange.parse(firstDate, lastDate, currentDay), weightOnly = weightReview)
            } else {
                prepareHistoryImport(settings, range)
            }
        }
    }

    private fun prepareHistoryImport(settings: PairingSettings, range: HistoryDateRange) {
        runOperation("Checking Health Connect access…", "Could not check access. Open Health Connect settings and try again.") {
            val (token, current) = withContext(Dispatchers.IO) {
                val key = repository.token(settings)
                key to readQueue(settings, key)
            }
            val saved = current ?: return@runOperation
            queue = saved
            clearReview()
            if (saved.state.pending != null || saved.state.historyImport != null) {
                status.text = "Finish the saved upload or history import before starting another."
                return@runOperation
            }
            val client = HealthConnectClient.getOrCreate(this)
            val granted = client.permissionController.getGrantedPermissions()
            val measurements = granted.intersect(HealthConnectReader.permissions)
            if (measurements.isEmpty()) {
                status.text = "Choose at least one type of Health Connect read access first."
                return@runOperation
            }
            val sharesStages = ReviewedMetric.SLEEP.readPermission in measurements &&
                repository.sharesSleepStages(settings, saved.identity)
            val sharesTotalEnergy = ReviewedMetric.TOTAL_ENERGY.readPermission in measurements
            val capabilities = verifyReportingTimezone(settings, token) ?: return@runOperation
            val available = capabilities.supportedMeasurements(measurements)
            if (available.isEmpty()) {
                status.setText(if (sharesTotalEnergy) R.string.health_metric_server_unavailable
                    else R.string.hrv_history_server_unavailable)
                return@runOperation
            }
            val approved = HistoryImportProgress(
                range.first, range.last, range.first, settings.zone.id, available,
                PERMISSION_READ_HEALTH_DATA_HISTORY in granted, sharesStages && capabilities.sleepStages,
            )
            status.text = ""
            if (lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) {
                confirmHistoryImport(settings, saved.identity, approved)
            }
        }
    }

    private fun confirmHistoryImport(settings: PairingSettings, identity: HealthQueueIdentity, approved: HistoryImportProgress) {
        val measurements = ReviewedMetric.entries.filter { it.readPermission in approved.allowedMeasurements }
            .joinToString(", ") { it.label }
        AlertDialog.Builder(this)
            .setTitle("Import Health Connect history?")
            .setMessage(buildString {
                append("${approved.first} to ${approved.last} · ${approved.zoneId}\n")
                append("Destination: ${settings.origin}\n\n")
                append("Measurements: $measurements\n")
                if (ReviewedMetric.SLEEP.readPermission in approved.allowedMeasurements) {
                    append(if (approved.includeSleepStages) "Daily sleep-stage durations included.\n"
                    else "Sleep-stage durations omitted.\n")
                }
                if (ReviewedMetric.NUTRITION.readPermission in approved.allowedMeasurements) {
                    append("Nutrition may include recorded vitamin D, B12, iron, calcium, potassium, ")
                    append("magnesium, zinc and vitamin C when the server supports them.\n")
                }
                if (!approved.requiresHistoryAccess) {
                    append("With your current Health Connect access, some older dates may be unavailable.\n")
                }
                append("\nFitness Log will send available daily totals in batches while this app is open. You can pause and resume.")
            })
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Import history") { _, _ -> startHistoryImport(settings, identity, approved) }
            .show()
    }

    private fun resumeHistory() {
        val settings = paired ?: return
        val identity = queue?.takeIf { it.state.historyImport != null }?.identity ?: return
        startHistoryImport(settings, identity)
    }

    private fun startHistoryImport(
        settings: PairingSettings,
        identity: HealthQueueIdentity,
        approved: HistoryImportProgress? = null,
    ) {
        if (busy) return
        historyRunning = true
        historyPauseRequested = false
        runOperation(
            "Opening approved history…",
            "History import could not continue. Check the paired HTTPS origin, device key, and connection. Any saved progress appears below.",
            onFinished = { historyRunning = false },
        ) {
            val (token, current) = withContext(Dispatchers.IO) {
                val key = repository.token(settings)
                key to readQueue(settings, key)
            }
            if (paired != settings || current == null || current.identity != identity) {
                status.text = "The pairing changed. Check the server and choose dates again."
                return@runOperation
            }
            queue = current
            var saved: PairedQueue = current
            if (approved != null) {
                if (saved.state.pending != null || saved.state.historyImport != null) {
                    status.text = "The upload queue changed. Finish the saved upload or import first."
                    return@runOperation
                }
                if (verifyReportingTimezone(settings, token) == null) return@runOperation
                val oldIntent = saved.state.historyTimezoneReview
                val review = oldIntent?.takeUnless { it.first == approved.first && it.last == approved.last }
                saved = updateQueue(saved, saved.state.beginHistoryImport(
                    approved.first, approved.last, settings.zone, approved.allowedMeasurements,
                    approved.requiresHistoryAccess, approved.includeSleepStages,
                ).copy(historyTimezoneReview = review))
            }
            val selected = saved.state.historyImport ?: run {
                status.text = "There is no saved history import for this device."
                return@runOperation
            }
            val client = HealthConnectClient.getOrCreate(this)
            val sharesNutrition = ReviewedMetric.NUTRITION.readPermission in selected.allowedMeasurements
            val sharesHrv = ReviewedMetric.HRV_RMSSD.readPermission in selected.allowedMeasurements
            val sharesTotalEnergy = ReviewedMetric.TOTAL_ENERGY.readPermission in selected.allowedMeasurements
            var capabilities: HealthCapabilities? = null
            suspend fun serverCapabilities(): HealthCapabilities = capabilities
                ?: HealthUploader.readResumableHistoryCapabilities(settings, token).also { capabilities = it }
            val result = try {
                runHistoryImport(
                    initial = saved.state,
                    permissions = { client.permissionController.getGrantedPermissions() },
                    read = { progress ->
                        val range = ReportingDateRange.parse(progress.nextDay.toString(), progress.chunkEnd.toString(),
                            LocalDate.now(settings.zone))
                        HealthConnectReader.readHistory(client, settings.zone, range,
                            includeSleepStages = progress.includeSleepStages,
                            allowedMeasurements = progress.allowedMeasurements,
                            includeMicronutrients = sharesNutrition && serverCapabilities().micronutrients,
                            includeExpandedMicronutrients = sharesNutrition && serverCapabilities().expandedMicronutrients,
                            includeHrvRmssd = sharesHrv, includeTotalEnergy = sharesTotalEnergy,
                            failOnSleepStageReadError = true)
                    },
                    save = { previous, next -> saved = updateQueue(saved.copy(state = previous), next) },
                    upload = { batch, readPermissions ->
                        HealthUploader.uploadVersioned(settings, token, batch, readPermissions = readPermissions)
                    },
                    shouldContinue = { !historyPauseRequested },
                    onProgress = { refreshHistoryPresentation() },
                    sharesSleepStages = { repository.sharesSleepStages(settings, identity) },
                    sleepStagesSupported = { serverCapabilities().sleepStages },
                    hrvRmssdAllowed = { serverCapabilities().hrvRmssd },
                    totalEnergyAllowed = { serverCapabilities().recordedTotalEnergy },
                    retryConflictedBatch = approved == null && saved.state.conflictExpected != null &&
                        saved.state.initialResumeSequence == null,
                    serverReportingTimezone = {
                        HealthUploader.readResumableHistoryCapabilities(settings, token).also { capabilities = it }.reportingTimezone
                    },
                )
            } catch (_: SecurityException) {
                status.text = historyAccessMessage(saved.state)
                return@runOperation
            }
            status.text = when (result.status) {
                HistoryImportStatus.COMPLETED -> if (result.updatedDays == 0) {
                    "History import finished. The server reported no changed days."
                } else {
                    "History import finished. Server updated ${result.updatedDays} ${if (result.updatedDays == 1) "day" else "days"}."
                }
                HistoryImportStatus.NEEDS_ACCESS -> historyAccessMessage(saved.state)
                HistoryImportStatus.CONFLICT -> historyConflictMessage(saved.state)
                HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE -> if (saved.state.pending != null) {
                    "The saved batch includes sleep stages. Restore sleep-stage sharing and check server support, then resume to retry that same batch."
                } else {
                    "History import paused at the next date. Check server support for sleep stages, or turn off sleep-stage sharing to import sleep duration."
                }
                HistoryImportStatus.HRV_RMSSD_UNAVAILABLE ->
                    getString(R.string.hrv_history_resume_server_unavailable)
                HistoryImportStatus.TOTAL_ENERGY_UNAVAILABLE ->
                    getString(R.string.total_energy_history_resume_server_unavailable)
                HistoryImportStatus.REPORTING_TIMEZONE_CHANGED ->
                    "History is paused. Choose Review server reporting timezone before continuing."
                HistoryImportStatus.PAUSED, HistoryImportStatus.RUNNING -> "History import paused. Resume when you’re ready."
            }
        }
        historyText.post {
            if (historyRunning) historyText.requestRectangleOnScreen(Rect(0, 0, historyText.width, historyText.height))
        }
    }

    private fun pauseHistory() {
        if (!historyRunning || historyPauseRequested) return
        historyPauseRequested = true
        status.text = "Pausing history import. An upload already underway can finish."
        refreshHistoryPresentation()
    }

    private fun historyAccessMessage(state: HealthQueueState): String =
        if (state.historyImport?.requiresHistoryAccess == true) {
            "History import paused. Restore the selected Health Connect measurements and Allow older Health Connect data, then resume."
        } else {
            "Health Connect could not read this history. Check the selected measurement access. To include older dates, use Allow older Health Connect data when available, then resume."
        }

    private fun historyConflictMessage(state: HealthQueueState): String =
        when {
            state.initialResumeSequence != null ->
                "The server expects sequence ${state.initialResumeSequence}. If this phone should continue that device’s history, save that sequence above, then resume."
            state.conflictExpected != null ->
                "The server expects sequence ${state.conflictExpected}. After restoring the original server and device history, tap Resume history import to retry this same batch."
            else -> "This device has no sequences left. The saved history import is paused."
        }

    private fun confirmEndHistory() {
        val settings = paired ?: return
        val saved = queue?.takeIf { it.state.pending == null } ?: return
        val selected = saved.state.historyImport ?: return
        AlertDialog.Builder(this)
            .setTitle("End saved history import?")
            .setMessage("Stop importing the remaining dates in ${selected.first} to ${selected.last}? Totals already accepted by ${settings.origin} stay there.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("End import") { _, _ ->
                runOperation("Ending history import…", "Could not end the saved import. Check its current status and try again.") {
                    val live = withContext(Dispatchers.IO) {
                        queueRepository.read(saved.identity)
                    }
                    if (paired != settings || queue?.identity != saved.identity ||
                        live.pending != null || live.historyImport != selected) {
                        status.text = "The saved import changed. Check the current batch before ending it."
                        return@runOperation
                    }
                    updateQueue(saved.copy(state = live), live.copy(historyImport = null))
                    status.text = "History import ended. Previously accepted totals are still on your server."
                }
            }
            .show()
    }

    private fun openHealthSettings() {
        try {
            val intent = if (availability == HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) {
                Intent(
                    Intent.ACTION_VIEW,
                    Uri.parse("market://details?id=com.google.android.apps.healthdata&url=healthconnect%3A%2F%2Fonboarding"),
                )
            } else {
                Intent(HealthConnectClient.ACTION_HEALTH_CONNECT_SETTINGS)
            }
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            status.text = "Open Health Connect from Android Settings or Google Play."
        }
    }

    private fun toggleSleepStages(enabled: Boolean) {
        val settings = paired ?: return
        val identity = queue?.identity ?: return
        runOperation("Saving sleep stage choice…", "Could not save your sleep stage choice.") {
            withContext(Dispatchers.IO) { repository.setShareSleepStages(settings, identity, enabled) }
            clearReview()
            status.text = if (enabled) "New reports can include available sleep stages."
            else "New reports will omit sleep stage details."
        }
    }

    private fun review(range: ReportingDateRange? = null, weightOnly: Boolean = false) {
        val settings = paired ?: return
        if (queue?.state?.pending != null || queue?.state?.historyImport != null || (range != null && queue == null)) return
        clearReview()
        val failure = if (range == null) {
            "Recent totals could not be read. Check Health Connect access and try again."
        } else {
            "Health Connect could not read this date range. Check read access or try a smaller range."
        }
        runOperation("Reading Health Connect…", failure) {
            val client = HealthConnectClient.getOrCreate(this)
            val granted = client.permissionController.getGrantedPermissions()
            val measurements = granted.intersect(if (weightOnly) setOf(ReviewedMetric.WEIGHT.readPermission) else HealthConnectReader.permissions)
            if (measurements.isEmpty()) {
                status.text = if (weightOnly) "Choose body weight under Health Connect read access before reviewing these dates."
                    else "Choose at least one type of Health Connect read access first."
                return@runOperation
            }
            val identity = queue?.identity
            val sharesStages = identity != null && ReviewedMetric.SLEEP.readPermission in measurements &&
                repository.sharesSleepStages(settings, identity)
            val capabilities = if (identity != null) {
                val available = verifyReportingTimezone(settings, repository.token(settings)) ?: return@runOperation
                healthCapabilitiesForScope(measurements, sharesStages) { available }
            } else HealthCapabilities()
            if (capabilities.supportedMeasurements(measurements).isEmpty()) {
                status.setText(if (ReviewedMetric.TOTAL_ENERGY.readPermission in measurements) R.string.health_metric_server_unavailable
                    else R.string.hrv_report_server_unavailable)
                return@runOperation
            }
            val totals = if (range == null) HealthConnectReader.read(client, settings.zone,
                allowedMeasurements = measurements, includeSleepStages = capabilities.sleepStages,
                includeMicronutrients = capabilities.micronutrients,
                includeExpandedMicronutrients = capabilities.expandedMicronutrients,
                includeHrvRmssd = capabilities.hrvRmssd, includeTotalEnergy = capabilities.recordedTotalEnergy)
            else HealthConnectReader.readHistory(client, settings.zone, range,
                allowedMeasurements = measurements, includeSleepStages = capabilities.sleepStages,
                includeMicronutrients = capabilities.micronutrients,
                includeExpandedMicronutrients = capabilities.expandedMicronutrients,
                includeHrvRmssd = capabilities.hrvRmssd, includeTotalEnergy = capabilities.recordedTotalEnergy)
            if (totals.isEmpty()) {
                status.text = if (range == null) "No totals were available for the completed days and types you allowed."
                else "Health Connect returned no totals for the chosen dates with your current access."
                return@runOperation
            }
            val requiresHistoryAccess = range != null && (PERMISSION_READ_HEALTH_DATA_HISTORY in granted ||
                PERMISSION_READ_HEALTH_DATA_HISTORY in client.permissionController.getGrantedPermissions())
            prepared = Review(settings, totals, requiresHistoryAccess)
            refreshPreview()
            status.text = if (range != null && !requiresHistoryAccess) {
                "Review ready. Health Connect may limit older dates. Tap Upload reviewed totals to send the available readings."
            } else "Review ready. Tap Upload reviewed totals to send."
        }
    }

    private fun reviewWeightCorrections() {
        val settings = paired ?: return
        if (queue == null) return
        clearReview()
        runOperation("Checking weight changes…", "Health Connect could not verify these changes. Previous weights are kept.") {
            val (key, savedQueue) = withContext(Dispatchers.IO) {
                val key = repository.token(settings)
                key to readQueue(settings, key)
            }
            val saved = savedQueue ?: return@runOperation
            queue = saved
            if (saved.state.pending != null || saved.state.historyImport != null) {
                refreshPreview()
                status.text = "Finish the saved upload or history import before reviewing weight corrections."
                return@runOperation
            }
            if (verifyReportingTimezone(settings, key) == null) return@runOperation
            val client = HealthConnectClient.getOrCreate(this)
            val weightPermission = ReviewedMetric.WEIGHT.readPermission
            if (weightPermission !in client.permissionController.getGrantedPermissions()) {
                status.text = "Choose body weight under Health Connect read access. Saved weights are kept."
                return@runOperation
            }
            val monitor = saved.state.weightMonitor?.takeIf { it.zoneId == settings.zone.id }
            if (monitor == null) {
                val token = startWeightTracking(client)
                updateQueue(saved, saved.state.copy(weightMonitor = WeightChangeMonitor(token, settings.zone.id)))
                status.text = "Weight tracking is on. Future confirmed weight uploads can be checked for edits and removals."
                return@runOperation
            }
            when (val result = inspectWeightChanges(client, settings.zone, monitor)) {
                is WeightCorrectionResult.Continue -> {
                    updateQueue(saved, saved.state.copy(weightMonitor = monitor.copy(token = result.token,
                        deferredWeightEvidence = result.deferredWeightEvidence)))
                    status.text = when {
                        result.expired -> "The Health Connect checkpoint expired. Tracking restarted for future changes. Saved weights are kept."
                        result.hasMovedWeights && result.hasMore ->
                            "Saved weights for dates where a weight moved are kept. Check again for more Health Connect changes."
                        result.hasMovedWeights ->
                            "Saved weights for dates where a weight moved are kept. Use a date-range review to sync visible weights."
                        result.hasMore -> "This page has no verified corrections. Check again to review more Health Connect changes."
                        result.deferredWeightEvidence.isNotEmpty() ->
                            "Some weight changes are waiting for confirmation from Health Connect. Check again later."
                        else -> "Health Connect reported no verified corrections for tracked weights."
                    }
                }
                is WeightCorrectionResult.Review -> {
                    prepared = Review(settings, result.days, result.requiresHistory,
                        ReviewedWeightCorrection(saved.state, result))
                    refreshPreview()
                    status.text = if (result.hasMovedWeights) {
                        "Review the current weights and verified removals below. Saved weights on the other dates are kept."
                    } else "Review the current weights and verified removals below. Tap Upload weight correction to apply them for this phone."
                }
                WeightCorrectionResult.NeedWeightAccess ->
                    status.text = "Weight read access changed. Restore it to check corrections. Saved weights are kept."
                WeightCorrectionResult.NeedHistoryAccess ->
                    status.text = "Allow older Health Connect data to check these dates fully. Saved weights are kept."
                WeightCorrectionResult.ChangedDuringReview ->
                    status.text = "Health Connect could not verify these corrections. Saved weights are kept. Check again or review a date range."
            }
        }
    }

    private fun upload() {
        val settings = paired ?: return
        val reviewed = prepared
        val saved = queue
        if (saved?.state?.historyImport != null) return
        if (reviewed == null && saved?.state?.pending == null) return
        runOperation("Uploading reviewed totals…", "Upload could not be confirmed. If you see a saved batch, retry it here. Check the HTTPS origin, key and network.") {
            val (token, current) = withContext(Dispatchers.IO) {
                val key = repository.token(settings)
                key to readQueue(settings, key)
            }
            check(current?.identity == saved?.identity) { "The saved key changed. Reopen Fitness Log Sync." }
            queue = current
            if (current?.state?.historyImport != null) {
                clearReview()
                status.text = "Continue the saved history import from its own controls."
                return@runOperation
            }
            val pending = current?.state?.pending
            if (pending != saved?.state?.pending) {
                clearReview()
                status.text = "The upload queue changed. Review the current batch before sending."
                return@runOperation
            }
            val reviewedCorrection = reviewed?.weightCorrection
            if (reviewedCorrection != null && current?.state != reviewedCorrection.expected) {
                clearReview()
                status.text = "The upload queue advanced. Review weight corrections again before sending."
                return@runOperation
            }
            val client = HealthConnectClient.getOrCreate(this)
            if (pending == null) {
                val report = checkNotNull(reviewed)
                val required = coverageOf(report.days).requiredPermissions(report.requiresHistoryAccess)
                if (!client.permissionController.getGrantedPermissions().containsAll(required)) {
                    clearReview()
                    status.text = "Health Connect access changed. Review the current totals again."
                    return@runOperation
                }
            }
            if (current == null) {
                completeUpload(HealthUploader.upload(settings, token, checkNotNull(reviewed).days))
            } else {
                sendVersioned(settings, token, current, reviewed, client)
            }
        }
    }

    private suspend fun sendVersioned(
        settings: PairingSettings,
        token: String,
        saved: PairedQueue,
        reviewed: Review?,
        client: HealthConnectClient,
    ) {
        val current = if (saved.state.pending == null) {
            if (verifyReportingTimezone(settings, token) == null) return
            val report = checkNotNull(reviewed)
            val correction = report.weightCorrection
            val next = if (correction == null) {
                saved.state.queueReport(settings.zone, report.days, report.requiresHistoryAccess)
            } else {
                val verified = try {
                    saved.state.stageReviewedWeightCorrection(client, settings.zone, correction.providerReview) {
                        lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    null
                }
                if (verified == null) {
                    clearReview()
                    status.text = "Health Connect could not verify the reviewed weights. Review weight corrections again before uploading."
                    return
                }
                verified
            }
            updateQueue(saved, next)
        } else {
            withContext(Dispatchers.IO) {
                check(queueRepository.read(saved.identity) == saved.state) { "The saved queue changed. Reopen Fitness Log Sync." }
            }
            saved
        }
        val batch = checkNotNull(current.state.pending)
        val result = try {
            HealthUploader.uploadVersioned(settings, token, batch,
                readPermissions = client.permissionController::getGrantedPermissions)
        } catch (_: HealthReadAccessChanged) {
            status.text = "Access changed. Restore the permissions used by the saved batch to retry it, or discard the batch."
            return
        } catch (_: HealthReportingTimezoneChanged) {
            status.text = "The saved upload is kept. Choose Review server reporting timezone to check the change."
            return
        }
        when (result) {
            is HealthBatchResult.Accepted -> {
                updateQueue(current, current.state.recordResult(result))
                automaticStore.clearKeyRejection(automaticScope(settings, current.identity))
                completeUpload(result.daysUpdated)
            }
            is HealthBatchResult.Conflict -> {
                val held = updateQueue(current, current.state.recordResult(result))
                status.text = conflictMessage(held.state)
            }
        }
    }

    private suspend fun updateQueue(current: PairedQueue, next: HealthQueueState): PairedQueue {
        withContext(Dispatchers.IO) { queueRepository.write(current.identity, current.state, next) }
        val stored = current.copy(state = next)
        queue = stored
        clearReview()
        refreshHistoryPresentation()
        return stored
    }

    private fun resume() {
        val current = queue?.takeIf { it.state.initialResumeSequence != null } ?: return
        runOperation("Saving resumed sequence…", "The saved batch could not be re-sequenced.") {
            val resumed = updateQueue(current, current.state.resumeFirstBatch())
            status.text = if (resumed.state.historyImport != null) {
                "Sequence ${resumed.state.nextSequence} is saved. Tap Resume history import to retry this batch."
            } else {
                "Sequence ${resumed.state.nextSequence} is saved. Review the destination and tap Retry saved batch to send."
            }
        }
    }

    private fun completeUpload(changed: Int) {
        clearReview()
        status.text = if (changed == 0) "Server already has the reviewed totals."
        else "Upload complete. Server updated $changed ${if (changed == 1) "day" else "days"}."
    }

    private fun runOperation(
        message: String,
        failure: String,
        messageView: TextView = status,
        onFinished: () -> Unit = {},
        work: suspend () -> Unit,
    ) {
        if (busy) return
        busy = true
        messageView.text = message
        updateControls()
        scope.launch {
            try {
                healthSyncMutex.withLock { work() }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: HealthDeviceKeyRejected) {
                messageView.text = error.message
            } catch (error: HealthReportingTimezoneUnavailable) {
                messageView.text = error.message
            } catch (_: RetryableHealthCapabilitiesFailure) {
                messageView.text = "Could not check the server’s Health Connect features. Retry when the server is available."
            } catch (_: SleepStageReadFailure) {
                messageView.text = "Health Connect couldn’t finish reading sleep stages. Resume the history import to retry these dates."
            } catch (_: Exception) {
                messageView.text = failure
            } finally {
                busy = false
                onFinished()
                updateControls()
            }
        }
    }

    private fun clearReview() {
        prepared = null
        refreshPreview()
    }

    private fun refreshPreview() {
        val state = queue?.state
        if (state?.historyImport != null) {
            previewText.text = ""
            return
        }
        val pending = state?.pending
        val settings = paired ?: prepared?.settings
        val coverage = if (pending != null && settings != null) {
            pending.coverage(settings.zone)
        } else {
            prepared?.let { coverageOf(it.days) }
        }
        previewText.text = if (coverage == null || settings == null) "" else buildString {
            append("${coverage.firstDay} to ${coverage.lastDay} · ${settings.zone.id}\n")
            for ((metric, count) in coverage.metricDays) {
                append("${metric.label}: $count ${if (count == 1) "day" else "days"}\n")
            }
            if (coverage.sleepStageDays > 0) {
                val count = coverage.sleepStageDays
                append("Sleep stages: $count ${if (count == 1) "night" else "nights"}\n")
            }
            if (coverage.weightRemovals.isNotEmpty()) {
                append("Remove this phone’s weight on ${coverage.weightRemovals.joinToString()}\n")
            }
            if (prepared?.weightCorrection != null) {
                for ((date, day) in checkNotNull(prepared).days.toSortedMap()) {
                    day.weightKg?.let { append("Use the current Health Connect weight of $it kg on $date\n") }
                }
            }
            append("Destination: ${settings.origin}")
            if (pending != null) append("\nSaved batch: sequence ${pending.sequence}")
            if (state?.conflictExpected != null) append("\n${conflictMessage(state)}")
        }
    }

    private fun conflictMessage(state: HealthQueueState): String {
        val expected = state.conflictExpected
        return if (state.initialResumeSequence != null) {
            "The server expects sequence $expected for this device. Resume there only if this phone should continue that device’s history."
        } else if (state.pending?.nextWeightToken != null) {
            "The server expects sequence $expected. Repair the pairing and review this correction again. The saved batch did not advance."
        } else {
            "The server expects sequence $expected. The saved batch did not advance. Retry it after checking the device or discard it and disconnect."
        }
    }

    private fun updatePairingText() {
        pairingText.text = paired?.let {
            val mode = when {
                queue != null -> " · Device key"
                pairingReady -> " · Shared ingest token"
                else -> ""
            }
            "Saved origin: ${it.origin} · ${it.zone.id}$mode"
        }
            ?: "Use the same IANA timezone as the server. No server is paired."
    }

    private fun refreshAvailability() {
        availability = HealthConnectClient.getSdkStatus(this)
        historyAvailable = availability == HealthConnectClient.SDK_AVAILABLE && runCatching {
            HealthConnectReader.historyAvailable(HealthConnectClient.getOrCreate(this))
        }.getOrDefault(false)
        backgroundAvailable = availability == HealthConnectClient.SDK_AVAILABLE && runCatching {
            HealthConnectReader.backgroundAvailable(HealthConnectClient.getOrCreate(this))
        }.getOrDefault(false)
        providerText.text = when (availability) {
            HealthConnectClient.SDK_AVAILABLE -> "Choose access to activity, sleep, vitals, body measurements, and VO₂ max."
            HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED -> "Install or update Health Connect to continue."
            else -> "Health Connect is unavailable on this device. Fitness Log’s web app still supports manual logging."
        }
        settingsButton.text = if (availability == HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) {
            "Open Health Connect in Google Play"
        } else {
            "Open Health Connect settings"
        }
        updateControls()
    }

    private fun updateControls() {
        val available = availability == HealthConnectClient.SDK_AVAILABLE
        val automaticEnabled = automaticStore.current() != null
        val state = queue?.state
        val hasHistory = state?.historyImport != null
        automaticButton.text = if (automaticEnabled) "Turn off automatic sync" else "Turn on automatic sync"
        automaticButton.isEnabled = automaticEnabled || (!busy && !hasHistory && backgroundAvailable && pairingReady && queue != null)
        automaticText.text = automaticStatusText(automaticEnabled)
        saveButton.isEnabled = !busy
        timezoneReviewButton.visibility = if (pairingReady && queue != null) View.VISIBLE else View.GONE
        timezoneReviewButton.isEnabled = !busy
        disconnectButton.isEnabled = !busy && paired != null && !hasHistory
        accessButton.isEnabled = !busy && available
        settingsButton.isEnabled = !busy && availability != HealthConnectClient.SDK_UNAVAILABLE
        val settings = paired
        val identity = queue?.identity
        sleepStageSwitch.isEnabled = !busy && available && pairingReady && identity != null
        sleepStageSwitch.isChecked = settings != null && identity != null &&
            runCatching { repository.sharesSleepStages(settings, identity) }.getOrDefault(false)
        reviewButton.isEnabled = !busy && available && paired != null
            && pairingReady && !hasHistory && state?.pending == null
            && (state?.nextSequence ?: 1L) <= MAX_HEALTH_SEQUENCE
        historyButton.isEnabled = reviewButton.isEnabled && queue != null
        weightCorrectionsButton.isEnabled = reviewButton.isEnabled && queue != null
        val previousHistory = state?.historyTimezoneReview
        val previousWeight = state?.weightTimezoneReview
        timezoneReviewText.text = buildString {
            if (previousHistory != null) {
                val measurements = ReviewedMetric.entries.filter { it.readPermission in previousHistory.allowedMeasurements }
                    .joinToString(", ") { it.label }
                append("Previous history review: ${previousHistory.first} to ${previousHistory.last} in ${previousHistory.zoneId}. ")
                append("Measurements: $measurements. Use Review a date range to check these dates again.")
            }
            if (previousWeight != null) {
                if (isNotEmpty()) append('\n')
                append("Previous weight correction: ${previousWeight.first} to ${previousWeight.last} in ${previousWeight.zoneId}. ")
                append("Review the current source weights before uploading these dates again.")
            }
        }
        timezoneReviewText.visibility = if (previousHistory != null || previousWeight != null) View.VISIBLE else View.GONE
        weightTimezoneReviewButton.visibility = if (previousWeight != null) View.VISIBLE else View.GONE
        weightTimezoneReviewButton.isEnabled = historyButton.isEnabled
        historyAccessButton.visibility = if (historyAvailable) View.VISIBLE else View.GONE
        historyAccessButton.isEnabled = !busy && historyAvailable && pairingReady && queue != null
        val pending = state?.pending != null
        uploadButton.text = when {
            pending -> "Retry saved batch"
            prepared?.weightCorrection != null -> "Upload weight correction"
            else -> "Upload reviewed totals"
        }
        uploadButton.visibility = if (hasHistory) View.GONE else View.VISIBLE
        uploadButton.isEnabled = !busy && !hasHistory && available && pairingReady && (prepared != null || pending)
        val resumeAt = state?.initialResumeSequence
        resumeButton.visibility = if (resumeAt == null) View.GONE else View.VISIBLE
        resumeButton.text = "Resume at server sequence $resumeAt"
        resumeButton.isEnabled = !busy && resumeAt != null
        discardButton.visibility = if (pending && !historyRunning) View.VISIBLE else View.GONE
        discardButton.isEnabled = !busy && pending
        refreshHistoryPresentation()
    }

    private fun refreshHistoryPresentation() {
        val state = queue?.state
        val selected = state?.historyImport
        historyPanel.visibility = if (selected == null && !historyRunning) View.GONE else View.VISIBLE
        if (selected == null) {
            historyText.text = if (historyRunning) "Opening the approved date range…" else ""
            historyProgress.visibility = View.GONE
        } else {
            val total = ChronoUnit.DAYS.between(selected.first, selected.last).toInt() + 1
            val processed = ChronoUnit.DAYS.between(selected.first, selected.nextDay).toInt()
            val label = when {
                historyRunning -> "Current batch"
                state.pending != null -> "Saved batch"
                else -> "Next batch"
            }
            val measurements = ReviewedMetric.entries.filter { it.readPermission in selected.allowedMeasurements }
                .joinToString(", ") { it.label }
            historyText.text = buildString {
                append("${selected.first} to ${selected.last} · ${selected.zoneId}\n")
                append("$processed of $total dates processed · ${selected.updatedDays} server days updated\n")
                append("$label: ${selected.nextDay} to ${selected.chunkEnd} · ${selected.zoneId}\n")
                append("Destination: ${paired?.origin}\n")
                append("Measurements: $measurements")
                if (state.pending != null) {
                    append("\nSaved sequence ${state.pending.sequence}. Settle this batch before ending the import.")
                }
                if (state.conflictExpected != null) append("\n${historyConflictMessage(state)}")
            }
            historyProgress.visibility = View.VISIBLE
            historyProgress.max = total
            historyProgress.progress = processed
        }
        resumeHistoryButton.visibility = if (selected != null && !historyRunning) View.VISIBLE else View.GONE
        resumeHistoryButton.isEnabled = !busy && pairingReady && availability == HealthConnectClient.SDK_AVAILABLE &&
            state?.initialResumeSequence == null
        pauseHistoryButton.visibility = if (historyRunning) View.VISIBLE else View.GONE
        pauseHistoryButton.isEnabled = !historyPauseRequested
        endHistoryButton.visibility = if (selected != null && !historyRunning) View.VISIBLE else View.GONE
        endHistoryButton.isEnabled = !busy && selected != null && state.pending == null
    }

    private fun automaticStatusText(enabled: Boolean): String {
        if (queue?.state?.historyImport != null) {
            return if (enabled) "Paused while your history import is saved." else "Off. Finish the saved history import to turn on automatic sync."
        }
        if (!enabled) return when {
            !backgroundAvailable -> "Automatic sync requires a Health Connect version with background access."
            queue == null -> "Automatic sync uses a Fitness Log device key."
            else -> "Off. Turn on automatic sync to send the measurement types you allowed to your server about once a day."
        }
        val result = when (automaticStatusForDisplay(automaticStore.status(), queue?.state)) {
            AutomaticSyncStatus.UNAVAILABLE -> "Paused. Background access is unavailable in Health Connect."
            AutomaticSyncStatus.NEEDS_ACCESS -> "Paused. Check background and measurement access in Health Connect settings."
            AutomaticSyncStatus.SLEEP_STAGES_OFF -> "Paused. The saved batch includes sleep stages. Turn on Share sleep stages to resume."
            AutomaticSyncStatus.KEY_REQUIRED -> "Paused. Enter the current Fitness Log device key under Server. Any saved batch can be retried."
            AutomaticSyncStatus.MANUAL_PENDING -> "Paused. Review the saved batch below before automatic sync can continue."
            AutomaticSyncStatus.CONFLICT -> "Paused. Check the saved batch or server sequence below."
            AutomaticSyncStatus.REPORTING_TIMEZONE_CHANGED -> "Paused. Choose Review server reporting timezone before syncing."
            AutomaticSyncStatus.NO_DATA -> "On. Health Connect returned no recent readings."
            AutomaticSyncStatus.UPLOADED -> "On. Recent totals reached your server."
            AutomaticSyncStatus.RETRYING -> "Waiting to retry. Check the paired server and connection."
            else -> "On. Waiting for Android to run the next sync."
        }
        val lastUpload = automaticStore.lastUpload() ?: return result
        val date = DateTimeFormatter.ofLocalizedDateTime(FormatStyle.SHORT)
            .withZone(paired?.zone ?: ZoneId.systemDefault()).format(lastUpload)
        return "$result\nLast automatic upload $date"
    }
}

class PrivacyActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val page = healthPage()
        page.heading("Health Connect privacy", 28f)
        page.paragraph("Choose which measurements to share in Health Connect. Fitness Log Sync supports activity, sleep, heart rate and HRV (RMSSD), blood oxygen, respiratory rate, blood pressure, weight, body fat, lean mass, body temperature, VO₂ max, hydration, nutrition, and blood glucose. A recent report covers seven completed days. With a device key, you can choose earlier dates and decide whether Fitness Log may read older records.")
        page.paragraph("Share sleep stages is off until you turn it on for the paired server. Health Connect’s sleep permission still controls access. Only daily stage durations go to the server.")
        page.paragraph("Reviewed reports go to your saved HTTPS server after you tap Upload. Longer history imports send the approved date range and measurements in batches while the app is open. Automatic sync covers recent days and the measurements you allowed when you turned it on. Android Keystore protects the saved key, history progress, and pending reports.")
        page.paragraph("Weight correction tracking keeps an encrypted Health Connect checkpoint and the source identifiers associated with confirmed weight uploads. Fitness Log asks you to review corrections before sending them.")
        page.paragraph("Health Connect settings control which types the app may read. Disconnecting removes the saved pairing from this phone. It leaves totals you already uploaded on your Fitness Log server.")
        page.button("Done", ::finish)
    }
}

private val ink = Color.rgb(27, 47, 42)

private fun ComponentActivity.healthPage(): LinearLayout {
    enableEdgeToEdge()
    val scroll = ScrollView(this).apply {
        isFillViewport = true
        setBackgroundColor(Color.rgb(245, 248, 243))
    }
    ViewCompat.setOnApplyWindowInsetsListener(scroll) { view, windowInsets ->
        val insets = windowInsets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
        view.setPadding(insets.left, insets.top, insets.right, insets.bottom)
        windowInsets
    }
    val body = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        val spacing = resources.displayMetrics.density
        setPadding((22 * spacing).toInt(), (16 * spacing).toInt(), (22 * spacing).toInt(), (24 * spacing).toInt())
    }
    scroll.addView(body, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
    setContentView(scroll)
    return body
}

private fun LinearLayout.heading(title: String, size: Float = 20f) {
    val label = paragraph(title, size)
    label.setTypeface(null, Typeface.BOLD)
}

private fun LinearLayout.paragraph(value: String, size: Float = 15f): TextView =
    TextView(context).apply {
        text = value
        textSize = size
        setTextColor(ink)
        val spacing = resources.displayMetrics.density
        setPadding(0, (6 * spacing).toInt(), 0, (6 * spacing).toInt())
        this@paragraph.addView(this)
    }

private fun LinearLayout.field(title: String, hintText: String): EditText {
    val label = paragraph(title)
    return EditText(context).apply {
        id = View.generateViewId()
        hint = hintText
        setSingleLine()
        label.labelFor = id
        this@field.addView(this)
    }
}

private fun LinearLayout.button(title: String, action: () -> Unit): Button =
    Button(context).apply {
        text = title
        isAllCaps = false
        setOnClickListener { action() }
        this@button.addView(this, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
        ))
    }
