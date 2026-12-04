# Fitness Log Health Connect companion

The Android companion can send **activity, sleep, vitals, body measurements, and VO₂ max** to a self-hosted Fitness Log. Use the same server for the companion and your Fitness Log web app. [Privacy and data handling](../../docs/privacy.md)

## Build

Use Android SDK platform **36.1**, build tools **36.1.0**, and a compatible JDK. Android Gradle Plugin 9.2 requires JDK 17 or newer. The host can use the Android SDK command-line tools. Set `ANDROID_HOME` to the SDK and set `JAVA_HOME` if Java is unavailable on your path. The supplied wrapper downloads Gradle **9.9.2** and verifies its pinned SHA-256. [Official Gradle distribution checksum](https://services.gradle.org/distributions/gradle-9.9.2-bin.zip.sha256)

On macOS or Linux, run the wrapper from this directory.

```sh
./gradlew :app:assembleDebug :app:testDebugUnitTest
```

In Windows PowerShell, use the batch wrapper.

```powershell
.\gradlew.bat :app:assembleDebug :app:testDebugUnitTest
```

The debug APK is written to `app/build/outputs/apk/debug/app-debug.apk`. The app supports Android 9 and newer on devices where Health Connect is available. Android 14 and newer include Health Connect. Android 9–13 requires a supported provider installation. [Health Connect setup](https://developer.android.com/health-and-fitness/health-connect/get-started) · [Android Gradle Plugin compatibility](https://developer.android.com/build/releases/agp-9-2-0-release-notes)

### Verify an unsigned release build

The audit uses Python 3 and the Android SDK Command-line Tools in addition to the SDK and Build Tools above. Run these commands from `clients/android`.

```sh
sdkmanager --sdk_root="$ANDROID_HOME" 'cmdline-tools;latest'
./gradlew --no-daemon :app:assembleRelease :app:bundleRelease :app:lintRelease :app:dumpReleaseBundleManifest
python3 tools/verify_release.py
```

On Windows, use `gradlew.bat` and `py -3 tools/verify_release.py`. The audit checks both packaged manifests for the expected Health Connect read permissions, provider package visibility, permission rationale entry points, disabled cleartext traffic, and backup settings. It also checks the cloud and device-transfer exclusions in the compiled APK, plus license and attribution bytes in both archives. The APK and AAB are written to `app/build/outputs/apk/release/` and `app/build/outputs/bundle/release/`. The release APK requires signing before installation. The app bundle is used to generate signed APKs for distribution. [Android command-line builds](https://developer.android.com/build/building-cmdline) · [Android backup rules](https://developer.android.com/identity/data/autobackup)

### Sign and verify a release APK for private installation

Build the unsigned release first. On macOS or Linux, sign a separate copy with a private keystore. Keep the keystore and the signed APK outside the checkout. Use the same key for future updates of this installation. The example uses an existing `fitness-log` key alias. [Android app signing](https://developer.android.com/studio/publish/app-signing)

```sh
apk_tools="$ANDROID_HOME/build-tools/36.1.0"
unsigned_apk=app/build/outputs/apk/release/app-release-unsigned.apk
signed_apk="$HOME/fitness-log-release.apk"
"$apk_tools/zipalign" -c -P 16 4 "$unsigned_apk"
"$apk_tools/apksigner" sign --ks /path/to/private-key.p12 --ks-key-alias fitness-log \
  --v1-signing-enabled false --out "$signed_apk" "$unsigned_apk"
python3 tools/verify_release.py --signed-apk "$signed_apk" \
  --certificate-sha256 'SHA-256 fingerprint from your signing certificate'
```

Get the expected fingerprint with `keytool -list -v -keystore /path/to/private-key.p12 -alias fitness-log` or use the fingerprint you recorded when creating the key. The verifier checks the Android signature, the selected signer, alignment and the bytes of every compiled APK entry against the audited unsigned build. Verify the package before installing it on a separate test device. Android requires the signing key to match for an update to an already installed package. [APK signature verification](https://developer.android.com/tools/apksigner) · [APK alignment](https://developer.android.com/tools/zipalign) · [Physical test cases](../../docs/mobile-release-verification.md#physical-test-gates)

### Build a separate physical QA app

Run the release build with the QA option from `clients/android`.

```sh
./gradlew --no-daemon -PfitnessLogQa=true \
  :app:assembleRelease :app:bundleRelease :app:dumpReleaseBundleManifest
python3 tools/verify_release.py --qa
```

Sign `app/build/qa/outputs/apk/release/app-release-unsigned.apk` using the signing steps above and a dedicated local test key. Add `--qa` when verifying the signed copy. This creates **Fitness Log Sync QA** under `org.fitnesslog.health.qa` with its own local app storage. The regular build command still produces `org.fitnesslog.health` under `app/build/outputs/`. Local signing and auditing require no Google account. [Android application IDs](https://developer.android.com/build/configure-app-module) · [Android app signing](https://developer.android.com/studio/publish/app-signing)

Use a dedicated phone with only synthetic Health Connect records. Package isolation separates the app’s settings, key and queue. Health Connect grants can give a QA app access to data already in the phone’s Health Connect store. Use the [disposable Health Connect fixture](../../docs/mobile-release-verification.md#run-a-disposable-native-health-server) to verify pairing and one Steps upload. [Health Connect test toolbox](https://developer.android.com/health-and-fitness/health-connect/test/health-connect-toolbox)

### Install the signed APK on a phone

Install Android SDK Platform Tools, enable USB debugging on the Android phone, and approve the computer on the phone after plugging it in. Find the intended phone in `adb devices` and replace the example serial and APK path below. The same commands work in PowerShell when `adb` is on your `PATH`. [Android Debug Bridge](https://developer.android.com/tools/adb#install)

```sh
adb devices
adb -s PHONE_SERIAL install -r /path/to/fitness-log-release.apk
```

`-r` keeps the pairing and queue when installing an update with the same signing key. Open **Fitness Log Sync** on the phone to continue. [Android device targeting](https://developer.android.com/tools/adb#directingcommands)

## Pair and sync

1. Provide a trusted HTTPS origin the phone can reach. In the web app, sign in as the owner and create a **Health Connect** pairing code under **Settings**. [Versioned Health API setup](../../docs/mobile-health.md#versioned-native-upload-api)
2. In **Fitness Log Sync**, enter the HTTPS origin and paste the code into **Pairing code or device key**. Tap **Save server**. Check the displayed destination, then tap **Pair phone**. The app uses the server’s reporting timezone and stores the resulting device key with Android Keystore. Create a fresh code if the first one expires or a network interruption leaves the result unknown.
3. Use **Choose read access** to select the measurements you want to share. Review covers the types you granted. Upload and retry check that access is still granted for every type in that report.
4. Tap **Review recent totals** to see the date range, coverage and saved destination. Tap **Upload reviewed totals** to send the report to that server.

To pair manually, paste a device key beginning with `h1_`, enter the same IANA reporting timezone as the server, and tap **Save server**. Existing installations can also use their configured [shared ingest token](../ios/README.md). If a reviewed upload is already saved on this phone, retry it or explicitly discard it before using a new pairing code.

Recent review uses the last seven completed reporting dates, ending yesterday. Activity and body weight use midnight boundaries in the server’s reporting timezone. Sleep uses prior noon through noon so overnight sleep is assigned to the later reporting date. Health Connect handles supported overlapping-source aggregation. Missing, inaccessible, and out-of-range values are omitted. A measured zero stays zero. [Health Connect aggregation](https://developer.android.com/health-and-fitness/health-connect/aggregate-data)

- **Sleep stages** require Health Connect sleep access, a Fitness Log device key, a compatible server and **Share sleep stages** on this phone. Enable it before reviewing a report or running automatic sync. For each reporting date, the companion picks one recording app and available device identity based on the most classified sleeping time. It clips stages to that date’s noon boundary and resolves overlapping classified intervals from that source by most recently modified record. It uploads whole minutes of light, deep, REM and explicitly awake time if any explicit sleeping stage was present. Unknown stage, out-of-bed status and gaps contribute no minutes. The query looks back two days at the start of a range to account for overlapping sessions and retries at the original boundary if the provider denies older access. Health Connect’s usual sleep total remains available when the raw stages cannot be read. Switching off affects new reports. A saved batch keeps the previously reviewed values for retry. [Health Connect sleep session record](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/SleepSessionRecord) · [Health Connect history limits](https://developer.android.com/health-and-fitness/health-connect/read-data#read-data-older-than-30-days)
- **Active energy** uses Health Connect’s daily active calories total in kilocalories (`health.activeEnergyKcal`). It covers energy from activity above the basal amount and uses Health Connect’s source aggregation. [Health Connect active calories](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/ActiveCaloriesBurnedRecord) · [Health Connect aggregation](https://developer.android.com/health-and-fitness/health-connect/aggregate-data)
- **Recorded total energy** uses the kilocalories written to Health Connect as Total calories burned records. It sends `health.totalEnergyKcal` and `health.totalEnergyCoverageSeconds` together. Coverage counts elapsed seconds in the recorded portions of the reporting date, including during daylight-saving changes. Gaps contribute neither calories nor coverage. A recorded zero with coverage stays zero. A date with less than one whole recorded second stays blank. This requires the **Total calories burned** read permission, a Fitness Log device key, and a server that advertises `recordedTotalEnergy`. An existing automatic sync choice keeps its saved permissions. To add this measurement to automatic sync, grant the permission and turn automatic sync off and on again. [Health Connect Total calories burned record](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/TotalCaloriesBurnedRecord)

  Each reporting date uses the app origin with the most covered time after overlaps are merged. A tie uses the most recently modified record, followed by app package name. Within that origin, the newest overlapping record wins, with a stable record identifier as the tie-break. If a record crosses midnight or an overlap replaces part of it, the companion assigns calories in proportion to the elapsed share of its original interval. The companion uploads the totals and coverage only. Health Connect can fill missing time in its aggregate with derived calories, so this measurement reads raw records. [Android 16 total-calories aggregation source](https://android.googlesource.com/platform/packages/modules/HealthFitness/+/android16-release/service/java/com/android/server/healthconnect/storage/datatypehelpers/TotalCaloriesBurnedRecordHelper.java#101)

  Health Connect filters raw records by their start time. A reporting date can include a record that started on the previous local date. An interval beginning before that can fall outside this lookback, and Android can withhold older records at the permission boundary. If the provider rejects the lookback, the companion retries from the first requested day in the block. On a paging error or an oversized reply, the import pauses without advancing past the affected block. A subtotal can therefore represent only part of the day. [Health Connect raw reads and history limits](https://developer.android.com/health-and-fitness/health-connect/read-data)
- **Distance** uses the daily Health Connect total in kilometres (`health.distanceKm`) with Health Connect’s source-priority aggregation. Health Connect supplies a general distance record, so this total has its own field independent of walking, running, cycling, and swimming distances. [Health Connect distance records](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/DistanceRecord) · [Health Connect aggregation](https://developer.android.com/health-and-fitness/health-connect/aggregate-data)
- **Floors climbed** uses the daily Health Connect total (`health.flightsClimbed`) and keeps fractional floors when the source reports them. [Health Connect floors climbed](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/FloorsClimbedRecord)
- **Average heart rate** and **resting heart rate** use the daily Health Connect averages in beats per minute (`health.heartRateBpm` and `health.restingHeartRateBpm`). Resting heart rate comes from dedicated resting records. Measurements from multiple reporting apps can contribute to the average. [Health Connect heart rate](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/HeartRateRecord) · [Health Connect resting heart rate](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/RestingHeartRateRecord) · [Health Connect aggregation](https://developer.android.com/health-and-fitness/health-connect/aggregate-data)
- **Heart rate variability (RMSSD)** uses the latest Health Connect RMSSD reading on each completed reporting date. It sends `health.hrvRmssdMs` in milliseconds when you grant **Heart rate variability** read access and the paired server advertises `hrvRmssd`. This requires a device key. If you grant access after turning on automatic sync, re-enable automatic sync to include it. Apple Health’s SDNN appears separately in Progress. [Health Connect HRV record](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/HeartRateVariabilityRmssdRecord) · [Apple Health HRV](https://developer.apple.com/documentation/healthkit/hkquantitytypeidentifier/heartratevariabilitysdnn)
- **Blood oxygen** and **respiratory rate** use the latest Health Connect measurement per reporting date in percent (`health.bloodOxygenPct`) and breaths/minute (`health.respiratoryRate`). These are general daily readings, with measurement context supplied by the recording source. [Health Connect oxygen saturation](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/OxygenSaturationRecord) · [Health Connect respiratory rate](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/RespiratoryRateRecord)
- **Blood pressure** uses both numbers from the latest complete Health Connect blood-pressure record per reporting date. Fitness Log sends the systolic and diastolic measurements together in mmHg (`health.systolicMmHg`, `health.diastolicMmHg`) under the blood-pressure read permission. [Health Connect blood pressure](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/BloodPressureRecord)
- **Hydration** uses the Health Connect total in millilitres (`health.waterMl`). **Nutrition** brings in dietary energy in kilocalories, carbohydrates, protein, fat, fibre and sugar in grams, and sodium and caffeine in milligrams. When the paired server supports micronutrients, Nutrition also includes recorded vitamin D and B12 in micrograms and iron and calcium in milligrams. Hydration and Nutrition have separate read permissions. Health Connect combines these records across apps, so duplicate entries can contribute twice. Fitness Log checks any nutrition total that rounds to zero for a recorded amount of that nutrient on the reporting day. [Health Connect aggregate types and duplicate data](https://developer.android.com/health-and-fitness/health-connect/aggregate-data#duplicate-data)
- **Additional micronutrients** use the same optional **Nutrition** read permission. With a device key and a server that advertises `expandedMicronutrients`, the companion can include recorded potassium, magnesium, zinc, and vitamin C in milligrams. Availability depends on what the recording app and Health Connect provide. A server without the expanded capability continues to receive the nutrition totals it already supports. [Health Connect nutrition records](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/NutritionRecord)
- **Blood glucose** uses its own read permission. Fitness Log averages the readings measured within each reporting date and sends the daily mean in mg/dL (`health.bloodGlucoseMgDl`). Days without readings stay blank. [Health Connect blood glucose](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/BloodGlucoseRecord)
- **Weight** uses the latest reading by measurement time for each reporting date in kilograms (`health.weightKg`). When readings share that time, Fitness Log chooses the most recently modified record and uses its Health Connect record ID to break any remaining tie. Sync and correction review use the same choice. A weight you logged manually takes precedence in Progress. [Health Connect weight records](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/WeightRecord)
- **Body fat, lean body mass, body temperature, and VO₂ max** each use that day’s latest native measurement. Their units are percent (`health.bodyFatPct`), kilograms (`health.leanMassKg`), degrees Celsius (`health.bodyTempC`), and mL/kg/min (`health.cardioFitness`). Body temperature comes from dedicated body-temperature records. A source may supply a measured or estimated VO₂ max. Each type has its own read permission. [Health Connect data types](https://developer.android.com/health-and-fitness/health-connect/data-types) · [Health Connect VO₂ max](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/Vo2MaxRecord)
- **Exercise** uses Health Connect’s daily aggregate for recorded workout duration (`health.exerciseMinutes`). Health Connect resolves overlapping recordings through its Activity source order. With past-data access already granted, recent review, automatic sync, and date-range review ask Health Connect for one preceding interval so it can count workouts already in progress at midnight. The interval has the same elapsed length as the reporting day. The report keeps only the total for each requested day. The ordinary daily aggregate is used when past-data access is withheld or grouped reads are unavailable. Dates without a provider result stay blank. [Health Connect exercise sessions](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/ExerciseSessionRecord) · [Native verification](../../docs/mobile-release-verification.md#android-exercise-duration)

Each upload updates only the dates and fields it includes. The device-key path keeps totals separate by device. A shared ingest token updates the legacy journal, where values from another provider or manual entry on the same date can be replaced. Use Health Connect settings to change or revoke read access and manage server records within Fitness Log.

### Sync recent totals automatically

After pairing with a device key and granting at least one measurement type, use **Turn on automatic sync** and approve background read access in Health Connect. This option is available when the installed provider supports background reading. The companion uses WorkManager to review the last seven completed days and upload them to the currently paired server. It requests a daily run with network connectivity. Android can delay runs based on device and system conditions. The automatic sync section displays the latest status and the last confirmed upload. [Health Connect background reads](https://developer.android.com/health-and-fitness/health-connect/read-data#background-read-example) · [WorkManager periodic work](https://developer.android.com/develop/background-work/background-tasks/persistent/getting-started/define-work)

Manual reports and long history imports require your approval. Automatic sync covers the measurement types you allowed when you turned it on. To include a newly allowed type, turn automatic sync off and on again. An automatic upload keeps its exact saved payload for a retry. The worker pauses while a history import is saved, when a manual or conflicting upload is in the queue, or when Health Connect access changes. **Turn off automatic sync** stops future runs and leaves any saved batch available for manual retry. A request already in flight can finish. Disconnecting or changing the paired server, device, or reporting timezone also turns off automatic sync.

After the server confirms a saved automatic upload, the same run checks the last seven completed days again using your current permissions and automatic sync choices. It uploads another batch when those daily totals differ from the saved report.

If Fitness Log rejects the device key, enter the current key for the same device under **Server** and tap **Save server**. Automatic sync keeps its existing schedule and measurement choices. If a batch is saved, use **Retry saved batch** to send it immediately. With older servers that lack Health sync capability discovery, the companion can still use the existing baseline sync. [Device keys and recovery](../../docs/mobile-health.md#pair-from-settings)

If the server temporarily cannot confirm support for an optional measurement you approved, Android retries that run before preparing a report. Older servers continue receiving the measurements they support.

If Android withdraws access while a new report is being prepared, the worker can retry using the measurements you still allow. Once an upload may have started, its original batch stays saved for an authorized retry.

If you turn off **Share sleep stages** while an automatic batch with stages is already saved, automatic sync pauses that batch. The app keeps the saved data for review. A fresh report that has not started an upload can be prepared again with sleep duration only.

### Bring in earlier dates

1. Pair with a Fitness Log device key. Choose the measurements under **Choose read access**.
2. Select **Allow older Health Connect data** if the phone offers it and you want to extend your current access. The ordinary measurement permission request leaves that choice separate. Health Connect generally limits other apps' records to 30 days before the first measurement grant unless you allow older records. If you skip that grant, the date range still uses whatever Health Connect makes available. [Android history permissions](https://developer.android.com/reference/kotlin/androidx/health/connect/client/permission/HealthPermission#PERMISSION_READ_HEALTH_DATA_HISTORY())
3. Use **Review a date range** and enter the first and last completed dates as `YYYY-MM-DD`. You can choose dates back to 1901-01-01. Ranges of up to 90 days show available coverage and an **Upload reviewed totals** button. Ranges over 90 days show the dates, reporting timezone, measurement categories and HTTPS destination for a single **Import history** confirmation.
4. Keep Fitness Log Sync open during a long import. It reads and sends up to 90 days at a time, skips windows without readings, and saves its place on the phone after each server receipt. **Pause after this batch** lets an upload already underway finish. If you leave the app, lose your connection, or restart the phone, use **Resume history import**. An interrupted request retries the exact saved body and sequence before the next date window begins.

A temporary failure while checking server features or reading approved sleep stages pauses the import. A history import approved with sleep stages also pauses if sharing is still on and the server cannot confirm stage support. **Resume history import** retries the same date window. You can turn off stage sharing to import sleep duration in future batches. When Health Connect successfully returns an empty window, the import can continue to the next dates.

Health Connect still controls which dates and measurements are readable. Before sending a saved batch, the long import checks the measurement categories you approved and any older-data grant used to read that batch. If either has changed, it pauses at the same batch. Restore the permissions in Health Connect and resume. If Android blocks the older dates, grant older access when the device offers it. Missing measurements produce no readings and leave earlier server values intact. You can **End saved import** between confirmed batches. If a batch remains unsettled and you need to leave this pairing, **Discard saved batch and disconnect** asks you to confirm removing the local queue. Totals already accepted by the server stay there.

### Recover a device-key upload

The companion encrypts each reviewed batch with Android Keystore before starting its upload. It checks Health Connect access again after saving or reopening the batch and before opening the HTTPS connection. If access changed, restore the required permissions to retry or discard the batch. **Retry saved batch** reuses the saved UUID, sequence, and exact JSON body, including after relaunch. Rotating the key of the same device preserves its queue. A successful receipt with the matching sequence advances the queue by one.

If the server reports a different sequence, the batch stays saved. For an initial local batch at sequence 1, **Resume at server sequence** can prepare a new batch at the higher sequence the server reports for that key. Use it only when this phone should continue that device’s history. Resume supplies a new UUID and waits for another tap before sending. Other conflicts require checking the paired device on the server and retrying the original batch, or using **Discard saved batch and disconnect** to reset the local queue intentionally. Discarding local data cannot undo a server receipt. Disconnecting removes the saved local pairing.

### Review weight corrections

1. With a device key and body-weight read access, tap **Review weight corrections** to start tracking. Confirmed uploads made after tracking starts link the latest native weight record to its reporting date. Tracking keeps the 90 most recent tracked dates for this device and reporting timezone. The Health Connect identifiers and checkpoint stay in the encrypted queue on this phone. [Health Connect changes](https://developer.android.com/health-and-fitness/health-connect/sync-data)
2. Tap **Review weight corrections** again. Fitness Log can offer an edit or a newly added weight when that record is now the latest on the same completed, tracked reporting date. An explicit deletion of the tracked record can offer another reading from that date, or a removal when the complete day is accessible and no replacement exists. An edit that moves dates or a reading that cannot be verified keeps the saved weight. Older dates may need the separate history permission for a complete read. Before **Upload weight correction**, Fitness Log checks those dates again. If a reading, access, or the reporting window changed, review the correction again before sending. The matching receipt advances the checkpoint, including when the server already has the reviewed value. [Health Connect changes](https://developer.android.com/health-and-fitness/health-connect/sync-data#process-data-changes)
3. If access changes, a checkpoint expires, or a previous upload has no tracked identifier, Fitness Log keeps the saved weight. For an expired checkpoint, the companion restarts tracking for future changes. A manual date-range review can still upload current readings you can access. An interrupted approved correction keeps its exact saved payload for retry. A sequence conflict requires a fresh correction review after repairing the pairing.

Automatic sync can update tracked record identifiers when a regular weight report reaches the server. It never schedules a correction or sends a removal. The remaining measurements support rereading and replacing values that Health Connect supplies.

## Validation boundaries

The JVM tests cover reporting dates, optional fields, recent and historical read requests, and automatic upload state and retries. The emulator tests check the installed provider and a WorkManager run with background access withheld. Use the [native verification guide](../../docs/mobile-release-verification.md) to verify grants, physical scheduling, and networked sync on a signed build.
