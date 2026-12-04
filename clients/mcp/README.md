# Fitness Log MCP adapter

The default stdio setup runs the adapter on the same machine as Codex, Claude Code, or another MCP client, with no inbound port of its own. The optional private HTTP bridge can run in Docker or on the Fitness Log host. Both connect to your Fitness Log instance over HTTPS or loopback HTTP. [Enable the Docker bridge](#enable-the-docker-bridge)

| Tool | Credential scope |
| --- | --- |
| `search_exercises` | `catalog:read` |
| `get_exercise_details` | `catalog:read` |
| `get_exercise_variations` | `catalog:read` |
| `get_active_equipment` | `equipment:read` |
| `list_routines` | `routines:read` |
| `get_planned_workout` | `routines:read` and `workouts:read` |
| `draft_routine` | `routines:draft` and `routines:read`, plus `workouts:read` for a calendar proposal |
| `propose_workout_swap` | `routines:draft`, `routines:read`, and `workouts:read` |
| `get_weekly_progress` | `workouts:read` |
| `get_workout_duration` | `workouts:read` |
| `get_muscle_progress` | `workouts:read`, with optional `targets:read` and `routines:read` |
| `get_workout_adjustments` | `workouts:read` |
| `get_workout_sets` | `workouts:read` |
| `get_workout_day` | `workouts:read` |
| `list_workout_sessions` | `workouts:read` |
| `get_exercise_history` | `workouts:read` |
| `get_exercise_progress` | `workouts:read` |
| `log_workout_set` | `workouts:write` |
| `log_workout_sets` | `workouts:read` and `workouts:write` |
| `replace_workout_set` | `workouts:write` |
| `remove_workout_set` | `workouts:read` and `workouts:delete` |
| `get_food_habits` | `food:read` |
| `log_food_habits` | `food:write`, plus `food:read` to replace recorded counts |
| `get_body_measurements` | `measurements:read` |
| `log_body_measurements` | `measurements:write`, plus `measurements:read` to replace recorded values |
| `get_supplemental_workout` | `supplemental:read` |
| `log_supplemental_completion` | `supplemental:read` and `supplemental:write` |

The tools cover catalog lookup, active equipment, routine readback and proposals, workout totals, dated exercise replacements, exercise history and weekly progress, individual set logging and correction, daily meal counts, and manual weight and waist measurements. Set corrections use the snapshot from a scoped set lookup. Review and apply routine proposals in Fitness Log. Imported health data, symptoms, and private notes stay out of tool results. The assistant’s provider may process the training data, equipment tags, meal counts, and measurements returned by tools even when the adapter runs locally.

After `search_exercises`, pass an exact public `exercise_id` to `get_exercise_details` to read the original written form cues and their teaching reference when available, and check whether the installed server offers Detailed 3D. Use `get_exercise_variations` to browse the Library’s easier, harder, and alternative movements. [Agent response and scopes](../../docs/agent-interface.md#available-tools)

## Install from a local checkout

Run these commands from the Fitness Log repository root with [uv](https://docs.astral.sh/uv/getting-started/installation/) installed.

```sh
uv --directory clients/mcp sync --locked
uv --directory clients/mcp run --locked python -m unittest discover -s ../../tests/agent
```

Run `bash tests/agent/check-release-wheel.sh 3.13` to build the source archive and wheel, check their license files, and test both installed MCP commands in a disposable environment. CI repeats this with Python 3.11.

Set `FITNESSLOG_BASE_URL` to your server origin, for example `http://127.0.0.1:8780` on the computer running Docker or the instance's actual HTTPS origin. Set `FITNESSLOG_TOKEN_FILE` to an absolute path on the agent’s computer. Use a scoped Fitness Log agent token as the file's only line and keep the file outside the repository. On Unix, own the file and set mode `600`.

On Windows, use a local NTFS file under `%LOCALAPPDATA%` created by the same account that runs the adapter. In the file’s **Properties → Security → Advanced**, verify that account is the owner and that only it, `SYSTEM`, and the built-in `Administrators` group have allow entries. Inherited allow entries count too. The adapter checks the owner and permissions on the opened file and refuses links and other final reparse points. [Windows file permissions](https://learn.microsoft.com/en-us/windows/win32/secauthz/access-control-overview) · [Windows OpenSSH file protection](https://github.com/PowerShell/Win32-OpenSSH/wiki/Security-protection-of-various-files-in-Win32-OpenSSH)

## Issue a credential

If **Settings → Agent access** offers **Create a credential**, select the permissions you want this assistant to have and re-enter your owner password. Copy the token when it is displayed. For stdio, save it as the only line of an owner-only file outside the repository on the agent’s computer. For private HTTP, provide it through the client’s process environment. Settings lists issued credentials and lets you revoke them by label and ID. [Credential permissions](../../docs/agent-interface.md#credentials-and-local-setup)

If Settings directs you to the server console, use the commands for your [Compose](#issue-with-docker-compose) or [native](#issue-on-a-native-host) installation. The Compose example permits catalog, routine, saved set, and progress reads. Add `--scope equipment:read` to share active equipment tags, `--scope workouts:write` to log and correct sets, or `--scope routines:draft` to submit routines for review. Copy the file to a private path on the agent's computer using your usual secure transfer if the two machines differ.

To allow removal of individual workout sets, add `--scope workouts:delete` alongside `--scope workouts:read`.

For meal habits, grant `--scope food:read` to read recorded counts and `--scope food:write` to record counts. A write-only token can fill unrecorded counts. Grant both scopes to correct recorded counts.

For manual weight and waist entries, grant `--scope measurements:read` to read saved values and `--scope measurements:write` to log measurements. A write-only token can fill unrecorded measurements. Grant both scopes for corrections.

For supplemental workouts, add `--scope supplemental:read` to share the assigned or saved routine, its exercise names and IDs, and completion checks for a date. Add `--scope supplemental:write` alongside it to save checks. This grants access to custom names and IDs on the checklist.

### Issue with Docker Compose

```sh
docker compose exec app python agent_tokens.py create --label 'My local assistant' \
  --scope catalog:read --scope routines:read --scope workouts:read \
  --out-file /data/fitnesslog-agent.token
docker compose cp app:/data/fitnesslog-agent.token /private/path/fitnesslog-agent.token
docker compose exec app unlink /data/fitnesslog-agent.token
```

Choose a new private destination for each token, and run the last command after the copy succeeds. `/data` has owner-only access inside the container and supports copying with Compose. [Docker copy behavior and mount limitations](https://docs.docker.com/reference/cli/docker/container/cp/)

`docker compose exec app python agent_tokens.py list` shows credential IDs, scopes, and expiration dates. Revoke a credential by ID with `docker compose exec app python agent_tokens.py revoke ID`.

### Issue on a native host

On the computer running Fitness Log, open the source release you installed and use that installation’s Python. In this example, replace the database path with the exact existing SQLite database used by the running service. Choose a new token file in an owner-only directory outside the repository.

```sh
fitnesslog_db=/absolute/path/to/installed/fitness.sqlite3
test -f "$fitnesslog_db" && FITNESSLOG_DB="$fitnesslog_db" \
  python3 app/agent_tokens.py create --label 'My local assistant' \
  --scope catalog:read --expires-days 30 \
  --out-file /absolute/path/to/private-credentials/fitness-log-agent.token
```

The example grants catalog search. Add only the scopes the assistant needs. The command creates a token file with mode `0600` and prints only credential metadata. Review or revoke it in **Settings → Agent access**, or use `list` or `revoke ID` with the same `FITNESSLOG_DB` value on the host.

On the assistant’s computer, set `FITNESSLOG_BASE_URL` to the same Fitness Log origin you open in the browser, then set `FITNESSLOG_TOKEN_FILE` to the token file’s absolute path. Use the local stdio registration below. Apple Health and Health Connect use their own pairing credentials.

## Register with a local client

Use the absolute repository path in the launcher configuration below. Forward the two variables from the shell that launches Codex.

```toml
[mcp_servers.fitness_log]
command = "uv"
args = ["--directory", "/absolute/checkout/clients/mcp", "run", "--locked", "fitness-log-mcp"]
env_vars = ["FITNESSLOG_BASE_URL", "FITNESSLOG_TOKEN_FILE"]
```

For Claude Code, this command saves the URL and credential file path into your user-level client configuration. [Claude Code MCP setup](https://code.claude.com/docs/en/mcp#option-3-add-a-local-stdio-server)

```sh
claude mcp add --scope user \
  --env "FITNESSLOG_BASE_URL=$FITNESSLOG_BASE_URL" \
  --env "FITNESSLOG_TOKEN_FILE=$FITNESSLOG_TOKEN_FILE" \
  --transport stdio fitness-log -- \
  uv --directory /absolute/checkout/clients/mcp run --locked fitness-log-mcp
```

Give each completed set its own UUID. If the result is uncertain, repeat the same call with the original UUID and inputs so the server can return the original result. An assistant can search for the exercise ID, then record four reps with a band, a 30-second hold, or a timed 500-meter interval. These appear alongside any sets entered in the app.

Use `get_planned_workout` to find the stored base prescription for today or another reporting date. It follows one-off date changes, active program assignments, rotation and the weekly schedule. The response includes both plan and journal revisions and uses `routine: null` when the date is skipped or has no assignment. Check `get_workout_adjustments` for saved substitutions and `get_workout_day` for recorded activity.

Give `draft_routine` an optional `schedule_date` to propose a one-off calendar assignment for that routine. Use the same reporting date and plan revision you checked with `get_planned_workout`. The owner reviews the previous assignment and can apply the routine and date together. [Calendar proposal workflow](../../docs/agent-interface.md#propose-a-workout-for-a-date)

Use `propose_workout_swap` to propose replacing one planned exercise on one reporting date. Pass `date`, the original `source_exercise_id` from `get_planned_workout`, a `replacement_exercise_id`, the `base_plan_revision` from the same lookup, and a fresh UUID as `idempotency_key`. Check `get_workout_adjustments` for an existing replacement and reuse the same UUID and inputs on an uncertain retry. Open the receipt’s `reviewPath` on your Fitness Log instance to apply or dismiss the proposal as the signed-in owner.

Use `list_workout_sessions` to find recent sessions. The default window is 14 reporting days through today. Use inclusive `from_date` and `through` for up to 56 days. The result counts visible exercises and sets per saved slot, with Quick Workouts marked `quick`. A saved weekday slot can differ from the calendar weekday. Use `include_custom=true` with `routines:read` to include current custom exercises in the counts.

For a saved date, `get_workout_day` lists visible weekday slots, stored exercise IDs, and set counts. Use those coordinates with `get_workout_sets` for the recorded values and current correction snapshot. Pass `include_custom=true` with a credential that also has `routines:read` to include registered custom exercise IDs.

Use the same custom opt-in for `get_workout_adjustments` and exact `get_workout_sets` calls. Exact lookup can also use an archived ID you already know. To correct a currently registered custom exercise, pass `include_custom=true` to `replace_workout_set` with `routines:read` as well as `workouts:write`.

Use `log_workout_sets` to append one to eight completed sets for a single exercise in one write. Pass an exact date, weekday slot, and exercise ID, the snapshot from `get_workout_sets`, and a fresh UUID. For an empty workout choose the calendar weekday. An alternate slot needs saved sets. Use `durationSeconds`, `distanceMeters`, and `setType` inside each set. To retry an uncertain operation, keep the same credential, snapshot, UUID, and values. After a conflict, refresh the set list before submitting a different operation. [Batch access and behavior](../../docs/agent-interface.md#log-sets-together)

Use `get_exercise_history` to compare recent sessions for one exact `exercise_id`. It defaults to eight sessions through today in the server’s timezone. You can set an inclusive `through` date, choose a `limit` from 1 to 12, or filter by `left`, `right`, or `unlabelled`. Set numbers keep their recorded order after filtering. Use `get_workout_sets` to obtain a current snapshot before correcting a set. Pass `include_custom=true` with `routines:read` for registered custom exercise history.

Use `get_exercise_progress` for weekly working-set totals for one exact `exercise_id`. It defaults to eight weeks through today in the server’s timezone. Set `weeks` from 1 to 16, an inclusive `through` date, or a `side` of `left`, `right`, or `unlabelled`. Omit `side` to see separate groups for all sides. Each recorded measurement includes its total and the number of sets with that measurement. Missing measurements are omitted, and warm-ups are excluded. Pass `include_custom=true` with `routines:read` to include registered custom exercises.

Use `get_workout_duration` with `workouts:read` to read elapsed seconds from completed stopwatches and durations entered manually by the owner. The totals apply owner corrections and exclusions. Pass a Monday on or after `1900-12-31` in `week` and choose 4, 8, 12, or 26 `weeks`. The defaults are the current reporting week and four weeks. The tool returns weekly totals, a previous-week comparison, and daily totals for the selected week. A `null` total means the period has no included entries. A recorded zero-second entry counts. Only the owner can add, correct, or exclude individual duration entries in the Fitness Log app. [Workout duration contract](../../docs/agent-interface.md#read-whole-workout-duration)

Use `get_muscle_progress` to compare work sets by primary muscle group. Pass `date` to select a reporting week or omit it for the current one. Add `include_targets=true` with `targets:read` to include configured goals for the current week. Add `include_custom=true` with `routines:read` to include saved custom work in the aggregate. [Muscle progress contract](../../docs/agent-interface.md#read-weekly-muscle-progress)

Each page contains up to 12 groups by default. Set `limit` from 1 to 24. When `nextOffset` is present, use it as `offset` and pass the returned `through` and `revision` with the same filters. Group numbers identify a series only within that query and revision. If the journal changes, start again with `offset=0` and omit `revision`.

Use `side="left"` or `side="right"` when logging a set for one side. Omit `side` for an unlabeled set. A correction replaces the set measurements. Omit `side` from `replacement` to keep the saved label, set it to `"left"` or `"right"` to assign a label, or set it to `null` to clear the label.

For a band or bodyweight correction, omit `load` and `unit` to keep a saved auxiliary load when the resistance stays the same. Supply both fields to set a measured value, or set both to `null` to clear it. A resistance change without a new pair clears the previous auxiliary load. External-load corrections require a measured value and its unit.

## Record meal habits

Call `get_food_habits` with a `YYYY-MM-DD` date to read meals with protein (`proteinMeals`) and meals with fruit or vegetables (`produceMeals`). A missing field is unrecorded. A recorded zero means the user reported zero meals.

Call `log_food_habits` with the date, a fresh `idempotency_key`, and `protein_meals`, `produce_meals`, or both. Each supplied count is an integer from 0 to 3. Include exactly those counts' current values in `expected`, using `proteinMeals` and `produceMeals` as its keys. Use `null` when the count is unrecorded. A non-null expectation requires `food:read` as well as `food:write`. The result contains the date and the submitted counts.

When a write times out, retry with the original UUID and inputs. If the current count conflicts with `expected`, read the saved values before starting a new write.

## Record manual weight and waist measurements

Call `get_body_measurements` with a reporting date or omit the date for today in the server’s timezone. An omitted `weightKg` or `waistCm` field has no manual journal entry.

Call `log_body_measurements` with the weight in `weight_kg`, waist circumference in `waist_cm`, or both. The result uses kilograms and centimeters and shows the submitted measurements rounded to a tenth. Provide exactly the submitted fields in `expected` using `weightKg` and `waistCm`. Use the saved value for corrections and `null` for a blank entry. Use a fresh UUID for each new request. If the result is uncertain, repeat the same inputs and UUID using the same credential. If the saved value changed, read it again before starting a correction. [Manual measurement contract](../../docs/agent-interface.md#manual-body-measurements)

## Record a supplemental checklist

Call `get_supplemental_workout` for the relevant date. Omit the date for today in the server's reporting timezone. An unassigned date has a null routine. A future preview has a null write snapshot.

Call `log_supplemental_completion` with the date, current snapshot, a fresh `idempotency_key` and the complete list of IDs to keep checked in `completed`. Include any already checked exercises you want to retain. If the result is uncertain, repeat the same inputs and key using the same credential. If the snapshot has changed, read the checklist again before preparing a new update. [Supplemental checklist contract](../../docs/agent-interface.md#supplemental-checklists)

## Serve private MCP over HTTP

Use the HTTP bridge when your MCP client should connect without launching an adapter on its own machine. Each request uses a scoped Fitness Log bearer credential. The bridge accepts POST and returns JSON without a persistent MCP session. This workflow supports clients that send a bearer credential directly. Hosted connectors that require OAuth discovery need a separate integration. [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) · [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)

### Enable the Docker bridge

Use Docker Engine 28 or newer with its default bridge networking and complete the ordinary Fitness Log setup so the owner password exists. Run the following from the same checkout or source directory. Use the same Compose project name and any existing overrides. Enabling the bridge on an existing installation recreates the app container to publish the bridge port, using the existing `data` volume. Include the MCP override on future Compose updates while you want the bridge enabled. [Docker localhost publishing](https://docs.docker.com/engine/network/port-publishing/#publishing-ports) · [Ordinary Docker setup](../../README.md#start-with-docker-compose)

```sh
docker compose -f compose.yaml -f compose.mcp.yaml up -d --build --wait
```

The base Compose file publishes only the app. With the override, Docker builds the bridge from its pinned dependencies and publishes its port on host loopback. The first build needs internet access to download the base images and dependencies. For local-only clients, leave `FITNESSLOG_MCP_HTTP_ORIGIN` unset and use `http://127.0.0.1:8781/mcp`. If `8781` is busy, set `FITNESSLOG_MCP_HTTP_PORT` in the same local `.env` used for Fitness Log and use that port in the client or reverse proxy. The bridge connects only to its own app container’s loopback socket. It uses the app’s configured origin for the HTTP Host check.

Compose waits for the bridge to listen and for the app to return a bearer challenge at its configured origin. If the bridge is unhealthy, check that the app is running and that `FITNESSLOG_ORIGIN` matches the app’s address, including any non-default port. The readiness check runs without a credential.

On the Docker host, an unauthenticated `curl -i -X POST http://127.0.0.1:8781/mcp` should return `401 Unauthorized`. Use the selected port if you changed it. Then issue a separate credential for each client and add the endpoint to its configuration. [Issue a credential](#issue-a-credential) · [Configure Codex or Claude Code](#connect-a-client-over-http)

**Settings → Agent access** shows the configured endpoint and can copy a Codex or Claude Code configuration. The snippets refer to `FITNESSLOG_AGENT_TOKEN` in the client's environment. A loopback endpoint is for clients on the server computer. The Settings address comes from the same Compose override as the bridge and can be copied before issuing a credential.

### Enable the prebuilt Docker bridge

Some release packages include a bridge image and Compose override for each packaged app architecture. Verify `SHA256SUMS`, install the matching prebuilt app, and keep the same Compose project name. This example uses the `fitnesslog` project and the ARM64 assets one directory above the extracted source. Use the AMD64 files on x86-64 hosts. [Verify and install the app image](../../docs/operations.md#install-from-a-prebuilt-image)

```sh
docker image load --input ../fitness-log-mcp-image-arm64.tar.gz
docker compose -p fitnesslog \
  -f compose.yaml -f ../compose.arm64.yaml \
  -f compose.mcp.yaml -f ../compose.mcp.arm64.yaml \
  up -d --wait --no-build --pull never
```

The last override selects the bridge image from the same release. With both images loaded locally, starting or updating the pair needs no build or registry access. Keep the four files and the same project name for subsequent Compose operations. Use `http://127.0.0.1:8781/mcp` from the host, or configure a private HTTPS endpoint below.

If your package contains only the app image, keep its override and run `docker compose -p fitnesslog -f compose.yaml -f ../compose.arm64.yaml -f compose.mcp.yaml build mcp` while online. Start it with the same three files and `up -d --wait --no-build`.

### Connect from another device using private HTTPS

For Tailscale, connect the Docker host and the client machine to the same tailnet. Check `tailscale serve status` and choose an unused HTTPS port, such as `8444`. On the Docker host, run the following command. If you changed the bridge’s loopback port, substitute that port for `8781`. Use Serve with your tailnet access rules. [Tailscale Serve command](https://tailscale.com/docs/reference/tailscale-cli/serve) · [Tailscale access controls for Serve](https://tailscale.com/docs/features/tailscale-serve#get-started-with-serve)

```sh
tailscale serve --bg --https=8444 http://127.0.0.1:8781
```

Copy the exact HTTPS origin printed by `tailscale serve`, including the port. In the installation’s local `.env`, set `FITNESSLOG_MCP_HTTP_ORIGIN` to that value. For example, set `FITNESSLOG_MCP_HTTP_ORIGIN=https://device.example-tailnet.ts.net:8444`. The MCP origin is a separate setting from the app’s `FITNESSLOG_ORIGIN`. Run the same bridge startup command again to apply the new origin. From the client machine, use that HTTPS origin followed by `/mcp`, for example `https://device.example-tailnet.ts.net:8444/mcp`. A credential-free POST to that URL should return `401 Unauthorized`. The bridge now expects the proxy’s Host, so a request addressed to `127.0.0.1` gets `421`.

For another private HTTPS reverse proxy, forward `/mcp` to the host’s bridge port and preserve the original `Host`, `Authorization`, and MCP headers. Use private-network access controls and keep request headers out of the proxy logs. Configure `FITNESSLOG_MCP_HTTP_ORIGIN` to the proxy’s exact HTTPS origin.

### Disable the Docker bridge

If you enabled the example Tailscale listener, run `tailscale serve --bg --https=8444 off` on the host using the same HTTPS port you chose. With the same project name and app overrides used to start Fitness Log, remove the `mcp` service, then start the app with its ordinary Compose files. The app keeps using its existing data volume. [Disable a Tailscale Serve listener](https://tailscale.com/docs/reference/tailscale-cli/serve#disable-tailscale-serve) · [Remove a Compose service](https://docs.docker.com/reference/cli/docker/compose/rm/)

```sh
docker compose -f compose.yaml -f compose.mcp.yaml rm --stop --force mcp
docker compose -f compose.yaml up -d --wait
```

### Run the bridge on the host with uv

Start Fitness Log, then run the following from the repository root. The standalone bridge listens on `127.0.0.1:8781` by default. A local client uses `http://127.0.0.1:8781/mcp`.

```sh
uv --directory clients/mcp run --locked fitness-log-mcp-http
```

Set `FITNESSLOG_BASE_URL` in the bridge process environment to the exact Fitness Log app origin. When the app has a configured HTTPS origin, use that HTTPS address. An app on the default loopback port can use `http://127.0.0.1:8780`. Set `FITNESSLOG_MCP_HTTP_PORT` to change the bridge’s loopback port. For access from another device, put the bridge behind your private HTTPS proxy. Set `FITNESSLOG_MCP_HTTP_ORIGIN` in the bridge process environment to the proxy’s exact HTTPS origin and restart the bridge. [Private HTTPS proxy setup](#connect-from-another-device-using-private-https)

### Connect a client over HTTP

Issue a separate credential for each assistant and grant only the scopes it needs. Supply the credential as `FITNESSLOG_AGENT_TOKEN` in the environment of the client process using your secret manager or launcher. Keep the token out of `.env`, Compose files, client configuration files, and command arguments. Replace the example URL with the bridge’s exact endpoint including `/mcp`. [Issue a credential](#issue-a-credential)

```toml
[mcp_servers.fitness_log]
url = "https://device.example-tailnet.ts.net:8444/mcp"
bearer_token_env_var = "FITNESSLOG_AGENT_TOKEN"
```

[Codex Streamable HTTP settings](https://learn.chatgpt.com/docs/extend/mcp?surface=cli#streamable-http-servers)

For Claude Code, use a local MCP configuration with the environment reference left as written. [Claude Code HTTP setup and variable expansion](https://code.claude.com/docs/en/mcp#example-with-variable-expansion)

```json
{
  "mcpServers": {
    "fitness-log": {
      "type": "http",
      "url": "https://device.example-tailnet.ts.net:8444/mcp",
      "headers": {"Authorization": "Bearer ${FITNESSLOG_AGENT_TOKEN}"}
    }
  }
}
```

See the [agent interface guide](../../docs/agent-interface.md) for routine review, or run the [named MCP client release check](../../docs/agent-release-verification.md) in Docker.
