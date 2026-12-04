# Windows release verification

## Test environment

The available Windows guest is Windows 11 Pro 25H2 ARM64, build 26200.9974, under Parallels on an Apple M1 Max. Guest processor queries reported that firmware virtualization, second-level address translation, and VM monitor extensions were unavailable. Parallels reported that nested virtualization was off. Apple’s virtualization framework supports nested virtualization starting with M3. The guest had no Docker CLI or Docker Engine. [Apple virtualization framework](https://developer.apple.com/documentation/virtualization/vzgenericplatformconfiguration/isnestedvirtualizationsupported)

A read-only check on 3 December 2026 confirmed the same virtualization flags. Windows Subsystem for Linux, Virtual Machine Platform, Windows Hypervisor Platform, and Hyper-V were disabled. The shipped preflight stopped at the missing Docker Desktop CLI. The guest was shut down after the check.

Docker Desktop for Windows on Arm is in Early Access and uses WSL 2. Microsoft requires nested virtualization to run WSL 2 inside a Windows VM. Parallels documents that nested virtualization and WSL 2 are unavailable in its Windows 11 guest on Apple silicon. The Docker Engine installation check needs a supported Windows host with hardware virtualization available to Windows. [Docker Desktop Windows requirements](https://docs.docker.com/desktop/setup/install/windows-install/#system-requirements) · [Microsoft WSL FAQ](https://learn.microsoft.com/en-gb/windows/wsl/faq#can-i-run-wsl-2-in-a-virtual-machine) · [Parallels Windows 11 limitations](https://kb.parallels.com/en/129497)

Fitness Log runs Linux containers on supported Windows Docker Desktop installations. The container uses Linux file permissions to protect owner data. Running its bundled server directly in Windows Python is outside that installation path.

## Native package and browser checks

The exact sealed `f8a7a58` ARM64 subset passed the shipped PowerShell checker on Windows 11 ARM64. The Unicode and bracket fixture reached 411 UTF-16 code units at the deepest extracted path. All 825 source files and 878 Git objects matched. The app and bridge archives matched their 102- and 128-component CycloneDX reports. Standalone Compose resolved both configurations with builds and pulls disabled. Windows-local Docker Engine execution remains open.

The later `edcba09` ARM64 and architecture-neutral subset passed all ten package checksums on the Mac. The host check verified the Git bundle checksum and independently rebuilt its tree from 843 archived files. The Windows guest reached its desktop, but Parallels could not start the verifier. The latest completed native Windows package check is `f8a7a58`.

The exact sealed `c4680b8` package passed the shipped PowerShell checker on Windows 11 ARM64. The Unicode and bracket fixture reached 287 UTF-16 code units at the MCP SBOM path and 411 at the deepest extracted file. All 811 extracted files and 864 reachable Git objects matched. The audited ARM64 app and bridge archives matched their 102- and 128-component CycloneDX inventories. Standalone Compose resolved the two configurations with builds and pulls disabled.

A separate native Edge 158 run used a fresh profile and a 390 CSS px viewport against a synthetic HTTPS fixture. Workouts showed Band 3 and 0 lb targets with blank completed-rep fields. The browser loaded the exact Bird Dog model, switched between Side and Overhead views, and returned to the workout. The journal stayed at revision zero. These checks cover the package and browser, with Windows-local Docker Engine execution still open.

At `fc63fc8`, PowerShell 5.1 verified the source-only subset of sealed release `8d3d093` at the original 260-code-unit boundary with stock Windows tar. A separate Unicode and bracket fixture verified package artifacts at 287 code units and the extracted source tree at 411. The deeper run used Python’s filtered extraction and a compact disposable Git metadata path. All 811 extracted files, 864 reachable Git objects, and both ARM64 images and CycloneDX inventories matched. A checksum-valid older Compose override was rejected, and both scratch directories were removed. The Windows test did not require a system policy change.

The same PowerShell checker passed a 312-code-unit source-only fixture that reached 231 UTF-8 bytes at Git’s prospective metadata path. It used the disposable Git path and removed it afterward. The no-argument entry point also generated and verified the source package from a trusted public checkout with an ordinary 61-code-unit TEMP path. It matched the same 811 extracted files and 864 reachable Git objects.

The checker shipped in `8d3d093` passed native Windows PowerShell verification of the ten-file ARM64 subset with Unicode and brackets in the package path and temporary extraction parent. The longest extracted path was 227 UTF-16 code units. A separate run of that release reached 260 code units, where the extracted-source audit and PowerShell cleanup failed. The fixture removed its temporary folder using an extended-length path.

At `1492277`, native Windows ARM64 PowerShell verified the single-architecture ARM64 subset of sealed release `6fd3415` from a folder containing Unicode characters and literal brackets. The checker streamed the source archive into stock Windows `tar.exe` and matched all 811 extracted files, 864 Git objects, and both app and MCP images and inventories. Replacing the ARM64 Compose override with one from `8addd7b` failed the public revision check even after recalculating the override’s checksum. This exercised package verification and standalone Compose configuration. Windows-local container execution remains open.

At `8addd7b`, native PowerShell and Windows `tar.exe` verified all 18 package checksums and all 811 extracted files. The public bundle audit covered 864 reachable objects. Both app and MCP image identities and their CycloneDX manifests matched on ARM64 and AMD64. Standalone Compose resolved the app and optional MCP service for both architectures. Windows-local container execution remains open. [Check the release package from PowerShell](#check-the-release-package-from-powershell)

At `4070167`, ARM64 Windows 11 used PowerShell 5.1 and stock `tar.exe` to verify all 18 candidate checksums, extract 806 reviewed files, and audit 859 Git objects. All four saved image identities and CycloneDX manifests matched. The updated PowerShell runbook resolved both architecture options and the exact `d238ad4` upgrade inputs from directories with spaces. Standalone Compose resolved two ordered environment files outside the release folder and kept the project volume, ports, HTTPS origin, and timezone in the ARM64 app and MCP configuration. The lifecycle commands used stand-ins, with Windows-local container execution still pending. [Install or update from PowerShell](#install-or-update-from-powershell) · [Release audit](release-content-audit.md#recorded-checks)

At `35af2e6`, PowerShell 5.1 on Windows 11 ARM64 checked all 18 release hashes. Stock `tar.exe` extracted 865 files, Git verified 918 reachable objects, and all four app and MCP bridge image inventories, Compose overrides, and CycloneDX reports matched. Standalone Compose v5.8.1 resolved app-only and app-plus-bridge configurations for ARM64 and AMD64, with the expected loopback and local-image settings. Windows-local Docker execution remains open. [PowerShell package check](#check-the-release-package-from-powershell)

Eight targeted CLI and archive-identity tests passed in the guest. The fixture used portable embedded Python, whose module search path required an entry for the extracted test directory before running child scripts. The runbook's PowerShell and Compose configuration checks ran independently. The optional portable-Python SSL fixture did not initialize a Windows trust context. [Python's embedded distribution](https://docs.python.org/3/using/windows.html#the-embeddable-package)

- The official Windows ARM64 Compose v5.8.1 executable ran in the guest after its SHA-256 digest was checked. The base, development, and health configurations resolved correctly in a Windows directory containing spaces. Tests checked the default loopback port, named data volume, container protection flags, read-only development bind mount, and process environment overrides. [Compose v5.8.1 release](https://github.com/docker/compose/releases/tag/v5.8.1)
- Windows ARM64 Python 3.12.10 confirmed that the runtime does not provide the POSIX owner-ID and no-follow file operations used by the server's secure store.
- A Windows HTTP client exercised an isolated Linux Docker instance over the Parallels-only network, through a temporary Windows loopback forward. Health, login and logout, protected log access, catalog and 3D asset delivery, rejection of a mismatched write origin, workout save and readback, and routine scheduling all passed with synthetic data. Docker and its storage ran on the Mac.
- A separate physical Windows 11 Pro 26H2 AMD64 host passed read-only discovery. Windows PowerShell parsed the verification script and its real preflight reached the Docker Desktop prerequisite. The host had neither Docker Desktop nor WSL available, and no local engine ran. On supported x86-64 hosts, Docker Desktop also offers Hyper-V and Docker VMM. A Windows-local check can use any supported Linux-container backend once its hardware and Windows features are available. [Windows 11 release information](https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information) · [Docker Desktop backend requirements](https://docs.docker.com/desktop/setup/install/windows-install/#system-requirements)
- Windows PowerShell 5.1 in the ARM64 guest parsed the revised verifier with `-UpgradeFrom`. The actual command reached the missing Docker Desktop prerequisite. Disposable executable stand-ins checked argument handling and restoration of the caller's environment on success and failure. Windows Python resolved the upgrade script's sibling import and extracted both Git archives. The standalone Compose executable read both the pinned smoke path and an explicit archive-style path containing spaces.
- Microsoft Edge 158.0.4370.45 in the ARM64 guest passed the `61a0d99` to `ed4811d` browser upgrade against a disposable server on the Mac. It kept the original workout and routine IDs, logged weights and durations, planned 25- and 40-second holds, and CSV measurements. Both historical Side Plank cards showed the correct Hold cue at 1.9 seconds in both camera views online. The refreshed encrypted vault reopened after disconnecting and the upgrade made no journal or routine writes. The optional offline 3D download did not reach the ready state during its separate 80-second check. [Catalog migration results](catalog/README.md#reproducible-update)
- At `af7d4b2`, a fresh Edge 158.0.4370.45 profile on Windows 11 ARM64 downloaded all 32 models and the viewer. The decoded files matched the server manifest. After a full browser restart with the Windows loopback bridge stopped, the encrypted workout vault opened and played the Side Plank demo in both camera views with zero requests to the relay. Removing the media offline cleared the download and kept the workout shell. This run used a fresh profile. [Offline workouts](operations.md#offline-workouts)
- The audited bundle for `7970498` passed a native Windows ARM64 check in Windows PowerShell 5.1.26100.9974, with Python 3.14.10, MinGit 2.56.1.windows.2 and Windows `tar.exe` from libarchive 3.8.9. All 20 release-audit unit tests passed. The Windows runner generated a fresh package, checked both hashes, extracted the 489-file source, cloned its single public root, audited 539 Git objects and matched file hashes between the archive and checkout. The paths contained spaces. Docker was outside this source package test. [Python 3.14.10 release](https://www.python.org/downloads/release/python-31410/) · [Git for Windows release](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2)
- Native Windows ARM64 PowerShell checked all eight release checksums and all 531 extracted files from `71a0f6d`. MinGit's Windows `core.autocrlf` default changed 417 files when the verifier re-archived the clone. With the Git archive defaults pinned in the corrected verifier, bytes and executable modes matched across all 531 paths and the audit checked 581 reachable objects. Standalone Compose v5.8.1 resolved the exact arm64 prebuilt override with `NUL` as the environment file, loopback-only binding, a named data volume and both building and pulling disabled. The Windows-local runtime preflight reported the missing Docker Desktop CLI. [Git attributes](https://git-scm.com/docs/gitattributes) · [Git archive settings](https://git-scm.com/docs/git-archive)
- The exact `7c4138d` source-only package passed in the same Windows ARM64 guest with the shipped auditor and the default MinGit configuration. Both package digests matched, all 541 extracted files matched the tar, and the single public root passed the audit of 541 reachable paths and 591 objects. Standalone Compose resolved the source configuration, including its loopback binding, named volume and read-only application. [Package audit](release-content-audit.md#recorded-checks)
- Native Windows ARM64 PowerShell 5.1.26100.9974 verified all eight artifact checksums from the exact `a16224d` package. This covered the source and Git bundle, both image archives, both Compose overrides and both Debian inventories. Windows `tar.exe` extracted the source into a path containing spaces, and the shipped auditor matched all 556 extracted files to the archive. For each archived image, the auditor matched 193 application and notice files, confirmed `/data` was empty, and verified the image's inventory of 97 Debian binaries and 69 exact source versions. The Windows-local Docker Engine check remains open. [Package audit](release-content-audit.md#recorded-checks)

A separate `a16224d` test opened the synthetic owner sign-in screen in a fresh headed Microsoft Edge 158.0.4370.45 profile on Windows ARM64. The browser automation timed out after activating sign-in, before offline setup.

For the `0e5d040` to `faea62b` upgrade, all eight checksums for each package matched. Native Windows ARM64 Compose v5.8.1 resolved both exact source and image override configurations from paths containing spaces. Native Windows ARM64 Python 3.14.10 checked the archive identity metadata for both packages. The Windows guest still reported no firmware virtualization, SLAT, VM monitor extensions or Docker CLI. [Docker Desktop Windows requirements](https://docs.docker.com/desktop/setup/install/windows-install/#system-requirements)

The same package pair passed the actual upgrade and independent restore on Docker Desktop for Mac using native Linux arm64 and emulated Linux amd64. Both runs verified the loaded image identity against the adjacent archive before starting the fixture. They kept the health device key and its receipt through the same-volume upgrade, restored the journal, routines, preferences and health readings to a second volume, and required a new health key after restore. Both loaded packages stayed available after cleanup. The Windows-local Docker Engine check remains open.

At `6425358`, native Windows ARM64 Python 3.14.10 used zlib-ng 2.2.4. At serving gzip level 6 it measured 167,253 bytes for the seated leg curl and 160,138 bytes for the leg extension, above the 150 KiB limit. The export correction in `652c913` kept the 60 Hz keys and cleared floating-point roundoff near zero. The same Windows installation then measured 148,046 and 150,363 bytes and passed all eight package checksums, 699 extracted files, 751 public Git objects, and both prebuilt image, inventory, and Compose override checks. The Windows-local Docker execution check still needs a machine with a supported local Linux-container engine. [CPython dependency pin](https://raw.githubusercontent.com/python/cpython/v3.14.10/PCbuild/python.props#L79) · [Release audit](release-content-audit.md#recorded-checks)

At `f736981`, native Microsoft Edge 158.0.4370.45 passed the workout and offline replacement workflow on Windows 11 Pro ARM64. Windows verified the Microsoft Authenticode signature and the executable’s ARM64 machine type. The test checksum matched the exact archived source, which ran on a disposable Mac server behind a private Windows loopback bridge. The owner endpoint returned `401` without a session. The fixture signed in through the production endpoint and installed that synthetic HttpOnly, SameSite Strict session in a fresh headed Edge profile. [Release audit](release-content-audit.md#recorded-checks)

The browser showed the scheduled routine and existing set, found Low Platform Step-Up in the Library, saved an edited set at 11 reps, and displayed it after navigation to a fresh page. The journal revision advanced once. With the server stopped, the encrypted vault opened after separate browser restarts and recovered a planned replacement with its 8-rep set. After reconnecting, the fixture suppressed the success response for the first sync. Edge retried the same request body, received the original receipt, and added no extra journal revision. A later offline undo preserved both logged sets, the saved routine, and the synthetic daily note. Replacing and undoing the exercise produced two receipts. [Offline workouts](operations.md#offline-workouts)

At `9f1fbe9`, headed Microsoft Edge 158.0.4370.45 ran a fresh profile in Windows 11 ARM64 build `26200.9974`. Windows verified the executable's ARM64 machine type and Microsoft signature. The synthetic login and four-second workout timer passed against the exact packaged Linux ARM64 image on the Mac's Docker engine. A full reload preserved the active timer, and finishing it produced the matching daily duration in Progress. With the fixture stopped, a fresh Edge process unlocked the encrypted vault and played the checksum-matched Hip Thrust GLB. Foot end, Three-quarter, and Side kept the same two-second Hold pose using SwiftShader software rendering. After the fixture restarted, **Online log** returned to the saved duration and original journal. The test cleaned its temporary profile and relay and shut down the guest through ACPI. [Offline workouts](operations.md#offline-workouts) · [Workout time](training-progress.md#workout-time)

At `b8ab3a7`, native Windows ARM64 PowerShell verified all 18 release digests, 795 extracted source files, and 848 public Git objects. Standalone Compose resolved the app and optional bridge for both architectures. The shipped auditor reconstructed all four CycloneDX manifests from the archived images and matched the app's 102 components and the bridge's 128 components on each architecture. Docker execution on the Windows host remains open. [Package verification](#check-the-release-package-from-powershell) · [Release audit](release-content-audit.md#recorded-checks)

### MCP agent token files

Native Windows 11 ARM64 with CPython 3.14.10 checked synthetic files on the guest’s local volume. The stdio credential reader accepted the current account’s file with or without allow entries for `SYSTEM` and local `Administrators`. It rejected a different owner, an inherited Everyone read grant, an explicit Users read grant, a null DACL, and a final symlink. The Windows source-package CI job runs the same native cases on x86-64 and Arm64. [MCP credential setup](../clients/mcp/README.md#install-from-a-local-checkout)

All six native cases also passed with the exact `fe75bf0` wheel. The ARM64 guest verified its SHA-256, unpacked it into an isolated CPython directory, and confirmed the checker was imported from that directory. The test removed the synthetic files and transfer. The Windows guest was shut down after verification.

### Playback diagnostic rehearsal

At `9a4e2ae`, Edge 158.0.4370.45 in a fresh headed profile on Windows 11 25H2 ARM64 build 26200.9974 completed the 30-second Bodyweight Squat diagnostic against a disposable authenticated server on the Parallels network. The viewport was 1,256 × 781 CSS px and the canvas was 638 × 408 at device pixel ratio 1. The default-quality Side view at normal speed recorded 308 intervals over 30.034 seconds, averaging 10.3 submitted WebGL draws per second. The p95 interval was 201.0 ms and the longest was 507.6 ms. The viewer switched to the adaptive 30 fps target and missed the 20 ms target in this run. [Playback diagnostic and draw timing](motion-and-media.md#measure-playback-on-a-phone)

The preview retained the 2.15-second pose across Front and Side. The server received the authenticated assets and recorded zero journal or routine writes. In a separate fresh Edge profile using the same options and WebGL2 context attributes, ANGLE reported the Parallels Display Adapter (WDDM) through Direct3D11, with WebGL and GPU compositing enabled. The Mac host was running other release checks during the measurement. The timing applies to this virtualized, concurrently loaded run. A physical Windows renderer check remains open. [Microsoft Edge DevTools Protocol](https://learn.microsoft.com/en-us/microsoft-edge/devtools/protocol/)

A local Chromium experiment used the same canvas size and scene. The scene made two draws per frame, with 5,930 avatar triangles and 22 grid lines. ANGLE Metal submitted about 60 frames per second in each tested configuration. Two short software-rendered SwiftShader runs with default 4× antialiasing measured 25–26 frames per second. Turning antialiasing off at the same resolution improved that proxy to 33–37 frames per second and visibly roughened the model outlines. Lower resolution with antialiasing gave mixed results. The release keeps its render settings. The experiment used different graphics backends from the Parallels Edge check.

## Check the release package from PowerShell

Windows can verify and extract the package before Docker Desktop is installed. Download `SHA256SUMS`, the source archive, and the image and Compose override for your architecture into the same folder. Run PowerShell there. Use `arm64` on Windows on Arm and `amd64` on Intel or AMD x86-64. [Windows tar](https://learn.microsoft.com/en-us/windows/tar/) · [Get-FileHash](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.utility/get-filehash)

```powershell
$architecture = 'amd64'
$checksums = Get-Content -LiteralPath 'SHA256SUMS' -Encoding Ascii
$files = @('fitness-log-source.tar.gz', "fitness-log-image-$architecture.tar.gz", "compose.$architecture.yaml")
foreach ($file in $files) {
    $entry = @($checksums | Where-Object { $_.EndsWith("  $file", [StringComparison]::Ordinal) })
    if ($entry.Count -ne 1 -or $entry[0] -notmatch '^[0-9a-f]{64}  ') { throw "Missing or invalid checksum for $file." }
    $expected = $entry[0].Substring(0, 64)
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ine $expected) { throw "Checksum mismatch for $file." }
}
New-Item -ItemType Directory -Path '.\source' -ErrorAction Stop | Out-Null
tar.exe -xf '.\fitness-log-source.tar.gz' -C '.\source'
if ($LASTEXITCODE -ne 0) { throw 'Source extraction failed.' }
```

Follow the [PowerShell installation steps](#install-or-update-from-powershell) with a Windows-local Linux container engine. If Windows lacks the virtualization required for a local engine, run Fitness Log on a Linux or macOS computer you control and open its private HTTPS address from Windows. [Private HTTPS access](../README.md#access-from-your-phone)

The `windows-source-package` CI job checks both x86-64 and Arm64 runner labels. It creates an audited source package, checks the digests with Windows PowerShell, extracts it with Windows `tar.exe`, compares every extracted filename and its contents with the audited archive, and checks out and audits the public Git bundle. Run the same package check from a checkout with Python 3.11 or later and Git for Windows. The separate Docker Desktop check covers the local engine, containers, and volume. The `windows-2025` runner uses Windows Server, which is outside Docker Desktop’s supported Windows versions. GitHub treats nested virtualization on hosted runners as experimental. [GitHub Windows runner images](https://github.com/actions/runner-images#available-images) · [GitHub hosted runner support](https://docs.github.com/en/actions/concepts/runners/github-hosted-runners#preinstalled-software-for-github-hosted-runners) · [Docker Desktop Windows requirements](https://docs.docker.com/desktop/setup/install/windows-install/#system-requirements)

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tests\check-windows-release-package.ps1
```

To audit an existing complete release folder, run the checker from a trusted checkout of the matching release. It verifies the listed checksums, extracted source, and public Git bundle. For each supplied image architecture it checks the archived image identity, Debian inventory, and generated Compose override against the public commit. This check runs without a Docker engine.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tests\check-windows-release-package.ps1 `
    -PackageDirectory 'C:\Downloads\Fitness Log release'
```

If you downloaded only one architecture, keep the original `SHA256SUMS`, the source archive, and the public Git bundle. Add `-Architecture arm64` or `-Architecture amd64`. The checker verifies the selected app image, Compose override, and inventories, along with the matching MCP files when the manifest lists them. Omit `-Architecture` to verify every artifact in the complete package.

The package checker uses literal extended-length Windows paths for artifacts, the extracted source tree, and cleanup. It uses stock Windows tar when it can start in the extraction directory. For longer working-directory paths it runs the same archive preflight and extracts with `tarfile.data_filter`. That fallback requires Python 3.12 or later, or a patched Python 3.11 with the extraction filter. When Git’s internal metadata path would exceed its limit, its independent checkout runs in a disposable Local AppData directory. This path does not require changing Windows policy or global Git configuration. [Windows path limits](https://learn.microsoft.com/en-us/windows/win32/fileio/maximum-file-path-limitation) · [Python tar extraction filters](https://docs.python.org/3/library/tarfile.html#extraction-filters) · [Git for Windows long paths](https://gitforwindows.org/faq.html#i-get-errors-trying-to-check-out-files-with-long-path-names)

## Install or update from PowerShell

Start Docker Desktop in Linux container mode with Docker Offload disconnected. Run this from the verified release folder that contains `SHA256SUMS` and the extracted `source` directory. This check and the ordinary install commands use Docker directly. [Windows requirements](https://docs.docker.com/desktop/setup/install/windows-install/#system-requirements)

```powershell
$package = (Get-Location).Path
$source = Join-Path $package 'source'
$architecture = 'amd64'  # Use 'arm64' on Windows on Arm.
$engineArchitecture = if ($architecture -eq 'arm64') { 'arm64|aarch64' } else { 'amd64|x86_64' }
$endpoint = docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}'
if ($LASTEXITCODE -ne 0 -or $endpoint -notin @('npipe:////./pipe/dockerDesktopLinuxEngine', 'npipe:////./pipe/docker_engine')) {
    throw 'The desktop-linux context must point to a local Windows named pipe.'
}
$engine = docker --context desktop-linux info --format '{{.OSType}}|{{.Architecture}}|{{.OperatingSystem}}'
if ($LASTEXITCODE -ne 0 -or $engine -notmatch "^linux\|($engineArchitecture)\|Docker Desktop$") {
    throw 'Start Docker Desktop with the Linux engine for this package architecture.'
}
docker --context desktop-linux compose version
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose is unavailable.' }
```

Use the existing Compose project name when updating. Back up the running installation using its current Compose files and a private backup destination before switching releases. Reuse its settings file by absolute path in `$settingsFiles`, including the original `.env` if Compose loaded it implicitly. Keep private settings files outside the release. Preserve the order if you already use several `--env-file` options, and reuse any settings previously supplied in the shell. Leave `$settingsFiles` empty for a new installation using defaults. [Backups](../README.md#backups) · [Compose environment files](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/#substitute-with---env-file)

```powershell
$project = 'fitnesslog'
$settingsFiles = @()  # Example: @('C:\Private\Fitness Log\fitness.env')
$composeArgs = @('-p', $project)
foreach ($file in $settingsFiles) {
    $composeArgs += @('--env-file', (Resolve-Path -LiteralPath $file -ErrorAction Stop).ProviderPath)
}
$composeArgs += @('-f', (Join-Path $source 'compose.yaml'),
                  '-f', (Join-Path $package "compose.$architecture.yaml"))
Set-Location -LiteralPath $source -ErrorAction Stop
docker --context desktop-linux image load --input (Join-Path $package "fitness-log-image-$architecture.tar.gz")
if ($LASTEXITCODE -ne 0) { throw 'App image load failed.' }
```

For an installation that uses the optional MCP bridge, verify its image archive and override hashes against `SHA256SUMS` from the same package, then add its two Compose files. Use the same four files for future startup, backup, and update commands. [MCP prebuilt setup](../clients/mcp/README.md#enable-the-prebuilt-docker-bridge)

```powershell
docker --context desktop-linux image load --input (Join-Path $package "fitness-log-mcp-image-$architecture.tar.gz")
if ($LASTEXITCODE -ne 0) { throw 'MCP bridge image load failed.' }
$composeArgs += @('-f', (Join-Path $source 'compose.mcp.yaml'),
                  '-f', (Join-Path $package "compose.mcp.$architecture.yaml"))
```

For a new installation, set the owner password interactively once.

```powershell
docker --context desktop-linux compose @composeArgs run --pull never --rm --no-deps app python manage.py set-password
if ($LASTEXITCODE -ne 0) { throw 'Owner password setup failed.' }
```

Start the app or recreate the existing project with the new images. The project keeps its original volume on an update. Sign in at its configured address, or `http://127.0.0.1:8780` with the defaults.

```powershell
docker --context desktop-linux compose @composeArgs up -d --wait --no-build --pull never
if ($LASTEXITCODE -ne 0) { throw 'Fitness Log did not start successfully.' }
docker --context desktop-linux compose @composeArgs ps
```

## Independent installation gate

On 3 December 2026, the exact `21abecd` source, app images, and optional bridge package passed on native Windows 11 Pro ARM64 with Windows PowerShell 5.1, Python 3.14.10, MinGit 2.56.1, and standalone Compose 5.8.1. All 14 checksums, 749 extracted source files, 802 reachable public Git objects, and all four image inventories matched. Compose resolved app-only and app-with-bridge configurations for ARM64 and AMD64. It verified the matching image tags, loopback-only ports, and local-image settings. The Docker Desktop runner stopped at its engine preflight because the guest has no Docker CLI or local Linux engine pipe and its virtualization support is unavailable. [Native Linux bridge verification](linux-verification.md#prebuilt-mcp-bridge-on-native-linux) · [Package audit](release-content-audit.md#recorded-checks)

For `2d853fb`, all eight package artifacts matched their checksums. The source archive and both image inventories identify public revision `05854e63c19c47c1baf95f5ed49728d4cbac59f7`. Mac Docker Desktop passed the install and restore checks for both images. A supported Windows installation with a local Linux-container engine is still required for the Windows execution check. Apple's Virtualization framework reports that nested virtualization is unavailable on the M1 Max test host. The Windows GitHub-hosted CI jobs cover package checks. [Package audit](release-content-audit.md#recorded-checks) · [Apple Virtualization](https://developer.apple.com/documentation/virtualization/vzgenericplatformconfiguration/isnestedvirtualizationsupported) · [Windows Docker Desktop requirements](https://docs.docker.com/desktop/setup/install/windows-install/#system-requirements)

The exact `9060cab` release passed its shipped package checker in native Windows ARM64 PowerShell. All 18 package checksums, 878 extracted source files, 931 reachable public Git objects, and all four image inventories and CycloneDX reports matched. Standalone Compose resolved ARM64 and AMD64 app-only and app-with-MCP configurations with read-only services, local images, and loopback ports. A fresh guest check found no Docker CLI or engine and no virtualization extensions supplied to Windows. Docker Desktop execution still requires a supported Windows host. [Windows Docker Desktop requirements](https://docs.docker.com/desktop/setup/install/windows-install/#system-requirements) · [Parallels Windows limitations](https://kb.parallels.com/en/129497)

Run the following checks from a fresh checkout on a Windows machine that meets Docker Desktop's requirements. Docker Desktop should be using Linux containers, and Python 3 should be available on the host. The smoke suite creates and removes its own containers and volumes and uses synthetic data.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tools\verify-windows-compose.ps1
```

The runner checks that the Docker Desktop Linux container engine uses a Windows-local named pipe and matches the Windows host architecture. If Docker Offload is enabled on the test host, disconnect it in Docker Desktop before running so the check exercises the local backend. The runner uses the release Compose file and runs the synthetic smoke suite. HTTP probes connect directly to the fixture’s loopback port, even when the host configures a proxy. The pass criteria are owner login, same-origin checks, exercise and routine access, logging a set, container restart, and restoring a backup into a second Compose instance. [Docker Offload behavior](https://docs.docker.com/desktop/setup/vm-vdi/#use-docker-offload)

For a prebuilt package, verify its checksums, check the local engine, and load the app image using the steps above. From the extracted `source` directory, run the verifier with the override in the package folder. It compares the loaded image ID with the adjacent archive and runs the disposable installation, restart, backup and restore checks. [Package checksums and extraction](#check-the-release-package-from-powershell) · [Windows installation](#install-or-update-from-powershell)

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tools\verify-windows-compose.ps1 -ImageOverride "..\compose.$architecture.yaml"
```

The package image stays in the local image store after the verification. The test removes its own containers and volumes.

### Check the optional prebuilt MCP bridge

When the package includes a bridge image, verify the full release folder using the PowerShell package checker. After loading and checking the app image as above, load the bridge for the same architecture and pass both generated overrides from that release folder. The runner matches both locally loaded images to their adjacent archives and requires one public release revision. It uses a separate synthetic installation to check scoped MCP access and revocation without building or pulling either image. [Package verification](#check-the-release-package-from-powershell) · [Prebuilt bridge installation](../clients/mcp/README.md#enable-the-prebuilt-docker-bridge)

```powershell
docker --context desktop-linux image load --input "..\fitness-log-mcp-image-$architecture.tar.gz"
if ($LASTEXITCODE -ne 0) { throw 'MCP bridge image load failed.' }
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tools\verify-windows-compose.ps1 `
    -ImageOverride "..\compose.$architecture.yaml" -McpImageOverride "..\compose.mcp.$architecture.yaml"
```

### Check upgrades and restores

To verify a same-volume upgrade between two prebuilt releases, check the hashes and extract the source archive into `source` inside each package folder. Keep each Compose override next to its image archive. Use the checked `desktop-linux` engine and Python 3.12 or later. These example package directories can contain spaces.

```powershell
$architecture = 'amd64'  # Use 'arm64' on Windows on Arm.
$older = (Resolve-Path -LiteralPath 'C:\Downloads\Older Package' -ErrorAction Stop).ProviderPath
$newer = (Resolve-Path -LiteralPath 'C:\Downloads\Newer Package' -ErrorAction Stop).ProviderPath
foreach ($packageDirectory in @($older, $newer)) {
    docker --context desktop-linux image load --input (Join-Path $packageDirectory "fitness-log-image-$architecture.tar.gz")
    if ($LASTEXITCODE -ne 0) { throw "Image load failed for $packageDirectory." }
}
Set-Location -LiteralPath (Join-Path $newer 'source') -ErrorAction Stop
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tools\verify-windows-compose.ps1 `
    -ImageOverride (Join-Path $newer "compose.$architecture.yaml") `
    -UpgradeFromSource (Join-Path $older 'source') `
    -UpgradeFromImageOverride (Join-Path $older "compose.$architecture.yaml")
```

The verifier checks the loaded image identity against each archive, starts the older image with synthetic records, recreates the container with the newer image and keeps the original test volume and URL. It then restores a backup to a second volume and verifies the journal, routines, preferences, and health readings and receipt. The upgrade keeps the health device key active. An independent restore requires a new key. Both package images remain loaded after cleanup. [Prebuilt upgrades](#install-or-update-from-powershell)

Add `-UpgradeFrom` to a source-mode run to verify a two-image upgrade and restore on the same local engine. This mode requires Git for Windows and Python 3.12 or later on `PATH`. Use a fresh checkout with both commits already present. Choose a trusted release tag or commit ID that is a strict ancestor of `HEAD` and supports Quick Workouts and owner preferences. For example, `3597f89` can serve as the baseline for its descendants in the development checkout. The one-root public bundle starts at the packaged commit.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tools\verify-windows-compose.ps1 -UpgradeFrom 3597f89
```

The upgrade check builds both images from their own Git archives, seeds and upgrades an isolated volume, then restores its backup into a second installation. The command reports success only after both checks pass when `-UpgradeFrom` is supplied. Open a release instance from the Windows host to check the desktop UI as well. [Installation instructions](../README.md#start-with-docker-compose) · [Upgrade checks](operations.md#upgrade)
