# Operating Fitness Log

Use one Compose project and a private persistent volume per owner. The portable build starts with a single owner password. To replace it, run the interactive command from the README and restart the service. Store full database backups privately because they include logs, routines, equipment profiles, imported health summaries and server-side session hashes. The password file lives beside the database. SQLite backups also omit unused health pairing codes.

A full SQLite snapshot includes the supplemental routine schedule, saved checklists, and exercise favorites. Settings’ daily log JSON and workout CSV cover their respective journal data. Importing these files leaves supplemental records and favorites as saved. [Supplemental routine](training-programs.md#schedule-a-supplemental-routine) · [Exercise favorites](training-programs.md#favorite-exercises)

**Save day** sends the selected date and its entry to the owner API. The server checks the journal revision and confirms that date alone. The app can save a normal day even when a full-journal upload would exceed 16 MiB. Reading the full history and importing a bulk backup use their existing paths.

When using a private reverse proxy, set the exact public HTTPS origin and preserve its Host header on forwarded requests. Keep the Docker bind address on loopback if the proxy runs on the same host. Secure cookies require HTTPS when an HTTPS origin is configured. A workload behind a public proxy requires operator-managed access controls and rate limits appropriate for that exposure.

## Verify a backup file

After copying the backup out of the volume, check the copy from the source directory with Python 3.12 or newer.

```sh
python3 -B app/manage.py verify-backup ./fitness-snapshot.sqlite3
```

Use the standalone file created by `manage.py backup`. The command opens it read-only, runs SQLite’s `quick_check`, and checks the journal structure and, when present, the saved routine plan and legacy Health status. It prints a pass message or exits with an error without displaying private records. If SQLite left a WAL or rollback journal alongside a database, use `backup` to make a consistent standalone copy. [SQLite Online Backup API](https://sqlite.org/backup.html) · [SQLite integrity checks](https://www.sqlite.org/pragma.html#pragma_quick_check)

Run the independent recovery drill as well to confirm that you can sign in and find the records you expect.

At `14668d3`, the packaged ARM64 and AMD64 app images checked a legacy snapshot mounted read-only and rejected a malformed journal. Both input hashes were identical before and after the checks. The Compose smoke also verified a fresh exported backup before restoring it to a separate volume. [Release content audit](release-content-audit.md#recorded-checks)

## Verify recovery into an independent installation

Create a full SQLite snapshot from the running instance or use a known-good snapshot. Keep the snapshot and settings outside the release folder. Choose a new Compose project name, an unused loopback port, and a fresh owner password. Create a private `recovery.env` containing only `FITNESSLOG_TIMEZONE` and `FITNESSLOG_UNITS` for the recovered instance. Use the original reporting timezone to compare dates. An empty file uses the defaults.

For a prebuilt recovery, use a fresh extraction of the source archive and the app image and Compose override from the same sealed release. Keep the original `SHA256SUMS` unchanged. Compare its published digest if available, then verify the source archive, selected app image, and selected override against its entries before extracting or loading anything. Use `arm64` for ARM64 and `amd64` for Intel or AMD x86-64. [Release checksums](release-content-audit.md#prepare-a-fresh-public-repository) · [PowerShell package verification](windows-verification.md#check-the-release-package-from-powershell)

Run the recovery commands on the Docker host. If you connect over SSH, copy the verified package and private snapshot to that host first. Use a dedicated shell so the recovery settings stay separate from the running installation.

```sh
(
  set -e
  package=/path/to/sealed-release
  source=/path/to/fresh-extraction
  snapshot=/path/to/private/fitness-snapshot.sqlite3
  settings=/path/to/private/recovery.env
  architecture=arm64
  project=fitness-recovery
  export FITNESSLOG_PORT=8781 FITNESSLOG_BIND_ADDRESS=127.0.0.1
  export FITNESSLOG_ORIGIN= FITNESSLOG_HEALTH_TOKEN_FILE=

  recovery_compose() {
    docker compose --env-file "$settings" -p "$project" \
      -f "$source/compose.yaml" -f "$package/compose.$architecture.yaml" "$@"
  }

  python3 -B "$source/app/manage.py" verify-backup "$snapshot"
  containers=$(recovery_compose ps --all --quiet)
  volumes=$(docker volume ls --quiet)
  if [ -n "$containers" ] || printf '%s\n' "$volumes" | grep -Fxq -- "${project}_data"; then
    printf '%s\n' 'Choose a recovery project with no existing containers or volumes.' >&2
    exit 1
  fi
  docker image load --input "$package/fitness-log-image-$architecture.tar.gz"
  recovery_compose run --pull never --rm --no-deps app python manage.py set-password
  recovery_compose run --pull never --rm --no-deps -T app python manage.py restore < "$snapshot"
  recovery_compose up -d --wait --no-build --pull never
)
```

On Windows, use a dedicated PowerShell window and [check the Docker Desktop Linux engine](windows-verification.md#install-or-update-from-powershell) first. Use Python 3.12 or later on `PATH`. PowerShell sends the short script below to Python. Python opens the snapshot in binary mode and passes the file directly to Docker's standard input. [Python subprocess standard input](https://docs.python.org/3/library/subprocess.html#popen-constructor) · [Docker Compose run options](https://docs.docker.com/reference/cli/docker/compose/run/)

```powershell
$package = 'C:\Downloads\Fitness Log release'
$source = 'C:\Downloads\Fitness Log source'
$snapshot = 'C:\Private\Fitness Log\fitness-snapshot.sqlite3'
$settings = 'C:\Private\Fitness Log\recovery.env'
$architecture = 'amd64'
$project = 'fitness-recovery'
$env:FITNESSLOG_PORT = '8781'
$env:FITNESSLOG_BIND_ADDRESS = '127.0.0.1'
Remove-Item Env:FITNESSLOG_ORIGIN, Env:FITNESSLOG_HEALTH_TOKEN_FILE -ErrorAction SilentlyContinue

$composeArgs = @('--context', 'desktop-linux', 'compose', '--env-file', $settings,
    '-p', $project, '-f', (Join-Path $source 'compose.yaml'),
    '-f', (Join-Path $package "compose.$architecture.yaml"))

python -B (Join-Path $source 'app\manage.py') verify-backup $snapshot
if ($LASTEXITCODE -ne 0) { throw 'Snapshot verification failed.' }
$containers = docker @composeArgs ps --all --quiet
if ($LASTEXITCODE -ne 0) { throw 'Could not check the recovery project.' }
$volumes = docker --context desktop-linux volume ls --quiet
if ($LASTEXITCODE -ne 0 -or $containers -or $volumes -ccontains "${project}_data") {
    throw 'Choose a recovery project with no existing containers or volumes.'
}
docker --context desktop-linux image load --input (Join-Path $package "fitness-log-image-$architecture.tar.gz")
if ($LASTEXITCODE -ne 0) { throw 'The verified image could not be loaded.' }
docker @composeArgs run --pull never --rm --no-deps app python manage.py set-password
if ($LASTEXITCODE -ne 0) { throw 'Could not set the recovery owner password.' }

$restoreArgs = $composeArgs + @('run', '--pull', 'never', '--rm', '--no-deps', '-T',
    'app', 'python', 'manage.py', 'restore')
@'
from pathlib import Path
import subprocess
import sys

with Path(sys.argv[1]).open('rb') as snapshot:
    raise SystemExit(subprocess.run(sys.argv[2:], stdin=snapshot).returncode)
'@ | python -B - $snapshot docker @restoreArgs
if ($LASTEXITCODE -ne 0) { throw 'Snapshot restore failed.' }
docker @composeArgs up -d --wait --no-build --pull never
if ($LASTEXITCODE -ne 0) { throw 'The recovery app did not become healthy.' }
```

For a source-only recovery, use the same commands with just the extracted `compose.yaml`. Replace `docker image load` with `recovery_compose build app` on a POSIX shell or `docker @composeArgs build app` on PowerShell so the recovery project has its own local app image. A source build needs its pinned build inputs available.

Sign in at `http://127.0.0.1:8781` on the Docker host, then compare a known workout, your latest log, and the routines list. For a remote host, you can forward that loopback port through your existing SSH connection and open the same address on your computer. Update any reverse proxy after recovery succeeds.

To stop the recovery project, run `docker compose down` with the same project, settings, and Compose files, or `docker @composeArgs down` from the PowerShell window above. If a failed drill already created a volume, choose another fresh project for a retry so the earlier recovery volume stays available for inspection.

Each restored installation needs a fresh owner sign-in, newly issued agent credentials, and new Apple Health or Health Connect device pairings. Managed restore clears imported sessions and retires the imported keys because the snapshot can be older than a credential change. Historical measurements, device and agent records, and accepted receipts are retained. The restored installation uses the password file you set in its new volume. A normal upgrade that reuses the existing volume keeps its current session and credential state.

## Install from a prebuilt image

Use the release package that contains `fitness-log-source.tar.gz`, `SHA256SUMS`, and the image and Compose override for your architecture. Verify the checksums in the package folder, extract the source archive, and open the extracted source directory. Use `arm64` for Apple Silicon and other ARM64 hosts, or `amd64` for x86-64 hosts. Keep Docker in Linux-container mode. [Release package and checksums](release-content-audit.md#prepare-a-fresh-public-repository) · [Windows PowerShell instructions](windows-verification.md#install-or-update-from-powershell)

For example, with the package one directory above the extracted source, start a new project called `fitnesslog` on arm64:

```sh
docker image load --input ../fitness-log-image-arm64.tar.gz
docker compose -p fitnesslog -f compose.yaml -f ../compose.arm64.yaml run --pull never --rm --no-deps app python manage.py set-password
docker compose -p fitnesslog -f compose.yaml -f ../compose.arm64.yaml up -d --wait --no-build --pull never
```

Use the same project name and both Compose files for operations on this installation. The override uses a locally loaded image and removes the build step. The default loopback port, optional private HTTPS configuration and `data` volume work as in the source installation. During an upgrade, load the new image and run the `up` command with the new files and the existing project name and owner password. If the existing extraction uses a `.env`, pass its absolute path with `docker compose --env-file PATH` when switching to the new extraction. Keep private settings and backups outside the release package. If you already pass several `--env-file` options, reuse them in the same order with the same shell settings. [Docker load](https://docs.docker.com/reference/cli/docker/image/load/) · [Compose environment files](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/#substitute-with---env-file)

If your release includes matching MCP bridge assets, you can also turn on agent access using the imported bridge image. [Enable the prebuilt MCP bridge](../clients/mcp/README.md#enable-the-prebuilt-docker-bridge)

## Upgrade

Back up the active database and verify the copy you keep outside its volume. Check release notes for migration steps, then build and recreate using `docker compose up -d --build --wait`. Confirm that `docker compose ps` shows a healthy service and test an authenticated read before using it. To recover from a failed migration, use the previous code and the verified snapshot.

The Compose health check reads the journal and saved routine plan. If the service stays unhealthy after startup, check `docker compose logs app` and confirm that the expected data volume is mounted and the SQLite database is readable.

Use a release with set-note support when restoring a snapshot that contains these notes. An older browser connected to a newer server can still open the journal. If it tries to change an exercise with annotated sets, the server asks it to reload the app first. [Set notes](training-progress.md#set-notes)

An open Fitness Log page checks for updates when you return to it or reconnect, and periodically while it stays visible. When the deployed browser files change, choose **Reload app** in the update notice. Finish or save an in-progress workout, routine, checklist, or settings change first. The app checks again that the server is reachable before reloading and returns to the selected tab, workout date, and Progress week. A page opened before update checks were installed needs one ordinary refresh to start checking.

Chromium at 320 CSS px and WebKit at 390 CSS px rehearsed two releases based on `1854170`. Both protected workout and routine drafts, kept the page open during a server error, and returned to the selected past Progress week and future workout date after the explicit reload.

At `914bf5d`, authenticated phone-width Chromium and WebKit kept an unfinished workout and routine draft open when the server switched releases. Both verified that an unavailable server kept the page open, then reloaded the new browser files and kept the previously saved set. These checks used two local releases and disposable data.

### Move from the original SQLite app

The original SQLite app stored dated records and Health sync status in the same journal format. Move it into a separate private data directory first. Run the migration using Python with the original reporting timezone (Europe/Rome for the original app), and configure the new service with the same timezone. Keep the SQLite files and any routine-plan JSON outside the Git checkout.

```sh
python3 app/migrate_legacy.py /private/legacy.sqlite3 /private/new/fitness.sqlite3 --timezone Europe/Rome
python3 app/migrate_legacy.py /private/legacy.sqlite3 /private/new/fitness.sqlite3 --compare --timezone Europe/Rome
```

Create the destination directory privately before running the command. The first command publishes a new file only after SQLite validation and a check for changes the portable journal would make. The comparison checks the original journal revision, exact record bytes, and Health sync status. Pause writes to the original service before the final comparison and switch so that a late workout save or Health upload cannot fall between installations.

The original app kept its schedule in code. Add the routines to the new app after migration or pass `--routine-plan` with a private revision-zero routine-plan JSON file. To schedule one of those routines as a daily checklist, add `--supplemental-routine-id` with its ID. Browser preferences and sign-in setup use their usual configuration paths. A copy retains old Health history, while enabling future sync still needs the matching Health integration configuration. Keep the original data directory and server configuration available until the new instance has passed its checks.

A disposable native arm64 Docker Desktop run upgraded a populated volume from `e1f0a0f` to `8422d93`. The owner login, existing journal and routine plan, and a pre-upgrade agent credential and append receipt remained usable. After the upgrade, an agent corrected one set while retaining its private setup text, and the owner added muscle tags to an existing custom exercise without changing its routine links.

With Git, Python 3.12 or newer, and local Docker Compose, run the disposable upgrade rehearsal from the repository. Choose two trusted refs that have Quick Workout and owner preferences, with the older commit on the newer commit’s history.

```sh
python3 tests/compose_upgrade.py 58078ab e0dedf0 --expect-tracking-migration
```

For revisions that both support versioned health uploads, add `--with-health` and choose a newer revision with the Health devices screen. This also seeds an existing device and checks its recorded values and last upload after the upgrade and restore.

The runner builds each image from its own Git archive. The upgrade reuses a temporary volume and localhost origin, then tests a backup in a separately initialized installation. Docker Desktop passed the rehearsal on native arm64 and emulated amd64. Both runs preserved the original owner session, journal, Quick Workout labels, routine and preferences. They also checked sparse tracking writes, stale revisions and login after restoring to the second volume.

The `94782a6` to `3597f89` rehearsal passed with `--with-health` on both Docker Desktop architectures. The same stored device, measured steps, sleep, and weight, and the original upload receipt survived the container upgrade and restore into a separate volume.

The `3597f89` to `90bf01a` rehearsal passed with `--with-health` on native Linux arm64 containers under Docker Desktop on the Mac. It used the same baseline reference documented for the Windows verifier. The seeded journal, health data and device receipt survived the upgrade and independent restore. [Windows local-engine prerequisites](windows-verification.md#independent-installation-gate)

The `af7d4b2` to `75f4269` rehearsal passed with `--with-health` on native Linux arm64 containers. The same baseline upgraded to `fdaf4fb` on emulated Linux amd64 and preserved the health fixture through restore. The Compose smoke suite also checked the new workout operation receipts. Restart and independent restore kept an already-accepted receipt and the later corrected workout. The restored server rejected a different operation ID carrying the earlier write epoch.

A same-volume upgrade from `4198f06` to `bb7fa54` passed with `--with-health` on emulated Linux amd64 Docker Desktop. The existing journal, routine plan, health measurements and device receipt survived the upgrade and independent restore into a separately initialized volume.

## Tracking preferences

Use **Settings → Tracking sections** to choose which food habits, weight and waist, steps and sleep, and joint check-ins appear in Workouts and Progress. Turning off a section keeps its saved entries. Device sync, file imports, and detailed health readings are managed in Settings. Saved choices follow the owner across devices.

An open daily draft keeps any edited section visible until you save or discard the entry. **Reset to defaults** restores the tracking display defaults. The default for joint check-ins uses the browser’s previous preference and shows days that already have a saved check-in.

## Barbell plate calculator

Open **Plate calculator** below the weight for a barbell or EZ-bar set. The calculator starts with the set’s weight and unit. Confirm the actual weights of your bar and plates, and enter the combined collar weight if you count it. One available pair means one plate of that size for each side. The result lists what to load on each side and shows how far the heaviest reachable total is below the target when there is no exact match.

**Use in set** copies the calculated total into the workout draft. Save the workout as usual. The calculator also works in a prepared offline workout. Its plate inventory is editable each time you open it. [Hevy plate calculator reference](https://help.hevyapp.com/hc/en-us/articles/34518876511383-How-to-use-the-Plate-Calculator-Logging-and-Adding-Custom-Plates-and-Bars) · [Strong plate calculator reference](https://help.strongapp.io/article/169-plate-calculator)

At `be7ead3`, WebKit at 390 CSS px checked the calculator in a synthetic workout with barbell, EZ-bar, dumbbell, and bodyweight set choices. A configured inventory gave 120 lb for a target of 120.01 lb. The calculator blocked a target below the bar and collars and restored focus after applying a draft weight. With the browser network disabled, a fresh prepared offline page used the cached calculator to copy 62.5 kg into its draft. The fixture saved no workouts and queued no offline changes.

## Keep the workout screen awake

In **Settings → Preferences**, turn on **Keep screen awake**. Fitness Log asks the browser to keep the display on while today's workout is in view. In a prepared offline workout, unlock your copy and open **Workout display** for the same control. The choice is saved in that browser or installed web app, and starts off on each new device.

Switching away from today's workout or backgrounding the app ends the request. The device may also resume its usual screen sleep when power is low. Look for **Screen awake for this workout** to confirm the request was granted. The browser needs Screen Wake Lock support and a secure connection such as HTTPS. Safari added support for Home Screen web apps in iOS 18.4. [Screen Wake Lock specification](https://www.w3.org/TR/screen-wake-lock/) · [WebKit Home Screen support](https://webkit.org/blog/16574/webkit-features-in-safari-18-4/)

At `db9ac2d`, Chrome and WebKit at 390 CSS px each granted a native wake lock on today's workout over a localhost connection. With observable test locks, both browsers verified release on another date, in Library and when locking the offline copy. On reopening today's workout in the disconnected offline workspace, both used the preference saved in Settings. The fixture made zero journal or settings API writes.

## Offline workouts

An enrolled browser downloads the routine plan, searchable exercise catalog, and workout sets, Quick Workout details, and exercise replacements within the last 56 reporting days. A separate device passphrase protects that copy. The offline workout vault has an 8 MiB data limit. Setup labels and saved set notes travel with their sets. Daily notes, symptoms, measurements, health summaries and agent credentials stay outside the copy. Cache Storage holds the offline screen, scripts, styles, and demo posters, including the still images for catalog exercises with detailed 3D. The server fingerprints those files so browser updates use one consistent asset version.

While connected, unlock **Offline workouts** and open **3D demos on this device**. Choose all available demos, the demos in all saved routines, or one routine. The panel shows the estimated device storage before you save. Exercises that use the same model count as one file. If the decoded size exceeds 32 MiB for a selection, choose a smaller one. Once it finishes, open a downloaded demo from a saved workout or an offline Quick Workout. **Remove downloaded demos** frees the media storage and keeps your workouts, queue, and fallback posters. The browser may evict downloads under storage pressure. [Browser Cache Storage](https://developer.mozilla.org/en-US/docs/Web/API/CacheStorage)

A shell update with identical media keeps the existing download, including a full download made in an earlier release. Changing the selection previews the size. The current download stays ready while the app verifies the replacement. **Change offline download** replaces it after all selected files are verified. After media changes, **Update 3D demos** can reuse any earlier files that still match. The worker records the public filenames in the selection and checks downloaded bytes against the release. Routine names, workout dates, and sets stay in the encrypted vault.

Open an earlier copy to work with its existing saved plans and queue. **Refresh saved plan** while connected makes the full catalog, Quick Workout, and eligible exercise replacements available and carries over unsynced work. The current workspace writes format 5 and can open copies in formats 1 through 4. Sync device changes before reverting to an earlier release.

For a scheduled workout, select its **Routine** and choose **Add exercise to this workout**. Enter the sets you complete, then choose **Save on this device**. The saved sets reopen with that session and sync when you choose **Sync saved workouts**. A one-off exercise needs a recorded set to be saved. If the saved plan needs refreshing, reconnect and choose **Refresh saved plan** before adding exercises.

When **Draft saved on this device** appears, unfinished sets and set notes are encrypted behind the same offline passphrase. After reopening, unlock and choose **Resume draft** under **Unfinished workouts**. Changing dates after the draft is saved keeps it available there. **Save on this device** queues sets for later sync. **Discard draft** removes the unfinished edits. The browser keeps up to 12 drafts, with 4 MiB total draft space. Drafts tied to a restored workout or older plan remain available under **View draft details** for review.

When upgrading to the catalog that preserves logging fields for retired exercises, close all open Fitness Log tabs and Home Screen windows on that device. Reopen Fitness Log while connected, unlock **Offline workouts**, and choose **Refresh saved plan**. An older tab may show that the catalog could not be prepared while its update is waiting. The offline copy and queued sets are kept when that refresh is rejected. If Chrome still shows that message, quit and reopen the same browser profile while connected before refreshing again.

If the server asks you to reopen Fitness Log to handle side labels, close all Fitness Log tabs and reopen while connected. The server requires the updated offline app for snapshots with side labels and for changes to a date containing labelled sets. An earlier app can still sync dates that contain only unlabelled sets.

On iPhone, prepare the offline copy in Safari or the Home Screen web app you plan to use at the gym. Enroll and unlock in that same browser context. Verify the offline screen before leaving a connection. [WebKit Home Screen web apps](https://webkit.org/blog/17333/webkit-features-in-safari-26-0/#home-screen-web-apps)

On a prepared device, launching Fitness Log takes you to the offline workspace if the connection drops, the page gets no response headers for five seconds, or your HTTPS gateway returns HTTP 502, 504, or 503 without `Retry-After`. The offline page can take up to about ten seconds to appear if both the launch page and the redirected request stall. Unlock it with the device passphrase. Timely sign-in and maintenance responses with a retry time still come from the server. [HTTP status and retry semantics](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.6)

Locally saved edits queue by reporting date. Sync saves the operation ID and its payload in the device vault before sending. If the response is interrupted, **Sync saved workouts** retries that operation, including after closing and reopening the app. An acknowledged retry shows the server’s current workout, including any later corrections. The affected date stays locked for edits while its result is uncertain. Updates created by a previous version can still finish using that version’s sync protocol.

If the server rejects an upload because the phone’s clock is ahead, correct the clock and choose **Sync saved workouts** again. The queued sets stay in the vault, and Fitness Log creates a new request only for a save the server explicitly rejected.

If two unlocked tabs use the same offline copy, **Save on this device** can save compatible changes from both tabs. Overlapping set edits open a comparison. Choose which tab's changes to keep for the conflicting sets, or choose **Return to workout** to keep editing. If another tab is still waiting for that date's sync result, your draft stays open while that tab finishes the sync.

If two tabs resume one unfinished workout, a tab that finds the original draft changed or already saved keeps its edits as a separate encrypted draft. Saving still compares the sets with the current workout. If the device has reached its draft limit, keep the current tab open, free draft space in another tab, and try again.

With a connected workout, **Save day** can keep separate changes to different exercises or workout slots on the same date, including sets logged by an agent. If another client changed the same exercise, Fitness Log keeps the open draft for comparison.

If two devices independently append sets to the same exercise and leave the original rows intact, sync can keep both sets even when their values match. Server additions come first, up to eight total sets per exercise. Changes to original sets, ambiguous overlapping additions and incompatible Quick Workout details open conflict review. A queued workout can still open review after its date falls out of the 56-day saved plan. Fitness Log requests the current server workout for that date. After you resolve the conflict, you can sync the remaining queued workouts.

Exercise replacements and sets save together for one date. Edits to different replacement choices can merge when the combined workout remains valid. Competing choices show both exercises for review, and your recorded sets keep the IDs of the movements you performed. If the plan has changed and the replacement cannot be applied, **Discard replacement edits** lets you sync the saved sets. Refresh the plan before making another replacement.

The prepared client requests replacement capability using `X-Fitness-Log-Swap-Writes: 1` alongside the existing side-label header. A compatible response advertises `exerciseSwapWrites: 1` and the routine plan revision for that snapshot. A keyed update sends `exerciseSwapsBaseline`, `exerciseSwaps`, and `planRevision` together only when the replacement choices changed. An empty target clears the saved choices for that date. Earlier requests without these fields still leave replacements untouched. A rejected operation keeps its receipt outcome when retried with the same ID and body.

Restoring a server backup invalidates unconfirmed uploads that the backup does not recognize. Review the current server workout and the saved device workout for that date. **Keep server workout** clears the pending device edit. **Keep device workout** prepares the selected workout to replace the current one on the next sync. The server keeps operation receipts for up to 90 days. Workout and health history have their own storage and are unaffected by receipt expiration.

Lock the offline workspace when leaving the device. Standard server sign-out ends the web session. **Remove offline copy** deletes the browser workout vault and also asks the browser to clear downloaded demos. Other unlocked tabs detect the removal and close access to that copy. Sync any pending edits you want to keep before removing the copy. Browser storage eviction or removal of site data can also delete local copies and pending edits. Prepare the device again when moving to a different server origin. A changed reporting timezone or installation prevents replay against the previous baseline.

### Browser verification

At `f8a7a58`, the stock Android 16 Browser2 WebView opened a disposable HTTPS installation with an empty journal. The first-run action opened the builder, where the owner created and scheduled a custom routine. With the fixture route stopped, the encrypted workspace saved eight reps and a two-line set note. A cold browser-process restart recovered the locked workspace and its pending note. Reconnecting applied one receipt, cleared the queue, and kept the routine. The Browser2 menu exposed no Home Screen install action. Chrome and Firefox launcher installation still need an Android check. [AOSP Browser2 menu](https://android.googlesource.com/platform/packages/apps/Browser2/+/refs/tags/android-16.0.0_r4/res/menu/main_menu.xml)

- At `c26a426`, Chrome and WebKit at 390 CSS px restarted a prepared browser against a listening server that withheld page headers for 25 seconds. Each reached the protected offline workspace after about ten seconds, saved a set locally, and transferred it exactly once after the server recovered. A prompt `503` with `Retry-After` kept its original status and message. The prior release was still waiting for the launch page after twelve seconds in the same fixture.

- At `a577259`, authenticated Chromium at 320 CSS px and WebKit at 390 CSS px chose a replacement while the origin was stopped, saved its set in the encrypted vault, and recovered it after restarting the browser. After reconnect, each retried the same request following an intentionally lost success response. The journal kept one accepted receipt for the save. Offline undo preserved the original and replacement sets. Separate runs verified both review choices for a competing connected replacement. The obsolete-plan case kept the performed set after discarding its replacement edit. Both browsers synced queued sets from earlier vaults before refreshing to the new shell and editing offline. The exact `a16224d` archive also passed the full cold restart, retry and undo sequence in WebKit.

- At `5471607`, Chrome at 320 CSS px and WebKit at 390 CSS px reopened after a full browser restart while a disposable HTTPS proxy returned 502 for the start page, 503 for `index.html`, and 504 for `offline.html`. Both opened the locked offline workspace and rejected a wrong passphrase. The locally saved set synced once after recovery and preserved the existing journal note, steps and routine. Sign-in redirects, 401 and 403 responses, 503 with `Retry-After`, and API failures stayed visible. Removing the offline copy removed access to the saved workouts.
- At `e6ca16c`, Chrome at 320 CSS px and WebKit at 390 CSS px repeated a chosen historical session with the test server stopped. Both saved just the new sets, closed the browser process, and rejected a wrong passphrase after reopening while disconnected. The same encrypted vault held the saved queue and historical source. After reconnect, one accepted offline upload saved the new sets and left the source, routine and today's check-in intact. [Repeat a saved workout](training-programs.md#repeat-a-saved-workout-today)
- Chrome 158.0.8127.89 on macOS 27.2.1 arm64 used a 412 × 915 mobile viewport and a disposable owner installation. With the loopback relay stopped, the Service Worker opened the offline shell. Two saved workouts could be unlocked and read after a browser restart while the relay remained down. A proxy truncated one successful response after the server committed it. The retry carried the same decoded payload, and the log retained its revision.
- In a separate same-session conflict, the browser showed the two different values for one exercise. Keeping the server’s set let the disjoint offline exercise sync while preserving both the journal note and steps.
- At `7afedf6`, two independent phone-width Chrome sessions used one disposable server and appended different rows to the same exercise. Sync kept the original and both additions in order. A truncated success receipt retried the same payload without adding a revision. After another lost response and a subsequent correction on the server, sync opened review and keeping the server preserved the corrected set, note, and steps.
- At `75f4269`, Chromium at 320 CSS px and WebKit at 390 CSS px independently kept two identical sets submitted by different devices. After an interrupted success response, reopening the offline workspace retried the exact request and displayed a later server correction without another journal write. A managed restore required dated review of an unconfirmed save. Choosing the device workout and syncing saved it once. The next edit on the same date synced without a second review. Both browsers kept the existing journal note and steps and ended with empty queues.
- Chrome 158 and Playwright WebKit also upgraded an existing encrypted copy from `af7d4b2` to `75f4269` after the older server applied a save whose response was interrupted. After the new shell activated, both browsers retried the exact version 3 payload, cleared the queue and kept the journal revision. **Refresh saved plan** then prepared a format 4 copy. The next edit used a new operation ID and added one revision.
- At 360 CSS px, Chrome searched the offline catalog by alias and saved rep-based, weighted, and timed sets in a Quick Workout with the origin stopped. A new Chrome process restored the exercise order and values. After reconnecting, sync merged another logged slot and preserved notes, steps, and the rotation. The replay matched the body of an intentionally interrupted committed request and added no extra journal revision.
- The same browser profile and synthetic SQLite database upgraded from `58078ab`. The app unlocked the old copy, refreshed to all 2,041 exercises, and synced a pre-upgrade set using one compatible request. The catalog was present inside the encrypted vault and Cache Storage held only the allowlisted static shell. Offline search worked after a cold navigation.
- Chrome at phone width refreshed a dated replacement, then restarted with the test server still stopped. A set entered on the replacement card survived unlocking the device copy again. The server stored it under the replacement ID after reconnecting.
- Chrome 158 at 390 CSS px upgraded the offline workspace from `6662dcb`. The updated shell recovered the same queued set and synced it once. Opening the new 3D download panel requested zero models until explicitly choosing **Save 3D demos**.
- In the optional media test, Chrome restarted with the origin stopped and played both a gym model and a bodyweight model from a saved plan. It saved a separate weighted set, removed the media offline, and retained the queued set and exercise poster. WebKit 27.2 at an iPhone 12 viewport retained the media across a shell-only update, restarted with the origin stopped, and verified seeking, camera changes, and removal from the offline workspace.
- At `3c3dafa`, authenticated Chrome 158 and Playwright WebKit 27.2 at 320 and 360 CSS px verified saved work and rest timing, foreground Web Audio cues, reload and second-tab recovery, separation of two routines with the same exercises, and cold offline unlock. A separate Chrome run quit the full browser process, reopened the same profile with networking disabled, and restored a paused timer after unlocking. No sets or sync operations were created. Signing out or deleting the offline copy removed the browser checkpoint. [Interval instructions](training-programs.md#run-timed-intervals)
- At `21fc78f`, Chromium 161 on a disposable Android 16 arm64 emulator enrolled and saved two sets with the ADB route removed. A new Chromium process opened the locked service worker shell and recovered both rows and the same pending day. After restoring the route and signing in again, one sync request created the two server rows and cleared the queue. Both rows remained after another navigation without an extra write. End-to-end restart and sync on physical phones remain release checks.
- Chrome 158 at 390 CSS px upgraded a prepared device from `135eb6e` to `2aace20`. The browser discarded the previous viewer pack, opened the same workout vault, and synced a set that had been queued offline in one request. The replacement pack verified all 29 viewer assets after an explicit download.
- Chrome at 320 CSS px upgraded a prepared profile from `9be138b` to `1a6f377`. The new worker retired the old cache, and the new offline files matched the release archive byte for byte. Across two cold restarts with the server stopped, the encrypted vault retained the previously saved set, one queued workout, and a new unfinished set with its band, setup, and multiline note. **Resume draft** restored the unfinished set. The test recorded zero new journal writes.
