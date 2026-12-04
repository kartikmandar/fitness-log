# Fitness Log

Fitness Log is a self-hosted workout, activity and habits tracker. Run it on a computer you control, then open it in a browser on your phone. Start with an empty log, build reusable routines, and assign them to your week. The library has more than 2,000 exercises across bodyweight, minimal equipment, and full gym. Selected exercises have interactive 3D demonstrations. [Catalog coverage and sources](docs/catalog/README.md) · [Privacy and data handling](docs/privacy.md)

## Start with Docker Compose

Install Docker Engine with the Compose plugin on Linux, or use a supported Docker Desktop release in Linux-container mode on macOS or Windows. Fitness Log targets amd64 and arm64.

On Linux, use Docker Engine 28.0.0 or later when you rely on the default loopback binding to keep the service private. Older engines can expose ports published to loopback to other hosts on the same local network. Check the selected engine with `docker version --format '{{.Server.Version}}'`. [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/)

From the repository folder or an extracted source archive, build the image, set the owner password interactively, and start the server. A fresh source build fetches the pinned Python base image and hash-locked Python wheels. The exercise catalog and demonstrations are included in the source archive. [Install from verified local images](docs/operations.md#install-from-a-prebuilt-image)

```sh
docker compose build
docker compose run --rm --no-deps app python manage.py set-password
docker compose up -d --wait
```

Open [Fitness Log](http://127.0.0.1:8780) on the host computer. Use the same address consistently for local access. Docker keeps the owner password and SQLite database in the `data` volume. The host port is bound to loopback by default.

After signing in to an empty installation, **Get started** in Workouts links to starter plans, the routine builder, workout import, and equipment setup. It hides after you save a daily entry or routine. You can dismiss it across devices at any time. Choose how weight and waist measurements are displayed under **Settings → Preferences**. The installation’s reporting timezone still comes from `FITNESSLOG_TIMEZONE`.

Use **Settings → Tracking sections** to show the food habits, weight and waist, health activity, and joint check-ins you use. This controls Workouts and Progress across signed-in devices. [Tracking preferences](docs/operations.md#tracking-preferences)

An audited package can also include a prebuilt Docker image for each architecture. Load the matching image and use its Compose override to install from local files. [Install from a prebuilt image](docs/operations.md#install-from-a-prebuilt-image)

### Access from your phone

Use a private HTTPS reverse proxy on the host. To use Tailscale, connect the host and phone to the same tailnet and check the host's current routes with `tailscale serve status`. On a host with port 443 available for Serve, run the following command. If that port already serves another app, add `--https=8443` or choose another unused HTTPS port. [Tailscale Serve commands](https://tailscale.com/docs/reference/tailscale-cli/serve)

```sh
tailscale serve --bg http://127.0.0.1:8780
```

In the repository's local `.env`, set `FITNESSLOG_ORIGIN` to the exact HTTPS address that Serve printed, including the port if it is shown. Then run `docker compose up -d --wait` and open that HTTPS address on your phone. Use the same address for the browser and the optional native health companion. For another reverse proxy, forward the original Host header.

To launch Fitness Log from your Home Screen, open that HTTPS address in your phone’s browser and sign in. **Settings → Install Fitness Log** opens the browser’s install prompt when available or shows the steps for your device. [Chromium install requirements](https://web.dev/articles/install-criteria)

- **iPhone.** In Safari, use **Share → Add to Home Screen**. Leave **Open as Web App** enabled when shown, then tap **Add**. [WebKit Home Screen web apps](https://webkit.org/blog/17333/webkit-features-in-safari-26-0/#every-site-can-be-a-web-app-on-ios-and-ipados)
- **Android.** In Chrome, use **More → Install and create shortcut → Install** and confirm. [Chrome web apps on Android](https://support.google.com/chrome/answer/9658361?co=GENIE.Platform%3DAndroid&hl=en)

Open the **Fitness Log** icon and sign in with the owner password if prompted. For workouts without a connection, open **Offline workouts** in the Home Screen app while connected and prepare the device there. [Offline workouts](docs/operations.md#offline-workouts)

| Configuration | Default | Purpose |
| --- | --- | --- |
| `FITNESSLOG_PORT` | `8780` | Host port |
| `FITNESSLOG_BIND_ADDRESS` | `127.0.0.1` | Address on which Docker publishes the host port |
| `FITNESSLOG_ORIGIN` | Automatic loopback | Exact externally visible HTTPS origin when using a proxy |
| `FITNESSLOG_TIMEZONE` | `UTC` | IANA reporting timezone, such as `America/Toronto` |
| `FITNESSLOG_UNITS` | `metric` | Default display units, `metric` or `imperial` |

If you need to change the password, repeat the interactive command and run `docker compose restart app`.

### Log a one-off workout

In **Workouts**, choose **Start quick workout** on a date with no saved workout. Pick exercises from the catalog, enter sets, and choose **Save day**. You can reopen an unfinished workout draft in the same browser tab. To reuse a saved session, choose **Use workout as routine** and review the draft in Library. [Quick Workout and history](docs/training-programs.md#log-a-one-off-workout) · [Reuse a saved workout](docs/training-programs.md#use-a-saved-workout-as-a-routine)

Open a saved past session and choose **Repeat today** to load its exercises in order. Today's set fields start blank, with earlier values shown for reference. [Repeat a saved workout](docs/training-programs.md#repeat-a-saved-workout-today)

Use **Copy previous sets** beside an exercise's history to fill matching blank sets in your draft. Adjust the reps, time, distance or resistance before choosing **Save day**.

### Adjust one workout date

Select a date in **Workouts** and choose **Adjust schedule**. Assign a saved routine, skip the workout, move it to another date, or return that date to the weekly plan. Moving to a date with its own workout requires confirmation. Existing sets stay on the dates when you logged them. Routine plan exports include these date changes.

For recurring work alongside your primary workout, choose a saved routine in **Settings → Supplemental routine**. On the weekdays you select, the checklist appears above the main workout and saves separately. [Supplemental routine setup and recovery](docs/training-programs.md#schedule-a-supplemental-routine)

### Plan several weeks and group exercises

Choose **Workouts → New routine** to name a routine, add exercises and targets, and assign weekdays. Save the routine plan to use it on your other signed-in devices. [Build a routine](docs/training-programs.md#build-a-routine)

In **Library**, build a **Training program** using saved routines, choose a starting Monday, and save the plan. To create a superset in the routine builder, choose **Pair with next exercise**. **Workouts** shows the program week and guides you between exercises in a round. [Training programs and supersets](docs/training-programs.md)

Use **Replace exercise** in a planned workout to choose an alternate for that date. The new movement takes the same place in the workout, and saved sets stay with the movement you performed. [Exercise replacements](docs/training-programs.md#replace-an-exercise-for-one-workout)

Use **Training rotation** to repeat routines in order without assigning them to weekdays. The current routine stays next until you mark it complete in **Workouts** and save. [Training rotations](docs/training-programs.md#repeat-routines-in-order)

New installations can use **Start from a template** in Library to add editable bodyweight, dumbbell, or full-gym routines, or choose a three-day **Push / Pull / Legs** plan using bodyweight and bands. Weekly assignments are optional. Enable **Progression** for an individual exercise to suggest the next rep target or a load you configure from your previous sets. [Starter templates](docs/training-programs.md#start-from-a-template) · [Progression](docs/training-progress.md)

Save your gear for home, travel, or the gym under **Settings → Equipment profiles**. In Library, narrow the list by the active profile, movement, primary muscle, difficulty, and equipment group. [Equipment and Library filters](docs/equipment-profiles.md)

Mark a movement as a **Favorite** in its Library **Details**, then use **Favorites only** when browsing or adding an exercise to a workout. [Exercise favorites](docs/training-programs.md#favorite-exercises)

Open an exercise’s **Details** to browse curated easier and harder versions or alternatives. [Exercise variations](docs/training-programs.md#explore-exercise-variations)

In **Library → Exercises**, select **Detailed 3D only** to find movements with an authored model. In **Workouts**, tap **Play 3D** where it appears on the exercise card or enlarge a demo for camera and playback controls. [Exercise demonstrations](docs/motion-and-media.md)

In **Progress**, compare weekly work sets by primary muscle and tap a group to see its contributing exercises. Add primary muscles to your own movements in **Library**. [How Progress counts sets](docs/training-progress.md)

For rep-based sets, open **Setup** to record estimated reps in reserve. **Exercise progress** can chart its weekly average for the selected setup. [Reps in reserve](docs/training-progress.md#reps-in-reserve)

### Train away from the server

Open **Offline workouts** while signed in over HTTPS (or localhost during development). Set a separate passphrase to prepare this device. The device keeps your routines, exercise catalog, and recent sets in encrypted browser storage. During a connection failure, use the same browser profile to unlock, start a quick workout, repeat a saved session, or open a planned session. Choose **Save on this device** to keep your sets for the next sync.

While connected, open **3D demos on this device** in the unlocked offline workspace and select **Save 3D demos**. You can play the downloaded models during an offline workout. [Offline demos](docs/operations.md#offline-workouts)

After reconnecting, sign in if prompted and choose **Sync saved workouts**. Changes to different exercises can merge. Changes to the same exercise require a side-by-side review. Use **Refresh saved plan** after editing routines online. Health readings, journal notes, and agent credentials stay outside the offline copy. [Offline behavior and recovery](docs/operations.md#offline-workouts)

### Mobile health companions

With a trusted HTTPS origin configured, use **Settings → Health devices** to generate a one-time pairing code for the iPhone or Android companion. Choose health permissions on the phone. The web app also accepts Apple Health exports through Settings. [iPhone companion](clients/ios/README.md) · [Android companion](clients/android/README.md) · [Pairing guide](docs/mobile-health.md#pair-from-settings)

### Agent access

Connect Codex, Claude Code, or another compatible MCP client. For a Docker installation, add `compose.mcp.yaml` to run a private HTTP bridge without installing Python or uv on the host. A client on another device can connect through your private HTTPS proxy. You can also run the adapter locally over stdio. Issue one scoped credential per client under **Settings → Agent access**. Sets and check-ins logged through the adapter appear in the same journal as manual entries. Review proposed routine changes in Library before applying them. [Docker and private HTTPS setup](clients/mcp/README.md#enable-the-docker-bridge) · [Prebuilt bridge installation](clients/mcp/README.md#enable-the-prebuilt-docker-bridge) · [Local adapter setup](clients/mcp/README.md#install-from-a-local-checkout) · [Agent scopes and tools](docs/agent-interface.md)

## Backups

In **Settings → Back up your log → Import or export workout CSV**, review and import sets from Hevy, Strong, FitNotes Android, FitNotes iOS, or another Fitness Log installation. The same section exports your workout history as CSV. [Supported fields and import behavior](docs/workout-csv.md)

Export individual log records from Settings for portability between Fitness Log installations. For a full-instance snapshot, including saved routines, back up SQLite to a new file inside the volume and copy it out to a private location.

```sh
docker compose exec app python manage.py backup /data/fitness-snapshot.sqlite3
docker compose cp app:/data/fitness-snapshot.sqlite3 ./fitness-snapshot.sqlite3
```

Restore a snapshot only into a stopped installation. See [operations](docs/operations.md) for a recovery drill, including a separate Compose project. Keep the existing volume until you can sign in to the restored instance and confirm that the records and routines you expect are present.

## Development

Use a separate Compose project and port for your development database.

```sh
docker compose -p fitness-dev -f compose.yaml -f compose.dev.yaml build
docker compose -p fitness-dev -f compose.yaml -f compose.dev.yaml run --rm --no-deps app python manage.py set-password
FITNESSLOG_PORT=8781 docker compose -p fitness-dev -f compose.yaml -f compose.dev.yaml up
```

Open [the development server](http://127.0.0.1:8781). Gunicorn reloads Python changes, and a browser refresh picks up edits to the web files. PowerShell users can set the port with `$env:FITNESSLOG_PORT = "8781"` before the final command.

Sign-ins stay separate when you run Fitness Log on more than one port on the same host. An existing sign-in moves to its port when you reopen the app and keeps its original expiry.

Run checks from the repository folder.

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
node --test
python3 tests/compose_smoke.py
```

The Compose smoke test uses synthetic records and manages its own separate containers and volumes. The server runs Gunicorn as an unprivileged user. The base image is pinned by its multi-platform manifest digest. Python dependencies have locked wheel hashes. The web application is plain JavaScript with no external runtime CDN.

## Product scope and research

- [Production roadmap](docs/roadmap.md)
- [Competitive research](docs/competitive-research.md)
- [What the Progress charts count](docs/training-progress.md)
- [Mobile health roadmap](docs/mobile-health.md)
- [Native companion release checks](docs/mobile-release-verification.md)
- [Agent API and MCP contract](docs/agent-interface.md)
- [Exercise motion and audio](docs/motion-and-media.md)
- [Release content and attribution audit](docs/release-content-audit.md)
- [Prepare a checked source archive and clean Git bundle](docs/release-content-audit.md#prepare-a-fresh-public-repository)

Source code uses the [MIT License](LICENSE). Exercise metadata derived from third parties carries its own attribution and license. See [content](docs/content.md). The personal workout plan, health data, credentials and licensed system-voice recordings are kept outside this repository.
