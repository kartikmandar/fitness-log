# Fitness Log for iPhone

This client opens the workouts and log from your own server and syncs daily Apple Health summaries. It runs on an iPhone with iOS 17 or later. An Apple Watch can contribute measurements through HealthKit on the iPhone. The server can run on any host supported by Fitness Log's Docker Compose setup. [Apple Health on iPhone](https://support.apple.com/guide/iphone/intro-to-health-data-iphbb8259c61/ios) · [Privacy and data handling](../../docs/privacy.md)

## Configure the server

Start with the [server setup](../../README.md). Set `FITNESSLOG_ORIGIN` to the final, trusted HTTPS origin reachable by the iPhone. A private VPN or reverse proxy works if the phone trusts its certificate. Set `FITNESSLOG_TIMEZONE` to the IANA reporting timezone you want to use, such as `America/Toronto` or `UTC`. Keep the same timezone in the server and iPhone client so dates, weekly progress, and overnight sleep line up.

### Pair with a one-time code

On the Fitness Log website, sign in as owner and generate an Apple Health pairing code under **Settings → Health devices**. On the iPhone, enter the final HTTPS address and paste the code under **Settings → Server connection**. Tap **Pair with code** and confirm the displayed address. The iPhone uses the server’s reporting timezone and stores the resulting device key in Keychain. You grant Health access separately.

The code expires after ten minutes and can be used once. If the connection drops before the iPhone confirms pairing, create a fresh code on the website. Review the listed devices there and revoke any unused pairing. A pending upload for the currently connected device must be completed before pairing a new one. Use the existing-key option below if you need to reconnect to the same device identity. [Apple URLSession redirect handling](https://developer.apple.com/documentation/foundation/urlsessiontaskdelegate/urlsession%28_%3Atask%3Awillperformhttpredirection%3Anewrequest%3Acompletionhandler%3A%29)

### Use an existing sync key

The [versioned native upload API](../../docs/mobile-health.md#versioned-native-upload-api) also accepts an operator-issued Apple Health device key. Run this to issue one, then transfer the resulting file through a private channel.

```sh
docker compose exec app python manage.py pair-health-device healthkit /data/health-device.key
```

Under **Server connection → Use an existing sync key**, type the server reporting timezone and paste its `h1_…` key. Either pairing method issues a key for the versioned endpoint. Each batch is saved in protected local storage before upload. After an interruption or app restart, the iPhone attempts a saved daily-summary batch before fetching new data. Approved weight corrections use a manual retry. The queue retains the body, request ID, and sequence until the server returns a valid receipt for the matching sequence. The phone sends measured values, including measured zeros, and omits unavailable metrics.

Use a new device ID when moving to another iPhone. Use the server's `rotate-health-device` command to replace the key for an existing device. Rotation preserves the queue and sequence for that server and device ID. If the server reports a conflict, the app pauses automatic uploads for that run and keeps the queued batch. Resolve the queue on the original phone or pair with a new device ID. Finish any saved batch before changing the reporting timezone on both ends. If your settings already changed, restore the timezone shown in the saved upload message and retry the original batch.

Versioned summaries appear in **Progress** and **Settings → Health metrics**. They fill gaps where the journal has no saved reading. The [owner health-data endpoint](../../docs/mobile-health.md#select-a-source-as-the-owner) also exposes source information. Disconnect removes the key from Keychain and stops uploads. The protected queue stays on this iPhone so reconnecting to the same server with the same device ID can resume a pending batch. Sign out in the workout view to end the separate owner session.

The companion can include recorded vitamin D and B12 in micrograms and iron and calcium in milligrams with versioned servers that support micronutrients. Servers that also support expanded micronutrients can receive potassium, magnesium, zinc, and vitamin C in milligrams. After updating the app and server, open **Manage Apple Health access** to allow the nutrient categories you want to share. Use **Sync all granted history** to backfill earlier recordings after granting access. [Apple nutrition types](https://developer.apple.com/documentation/healthkit/nutrition-type-identifiers) · [Daily totals and server compatibility](../../docs/mobile-health.md#recorded-vitamins-and-minerals)

### Shared sync key

For servers and dashboards using the existing endpoint, generate a shared key from the repository root in an interactive terminal. Copy the generated value directly to the iPhone app during pairing.

```sh
docker compose run --rm --no-deps app python manage.py generate-health-token
docker compose -f compose.yaml -f compose.health.yaml up -d --wait
```

The optional Compose override enables `/api/health-sync` using the key in the private data volume. Keep using both files when recreating the service with sync enabled. The key permits uploads. Workouts and records use the separate owner login. In this version a single ingest key is shared by devices paired to this installation. Run the same generation command with `--replace`, then restart the app service with both Compose files to rotate it. Re-enter the new key on retained phones. To disable sync, recreate the app with `compose.yaml` alone and no health token configuration. Existing summaries remain in the database. Disconnecting the client removes the sync key. Use **Sign out** on the web screen to end the owner session.

## Build and connect an iPhone

1. On a Mac, install Xcode with the iOS build tools and [XcodeGen](https://github.com/yonaskolb/XcodeGen). From this directory run `xcodegen generate` and open `FitnessLogHealth.xcodeproj`. The versioned project specification and Swift source are the build inputs.
2. In **Signing & Capabilities** for the `FitnessLogHealth` target, select your Apple developer team and choose a unique bundle identifier. Keep **HealthKit** and **Background Delivery** enabled. Build and install on your connected iPhone. The generated project is local, so select your signing settings again if you regenerate it. [Configure HealthKit](https://developer.apple.com/documentation/Xcode/configuring-healthkit-access)
3. Open the client and pair with a one-time code or an existing sync key under **Settings → Server connection**. Sign in with the owner password on the web screen if you also want to view or log workouts there.
4. On the unlocked iPhone, use **Allow Apple Health access** to choose which categories the client can read. Use **Sync recent days now** to check the connection, **Automatic sync** for background updates, or **Sync all granted history** to backfill. Keep the screen open for the initial history import. The phone retains a date checkpoint after each accepted chunk, so you can resume after an interruption. If an access request fails or times out, the saved date still applies. When Apple finishes the request, the next full history sync sends any saved upload before looking again for the oldest available recordings.

After you have made your choices, use **Health → profile picture → Privacy → Apps → Fitness Log** to change them. The **Manage Apple Health access** button can request access for new categories if Apple has any left to ask about. After changing access, tap this button and then **Sync all granted history** to scan from the oldest allowed recording. [Manage access in Apple Health](https://support.apple.com/en-us/108779)

With a device key, resuming history retries any saved batch with its original request ID. When the server confirms the receipt, Fitness Log saves the end of the queried window with it and continues from that date. If an Apple Health query fails or Fitness Log cannot confirm the server’s Health sync features, history sync pauses so you can retry the same dates. Requesting Apple Health access again starts a fresh history pass so newly allowed categories can contribute. A batch already saved before that request still retries as originally prepared.

iOS controls when background updates run. With automatic sync enabled and Body Mass read access granted, a new weight from Apple Health can trigger a recent sync on its own. An unlock or updates to steps, sleep, or workouts can trigger the same refresh. HealthKit can delay reads while the phone is locked. Updates that arrive during a read share a follow-up read. Opening the app also checks for saved uploads and refreshes totals if the last sync was at least five minutes ago. If background delivery setup fails, Fitness Log retries when you open the app or unlock the iPhone. Test actual background delivery with a signed build on a physical iPhone and the relevant Health permissions granted. [HealthKit background delivery](https://developer.apple.com/documentation/healthkit/executing-observer-queries)

Each fresh recent sync includes available nutrient totals for today and the previous six days when the paired server supports them. A nutrition-only update is picked up on the next automatic refresh or when you tap **Sync recent days now**. For recordings outside that window, use **Sync all granted history**.

When HealthKit reports a limited history window on iOS 27 or later, a category can sync only from the first reporting interval whose start the grant covers. Sleep uses the previous local noon and other totals use local midnight. Other categories on that date can still update, and the affected totals stay as previously saved. Apple may withhold a category’s readings without reporting an access boundary. [HealthKit authorization](https://developer.apple.com/documentation/healthkit/authorizing-access-to-health-data)

Blood pressure sync uses the latest complete Apple Health measurement within each reporting day. Both systolic and diastolic values must be readable from the same Apple Health correlation, and the measurement and both values must fall within that day. A partial reading or two standalone readings leave the saved blood pressure values in place. [Apple HealthKit correlations and read permissions](https://developer.apple.com/documentation/healthkit/hkcorrelationquery)

Workout time and count include each identified Apple Health workout once when its copies share an external UUID and agree on activity, start and end times, and active duration. A copy with pause events can provide the split across midnight. Separate workouts and copies with conflicting timing still count separately. Fitness Log uses the identifier only on the iPhone. A fresh sync recalculates the dates it reads, and saved batches keep their approved contents. [HealthKit external workout identifiers](https://developer.apple.com/documentation/healthkit/hkmetadatakeyexternaluuid)

Turning off automatic sync stops automatic uploads immediately. If iOS does not confirm that background delivery stopped, Fitness Log retries when the app returns to the foreground or the phone unlocks. Manual uploads remain available.

### Install the browser app and prepare offline workouts

In the iPhone companion, use the browser handoff under **Offline workouts** or **Settings → Install Fitness Log**. It opens your paired server’s HTTPS address in the default browser. Sign in with the owner password there if prompted. To install on your Home Screen, open the same address in Safari and use **Share → Add to Home Screen**. Then open the new icon and prepare **Offline workouts** there while connected. If your app or server does not show the handoff, enter the HTTPS address from **Settings → Server connection** in Safari. The native companion continues to handle Apple Health sync. [Home Screen setup](../../README.md#access-from-your-phone) · [Offline workout setup](../../docs/operations.md#offline-workouts)

### Share sleep stages

With a device key and Apple Health sleep access, enable **Settings → Sync to your server → Share sleep stages**. The first sync with this setting sends daily Light (Apple calls it Core), Deep, REM and Awake minutes to a compatible server. Recent sync covers the usual recent days. Use **Sync all granted history** again to add available stages to earlier nights. The setting starts off and resets when you disconnect or change server, device or reporting timezone. Turning it off leaves saved stages on the server and stops adding stages to new uploads. The app can still finish an upload already queued with this setting enabled.

Stages reflect the selected HealthKit source’s classified intervals between local noon and the following noon. The source with the most unambiguously staged sleep for that date takes precedence. Individual sample times and HealthKit source and device identifiers stay on the iPhone. Awake comes from explicit samples. Gaps, contradictory readings, In Bed and Asleep Unspecified time contribute no stage minutes. Apple Watch may omit Awake at either end of a sleep period. The daily sleep total continues to include measured time asleep even where stages are unavailable. [Apple HealthKit sleep analysis](https://developer.apple.com/documentation/healthkit/hkcategoryvaluesleepanalysis)

Fitness Log's web Settings still supports a manual Apple Health ZIP or XML import and exporting a Fitness Log backup. The native workout view opens the iOS share sheet for the Fitness Log backup. To obtain an Apple Health export, open Health, tap your account picture, and select **Export All Health Data**. [Apple's export instructions](https://support.apple.com/guide/iphone/iph5ede58c3d/ios)

## Review weight corrections

1. With an Apple Health device key and body-weight read access, tap **Settings → Weight corrections → Review weight corrections** to start tracking. Each confirmed weight upload after this point links the native sample to its reporting date. Tracking covers the 90 most recent tracked dates for this device and reporting timezone. The HealthKit identifiers and checkpoint stay in protected storage on this iPhone. [HealthKit anchored queries](https://developer.apple.com/documentation/healthkit/hkanchoredobjectquery)
2. Tap **Review weight corrections** again. The companion can offer a newly added weight if it is now the latest on a completed, tracked date. It also checks for explicit deletions of tracked samples. When a tracked sample was deleted and the companion finds no replacement, check the date in Apple Health before confirming removal of this iPhone’s synced value. HealthKit can withhold readings and keeps deletion notices for a limited time. An empty read or missing deletion notice keeps saved values intact. [HealthKit authorization](https://developer.apple.com/documentation/healthkit/authorizing-access-to-health-data) · [HealthKit deletion notices](https://developer.apple.com/documentation/healthkit/hkdeletedobject)
3. Use **Upload weight correction** for replacements or the explicit removal confirmation when prompted. These corrections apply to the paired device’s summaries. If sending was interrupted, open the same section and choose **Retry approved weight correction**. The protected queue keeps the exact approved request until the server acknowledges it. Finish the approved correction before changing this device’s reporting timezone.

Fitness Log checks the reviewed dates again before saving a new correction. If the latest visible weight has changed, review the correction again before sending. When Apple Health reports a limited weight-history window before or after the read, Fitness Log keeps the saved weight for any affected dates. If the saved HealthKit checkpoint becomes unreadable, the companion keeps the earlier weights. A fresh device key lets you start tracking again and retains the old device’s server records as a separate source. [HealthKit access boundaries](https://developer.apple.com/documentation/healthkit/hkhealthstore/getearliestauthorizedsampledate(for:completion:))

## Contributor checks

An unsigned simulator build checks project generation and Swift compilation. Background HealthKit, secure key rotation, and system permissions need a signed physical build.

```sh
xcodegen generate
xcodebuild -project FitnessLogHealth.xcodeproj -scheme FitnessLogHealth \
  -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath ./DerivedData CODE_SIGNING_ALLOWED=NO build
```

Run the synthetic queue and export filename checks on the Mac before a device test.

```sh
fitness_check=$(mktemp -d -t fitness-health-outbox-check)
xcrun --sdk macosx swiftc -swift-version 5 -warnings-as-errors \
  Sources/HealthTotals.swift Sources/HealthOutbox.swift Tests/HealthOutboxCheck.swift \
  -o "$fitness_check/outbox-check"
"$fitness_check/outbox-check"
xcrun --sdk macosx swiftc -swift-version 5 -warnings-as-errors \
  Sources/HealthTotals.swift Sources/HealthOutbox.swift Sources/HealthAccessRequest.swift \
  Tests/HealthAccessRequestCheck.swift -o "$fitness_check/access-request-check"
"$fitness_check/access-request-check"
xcrun --sdk macosx swiftc -swift-version 5 -warnings-as-errors \
  Sources/HealthTotals.swift Sources/HealthOutbox.swift Sources/PairingConfiguration.swift \
  Sources/HealthEnrollment.swift Tests/HealthEnrollmentCheck.swift -o "$fitness_check/enrollment-check"
"$fitness_check/enrollment-check"
xcrun --sdk macosx swiftc -swift-version 5 -warnings-as-errors \
  Sources/HealthTotals.swift Sources/HealthOutbox.swift Sources/HealthCapabilities.swift \
  Tests/HealthSleepStagesCheck.swift -o "$fitness_check/sleep-stages-check"
"$fitness_check/sleep-stages-check"
xcrun --sdk macosx swiftc -swift-version 5 -warnings-as-errors \
  Sources/FitnessLogExportFilename.swift Tests/FitnessLogExportFilenameCheck.swift -o "$fitness_check/export-filename-check"
"$fitness_check/export-filename-check"
```

Use a disposable server database and a dedicated test device or test measurements when possible.

- Start with an unconfigured app. Verify that HTTPS is required, the app still opens Settings after a rejected address, and automatic sync is off until explicitly enabled.
- Provision a test key on the server. Pair and sync recent days, restart the app, and sync again. Verify credentials persist across app restarts and that the browser's owner login and backup export are independent of the sync key.
- Select only steps and sleep. Compare a synthetic or known set of overlapping iPhone and Watch measurements against Apple Health. Check local dates around midnight and a clock transition in the configured timezone. Allow a broader scope and verify an older date after history import.
- On an iOS 27 signed fixture, sync a date with synthetic samples on both sides of the reported limited-access boundary. Restrict Apple Health access and sync again. Verify the previously saved total survives on that boundary date, an independently covered category can still change, and the affected category can update on later covered dates. The Mac fixture checks separate cutoffs and the sleep window across a daylight-saving transition.
- Verify an initial sync with Share sleep stages off contains only the sleep total. Enable the setting, sync against a compatible server and compare older staged nights after a history import. Disable the setting and verify future batches omit stages after any previously queued upload finishes. Check an older server or the shared sync key continues to accept ordinary sleep totals.
- Interrupt an import, open the app again, and confirm the next upload resumes from the accepted date. Repeat with a server outage. Lock and unlock the device while automatic sync is on and verify device-observed background delivery and eventual foreground recovery.
- Test both key types. With a device key, interrupt the server response after an accepted batch and relaunch the client. Verify the replay receipt keeps the sequence and that later fresh measurements advance it without adding duplicates. Use a second test install to verify a sequence conflict pauses without discarding the pending batch.
- On a signed fixture, start weight tracking and acknowledge a known sample through Fitness Log. Delete that sample in Apple Health, then review the change with and without another visible same-date sample. Check limited or revoked access separately, and verify a correction retry keeps its approved body after relaunch. The Mac fixture checks local change matching, removal confirmation, replacement, and exact replay. The disposable Simulator checks the correction control with Health permission withheld.
- Rotate or remove the server key. Confirm the old key fails, the new key works, and an HTTPS redirect cannot receive the sync request. Verify a rotated device key keeps the same queue and another device ID does not inherit it. Disconnect on the device and confirm subsequent launches remain disconnected. Reconnect with a different HTTPS origin and confirm the old server stays disconnected.

This client recomputes recent days and resumes historical queries from a date checkpoint. Broader observation-level correction coverage remains in the [mobile health roadmap](../../docs/mobile-health.md). The source is usable for development signing. Physical iPhone and App Store distribution checks are still required.
