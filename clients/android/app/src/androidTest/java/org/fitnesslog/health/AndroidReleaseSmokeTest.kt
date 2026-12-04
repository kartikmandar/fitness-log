package org.fitnesslog.health

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.SystemClock
import android.view.View
import android.view.ViewGroup
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.Button
import android.widget.EditText
import android.widget.Switch
import android.widget.TextView
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.workDataOf
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.time.LocalDate
import java.time.ZoneId
import java.util.concurrent.TimeUnit

@RunWith(AndroidJUnit4::class)
class AndroidReleaseSmokeTest {
    private val context: Context
        get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val deviceId = "A".repeat(22)
    private val syntheticKey = "h1_$deviceId.${"B".repeat(43)}"
    private val totals = mapOf(LocalDate.of(2026, 1, 8) to DailyTotals(activeEnergyKcal = 0.0, weightKg = 76.25))
    private val zone = ZoneId.of("UTC")

    @Before
    fun requireDisposableFixture() {
        assumeTrue("Use a disposable Android emulator for synthetic health checks.", Build.HARDWARE in setOf("ranchu", "goldfish"))
        assertNull("Start with an unpaired test installation.", PairingRepository(context).read())
    }

    @Test
    fun firstLaunchReflectsNativeHealthConnectAvailabilityAndDisablesUnpairedUploads() {
        @Suppress("DEPRECATION") // This overload also works on API 28 to 32.
        val manifestPermissions = context.packageManager.getPackageInfo(context.packageName, PackageManager.GET_PERMISSIONS)
            .requestedPermissions.orEmpty().filter { it.startsWith("android.permission.health.") }.toSet()
        assertEquals(HealthConnectReader.permissions + PERMISSION_READ_HEALTH_DATA_HISTORY + PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND,
            manifestPermissions)
        assertFalse("The regular measurement flow must omit history access.",
            PERMISSION_READ_HEALTH_DATA_HISTORY in HealthConnectReader.permissions)
        assertFalse("The regular measurement flow must omit automatic background access.",
            PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND in HealthConnectReader.permissions)
        assertTrue("Declare the supported measurement permissions.", manifestPermissions.containsAll(setOf(
            "android.permission.health.READ_ACTIVE_CALORIES_BURNED", "android.permission.health.READ_TOTAL_CALORIES_BURNED",
            "android.permission.health.READ_WEIGHT",
            "android.permission.health.READ_DISTANCE", "android.permission.health.READ_FLOORS_CLIMBED",
            "android.permission.health.READ_HEART_RATE", "android.permission.health.READ_RESTING_HEART_RATE",
            "android.permission.health.READ_HEART_RATE_VARIABILITY",
            "android.permission.health.READ_BODY_FAT", "android.permission.health.READ_LEAN_BODY_MASS",
            "android.permission.health.READ_BODY_TEMPERATURE", "android.permission.health.READ_VO2_MAX",
            "android.permission.health.READ_OXYGEN_SATURATION", "android.permission.health.READ_RESPIRATORY_RATE",
            "android.permission.health.READ_BLOOD_PRESSURE",
        )))
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                val views = descendants(activity.window.decorView).toList()
                assertTrue(views.filterIsInstance<TextView>().any { it.text.contains("No server is paired") })
                assertFalse(button(views, "Review recent totals").isEnabled)
                assertFalse(button(views, "Review a date range").isEnabled)
                assertFalse(button(views, "Turn on automatic sync").isEnabled)
                assertFalse(button(views, "Upload reviewed totals").isEnabled)
                assertEquals(
                    HealthConnectClient.getSdkStatus(activity) == HealthConnectClient.SDK_AVAILABLE,
                    button(views, "Choose read access").isEnabled,
                )
            }
        }
    }

    @Test
    fun nativeWorkerWithholdsReadsAndNetworkWithoutBackgroundAccess() {
        assumeTrue("This check requires an Android image with Health Connect.",
            HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE)
        val client = HealthConnectClient.getOrCreate(context)
        val before = runBlocking { client.permissionController.getGrantedPermissions() }
        assertFalse(PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND in before)
        val store = AutomaticSyncStore(context)
        val pairing = PairingRepository(context)
        val manager = WorkManager.getInstance(context)
        val settings = PairingSettings.parse("https://automatic-test.invalid", "UTC")
        val identity = HealthQueueIdentity(settings.origin.toASCIIString(), deviceId)
        val queue = HealthQueueRepository(context)

        try {
            store.disable()
            pairing.save(settings, syntheticKey)
            val chosen = setOf(ReviewedMetric.STEPS.readPermission)
            val consent = store.enable(settings, identity, chosen)
            assertEquals(chosen, store.current()?.measurements)
            runBlocking {
                scheduleAutomaticHealthSync(context, consent)
                scheduleAutomaticHealthSync(context, consent)
            }
            val periodic = manager.getWorkInfosForUniqueWork(AUTOMATIC_SYNC_WORK_NAME).get(5, TimeUnit.SECONDS)
            assertEquals(1, periodic.count { !it.state.isFinished })

            val work = OneTimeWorkRequestBuilder<AutomaticHealthSyncWorker>()
                .setInputData(workDataOf(AUTOMATIC_SYNC_CONSENT_KEY to consent.id)).build()
            manager.enqueue(work).result.get(5, TimeUnit.SECONDS)
            val deadline = SystemClock.elapsedRealtime() + 15_000
            var workState: WorkInfo.State? = null
            while (SystemClock.elapsedRealtime() < deadline) {
                workState = manager.getWorkInfoById(work.id).get(5, TimeUnit.SECONDS)?.state
                if (workState?.isFinished == true) break
                SystemClock.sleep(100)
            }
            assertEquals(WorkInfo.State.SUCCEEDED, workState)
            assertEquals(if (HealthConnectReader.backgroundAvailable(client)) AutomaticSyncStatus.NEEDS_ACCESS
                else AutomaticSyncStatus.UNAVAILABLE, store.status())
            assertEquals(HealthQueueState(), queue.read(identity))
            assertEquals(before, runBlocking { client.permissionController.getGrantedPermissions() })
            val preferences = context.getSharedPreferences("fitness_log_health_automatic", Context.MODE_PRIVATE)
            assertTrue(preferences.edit().remove("measurements").commit())
            assertEquals(originalAutomaticMeasurements, store.current()?.measurements)
            assertFalse(ReviewedMetric.HEART_RATE.readPermission in checkNotNull(store.current()).measurements)
            assertFalse(ReviewedMetric.VO2_MAX.readPermission in checkNotNull(store.current()).measurements)
            assertFalse(ReviewedMetric.BLOOD_PRESSURE.readPermission in checkNotNull(store.current()).measurements)
        } finally {
            store.disable()
            manager.cancelUniqueWork(AUTOMATIC_SYNC_WORK_NAME).result.get(5, TimeUnit.SECONDS)
            pairing.clear()
        }
    }

    @Test
    fun pairedHistoryControlsUseInstalledProviderCapabilityWithoutRequestingAccess() {
        assumeTrue("This check requires an Android image with Health Connect.",
            HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE)
        val client = HealthConnectClient.getOrCreate(context)
        val canRequestHistory = HealthConnectReader.historyAvailable(client)
        val before = runBlocking { client.permissionController.getGrantedPermissions() }
        assertFalse(PERMISSION_READ_HEALTH_DATA_HISTORY in before)
        val settings = PairingSettings.parse("https://history-test.invalid", "UTC")
        val pairing = PairingRepository(context)
        try {
            pairing.save(settings, syntheticKey)
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                await(scenario) { views -> button(views, "Review a date range").isEnabled }
                scenario.onActivity { activity ->
                    val views = descendants(activity.window.decorView).toList()
                    val historyAccess = button(views, "Allow older Health Connect data")
                    assertEquals(if (canRequestHistory) View.VISIBLE else View.GONE, historyAccess.visibility)
                    assertEquals(canRequestHistory, historyAccess.isEnabled)
                }
            }
            assertEquals(before, runBlocking { client.permissionController.getGrantedPermissions() })
        } finally {
            pairing.clear()
        }
    }

    @Test
    fun sleepStageSwitchDefaultsOffAndAppliesOnlyToTheCurrentPairing() {
        assumeTrue("This check requires an Android image with Health Connect.",
            HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE)
        val settings = PairingSettings.parse("https://sleep-share-test.invalid", "UTC")
        val identity = HealthQueueIdentity(settings.origin.toASCIIString(), deviceId)
        val pairing = PairingRepository(context)
        val queue = HealthQueueRepository(context)
        val stages = mapOf(LocalDate.of(2026, 1, 8) to DailyTotals(sleepStages = DailySleepStages(241, 53, 65, 0)))
        val empty = HealthQueueState()
        val saved = empty.queueReport(settings.zone, stages)
        try {
            pairing.save(settings, syntheticKey)
            queue.write(identity, empty, saved)
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                await(scenario) { views -> sleepStageSwitch(views).isEnabled }
                scenario.onActivity { activity ->
                    val control = sleepStageSwitch(descendants(activity.window.decorView).toList())
                    assertFalse(control.isChecked)
                    control.performClick()
                }
                await(scenario) { views -> sleepStageSwitch(views).isChecked && sleepStageSwitch(views).isEnabled }
                assertTrue(pairing.sharesSleepStages(settings, identity))
                scenario.recreate()
                await(scenario) { views -> sleepStageSwitch(views).isChecked && sleepStageSwitch(views).isEnabled }
                scenario.onActivity { activity ->
                    sleepStageSwitch(descendants(activity.window.decorView).toList()).performClick()
                }
                await(scenario) { views -> !sleepStageSwitch(views).isChecked && sleepStageSwitch(views).isEnabled }
                assertFalse(pairing.sharesSleepStages(settings, identity))
                assertEquals(saved.pending, queue.read(identity).pending)
            }
            pairing.setShareSleepStages(settings, identity, true)
            pairing.save(settings, "h1_$deviceId.${"C".repeat(43)}")
            assertTrue(pairing.sharesSleepStages(settings, identity))
            val newZone = PairingSettings.parse(settings.origin.toASCIIString(), "Europe/Rome")
            pairing.save(newZone, "")
            assertFalse(pairing.sharesSleepStages(newZone, identity))
            pairing.save(settings, "")
            assertFalse(pairing.sharesSleepStages(settings, identity))
            pairing.setShareSleepStages(settings, identity, true)
            val otherDevice = "D".repeat(22)
            pairing.save(settings, "h1_$otherDevice.${"E".repeat(43)}")
            assertFalse(pairing.sharesSleepStages(settings, HealthQueueIdentity(identity.origin, otherDevice)))
            pairing.save(settings, syntheticKey)
            assertFalse(pairing.sharesSleepStages(settings, identity))
        } finally {
            queue.clear(identity, queue.read(identity))
            pairing.clear()
        }
    }

    private fun sleepStageSwitch(views: List<View>): Switch =
        views.filterIsInstance<Switch>().single { it.text == "Share sleep stages" }

    @Test
    fun nativeCorrectionReviewRequiresWeightAccessBeforeTrackingOrQueuing() {
        assumeTrue("This check requires an Android image with Health Connect.",
            HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE)
        val client = HealthConnectClient.getOrCreate(context)
        val before = runBlocking { client.permissionController.getGrantedPermissions() }
        assertFalse(ReviewedMetric.WEIGHT.readPermission in before)
        val settings = PairingSettings.parse("https://correction-test.invalid", "UTC")
        val pairing = PairingRepository(context)
        val identity = HealthQueueIdentity(settings.origin.toASCIIString(), deviceId)
        try {
            pairing.save(settings, syntheticKey)
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                await(scenario) { views -> button(views, "Review weight corrections").isEnabled }
                scenario.onActivity { activity ->
                    button(descendants(activity.window.decorView).toList(), "Review weight corrections").performClick()
                }
                await(scenario) { views ->
                    views.filterIsInstance<TextView>().any { it.text.contains("Saved weights are kept") }
                }
            }
            assertEquals(HealthQueueState(), HealthQueueRepository(context).read(identity))
            assertEquals(before, runBlocking { client.permissionController.getGrantedPermissions() })
        } finally {
            pairing.clear()
        }
    }

    @Test
    fun nativeEncryptedQueueRetainsCorrectionMetadataAndOnlyAckMovesTheCheckpoint() {
        val identity = HealthQueueIdentity("https://correction-storage-test.invalid", deviceId)
        val queue = HealthQueueRepository(context)
        val date = LocalDate.of(2026, 1, 8)
        val empty = HealthQueueState()
        val sourceId = "synthetic-health-source-identifier"
        val token = "synthetic-first-weight-cursor"
        val next = "synthetic-next-weight-cursor"
        val tracked = HealthQueueState(weightMonitor = WeightChangeMonitor(token, zone.id, mapOf(date to sourceId)))
        val correction = tracked.queueReport(zone, mapOf(date to DailyTotals(clearWeight = true)), nextWeightToken = next)
        try {
            queue.write(identity, empty, tracked)
            queue.write(identity, tracked, correction)
            val reopened = HealthQueueRepository(context).read(identity)
            assertEquals(correction, reopened)
            assertEquals(token, reopened.weightMonitor?.token)
            val prefs = context.getSharedPreferences("fitness_log_health_queue", Context.MODE_PRIVATE)
            assertFalse(prefs.all.values.any { it.toString().contains(sourceId) || it.toString().contains(token) })
            queue.write(identity, reopened, reopened.confirmReceipt(1))
            assertEquals(WeightChangeMonitor(next, zone.id), queue.read(identity).weightMonitor)
        } finally {
            queue.clear(identity, queue.read(identity))
        }
    }

    @Test
    fun pairingKeySurvivesARepositoryReopenAndCanBeRemoved() {
        val settings = PairingSettings.parse("https://pairing-test.invalid", "UTC")
        val repository = PairingRepository(context)
        try {
            repository.save(settings, syntheticKey)
            val reopened = PairingRepository(context)
            assertEquals(settings, reopened.read())
            assertTrue("The synthetic token must decrypt with Android Keystore.", reopened.token(settings) == syntheticKey)
            val preferences = context.getSharedPreferences("fitness_log_health_pairing", Context.MODE_PRIVATE)
            assertTrue("Pairing must include encrypted token data.", preferences.contains("ciphertext"))
            assertFalse("Pairing must not persist the token in plaintext.", preferences.all.values.any {
                it.toString().contains(syntheticKey)
            })
        } finally {
            repository.clear()
        }
        assertNull(PairingRepository(context).read())
        assertThrows(IllegalArgumentException::class.java) { PairingRepository(context).token(settings) }
    }

    @Test
    fun pairingCodeShowsTheActualDestinationAndCannotOrphanASavedBatch() {
        val settings = PairingSettings.parse("https://pending-pair-test.invalid", "UTC")
        val identity = HealthQueueIdentity(settings.origin.toASCIIString(), deviceId)
        val pairing = PairingRepository(context)
        val queue = HealthQueueRepository(context)
        val baseline = HealthQueueState()
        val pending = baseline.queueReport(zone, totals)
        val code = "p1_" + "Z".repeat(32)
        try {
            pairing.save(settings, syntheticKey)
            queue.write(identity, baseline, pending)
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                await(scenario) { views -> button(views, "Save server").isEnabled }
                scenario.onActivity { activity ->
                    val views = descendants(activity.window.decorView).toList()
                    val fields = views.filterIsInstance<EditText>()
                    fields.single { it.hint == "https://fitness.example.org" }.setText("HTTPS://ENROLL-TEST.INVALID:443/")
                    val entry = fields.single { it.hint == "Paste a code or existing sync key" }
                    entry.setText(code)
                    assertFalse(entry.isSaveEnabled)
                    button(views, "Save server").performClick()
                }
                val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
                val deadline = SystemClock.elapsedRealtime() + 8_000
                var confirmed = false
                do {
                    val window = automation.rootInActiveWindow
                    val review = window?.findAccessibilityNodeInfosByText("https://enroll-test.invalid").orEmpty()
                    val action = window?.findAccessibilityNodeInfosByText("Pair phone")
                        .orEmpty().firstOrNull { it.isClickable }
                    if (review.isNotEmpty() && action != null) {
                        assertTrue(review.none { it.text?.contains(code) == true })
                        confirmed = action.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                        break
                    }
                    SystemClock.sleep(50)
                } while (SystemClock.elapsedRealtime() < deadline)
                assertTrue("The dialog shows the reviewed canonical HTTPS origin.", confirmed)
                await(scenario) { views -> views.filterIsInstance<TextView>().any {
                    it.text.contains("Retry the saved batch or discard it and disconnect before pairing this phone again.")
                } }
                scenario.onActivity { activity ->
                    val entry = descendants(activity.window.decorView).filterIsInstance<EditText>()
                        .single { it.hint == "Paste a code or existing sync key" }
                    assertTrue(entry.text.isEmpty())
                }
            }
            assertEquals(settings, pairing.read())
            assertEquals(syntheticKey, pairing.token(settings))
            assertEquals(pending, queue.read(identity))
        } finally {
            pairing.clear()
            queue.clear(identity, queue.read(identity))
        }
    }

    @Test
    fun encryptedOutboxRetainsExactReplayAndRejectsAStaleWriter() {
        val identity = HealthQueueIdentity("https://outbox-test.invalid", deviceId)
        val queue = HealthQueueRepository(context)
        val empty = HealthQueueState()
        assertEquals(empty, queue.read(identity))
        val queued = empty.queueReport(zone, totals, requiresHistoryAccess = true)
        try {
            queue.write(identity, empty, queued)
            val reopened = HealthQueueRepository(context)
            assertEquals(queued, reopened.read(identity))
            assertEquals(empty, reopened.read(identity.copy(origin = "https://different-outbox.invalid")))
            assertEquals(empty, reopened.read(identity.copy(deviceId = "C".repeat(22))))
            val preferences = context.getSharedPreferences("fitness_log_health_queue", Context.MODE_PRIVATE)
            val pending = checkNotNull(queued.pending)
            assertTrue("The outbox must store an encrypted record.", preferences.all.keys.any { it.startsWith("queue_") })
            assertFalse("The idempotency key and payload must not appear in plaintext.", preferences.all.values.any {
                it.toString().contains(pending.key) || it.toString().contains(pending.body)
            })
            assertThrows(IllegalStateException::class.java) { reopened.write(identity, empty, empty) }
            assertEquals(queued, reopened.read(identity))
            val accepted = queued.confirmReceipt(pending.sequence)
            reopened.write(identity, queued, accepted)
            assertEquals(HealthQueueState(nextSequence = 2L), HealthQueueRepository(context).read(identity))
        } finally {
            queue.clear(identity, queue.read(identity))
        }
    }

    @Test
    fun ungrantedReadAccessCannotAdvanceAnExistingOutbox() {
        assumeTrue("This check requires an Android image with Health Connect.",
            HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE)
        val availablePermissions = runBlocking {
            HealthConnectClient.getOrCreate(context).permissionController.getGrantedPermissions()
        }
        assertTrue("Leave Health Connect permissions off for this synthetic check.", availablePermissions.isEmpty())

        val settings = PairingSettings.parse("https://denied-upload-test.invalid", "UTC")
        val identity = HealthQueueIdentity(settings.origin.toASCIIString(), deviceId)
        val pairing = PairingRepository(context)
        val queue = HealthQueueRepository(context)
        val empty = HealthQueueState()
        val queued = empty.queueReport(zone, totals, requiresHistoryAccess = true)
        assertEquals(empty, queue.read(identity))
        try {
            pairing.save(settings, syntheticKey)
            queue.write(identity, empty, queued)
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                await(scenario) { views ->
                    views.filterIsInstance<Button>().any { it.text.toString() == "Retry saved batch" && it.isEnabled }
                }
                scenario.onActivity { activity ->
                    val views = descendants(activity.window.decorView).toList()
                    assertFalse(button(views, "Review recent totals").isEnabled)
                    button(views, "Retry saved batch").performClick()
                }
                await(scenario) { views ->
                    views.filterIsInstance<TextView>().any { it.text.startsWith("Access changed.") }
                }
            }
            assertEquals(queued, HealthQueueRepository(context).read(identity))
        } finally {
            pairing.clear()
            queue.clear(identity, queue.read(identity))
        }
    }

    private fun await(scenario: ActivityScenario<MainActivity>, condition: (List<View>) -> Boolean) {
        val timeout = SystemClock.elapsedRealtime() + 8_000
        do {
            var ready = false
            scenario.onActivity { activity -> ready = condition(descendants(activity.window.decorView).toList()) }
            if (ready) return
            SystemClock.sleep(50)
        } while (SystemClock.elapsedRealtime() < timeout)
        throw AssertionError("The Android screen did not reach the expected state.")
    }

    private fun button(views: List<View>, label: String): Button =
        views.filterIsInstance<Button>().single { it.text.toString() == label }

    private fun descendants(view: View): Sequence<View> = sequence {
        yield(view)
        if (view is ViewGroup) {
            for (index in 0 until view.childCount) yieldAll(descendants(view.getChildAt(index)))
        }
    }
}
