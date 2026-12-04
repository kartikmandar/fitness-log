[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [string] $PackageDirectory,
    [ValidateSet('arm64', 'amd64')]
    [string] $Architecture
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

function Set-ProcessEnvironmentValue([string] $Name, $Value) {
    # Native programs distinguish an absent variable from one set to an empty string.
    if ($null -eq $Value) {
        Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue
    } else {
        [Environment]::SetEnvironmentVariable($Name, $Value, 'Process')
    }
}

function ConvertTo-ExtendedPath([string] $Path) {
    # Windows extended paths must be absolute, with backslashes and no dot segments.
    $absolute = [IO.Path]::GetFullPath($Path)
    if ($absolute.StartsWith('\\?\')) { return $absolute }
    if ($absolute.StartsWith('\\')) { return '\\?\UNC\' + $absolute.Substring(2) }
    return '\\?\' + $absolute
}

function ConvertFrom-ExtendedPath([string] $Path) {
    # Git for Windows applies core.longpaths to its own Windows paths.
    if ($Path.StartsWith('\\?\UNC\', [StringComparison]::OrdinalIgnoreCase)) { return '\\' + $Path.Substring(8) }
    return $Path.Substring(4)
}

function Test-ReleasePath([string] $Path) {
    return [IO.File]::Exists($Path) -or [IO.Directory]::Exists($Path)
}

function Get-ReleaseFile([string] $Directory, [string] $File) {
    $path = [IO.Path]::Combine($Directory, $File)
    if (-not [IO.File]::Exists($path)) { throw "Missing release artifact: $File" }
    if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) {
        throw "Unexpected link for release artifact: $File"
    }
    return $path
}

function Get-ReleaseDigest([string] $Path) {
    $algorithm = [Security.Cryptography.SHA256]::Create()
    $inputFile = $null
    try {
        $inputFile = [IO.File]::OpenRead($Path)
        return [BitConverter]::ToString($algorithm.ComputeHash($inputFile)).Replace('-', '')
    } finally {
        if ($inputFile) { $inputFile.Dispose() }
        $algorithm.Dispose()
    }
}

function Remove-ReleaseScratch([string] $Root) {
    # Git marks pack files read-only. Clear that flag inside the owned tree without traversing links.
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($Root)
    while ($pending.Count) {
        foreach ($path in [IO.Directory]::EnumerateFileSystemEntries($pending.Pop())) {
            $attributes = [IO.File]::GetAttributes($path)
            if ($attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
            if ($attributes -band [IO.FileAttributes]::ReadOnly) {
                [IO.File]::SetAttributes($path, $attributes -bxor [IO.FileAttributes]::ReadOnly)
            }
            if ($attributes -band [IO.FileAttributes]::Directory) { $pending.Push($path) }
        }
    }
    [IO.Directory]::Delete($Root, $true)
}

function Test-ReleaseImageGroup([string] $Directory, [hashtable] $Checksums, [string[]] $Files, [string] $Label) {
    $present = @($Files | Where-Object {
        $Checksums.ContainsKey($_) -or (Test-ReleasePath ([IO.Path]::Combine($Directory, $_)))
    })
    if ($present.Count -eq 0) { return $false }
    foreach ($file in $Files) {
        if (-not $Checksums.ContainsKey($file)) { throw "Incomplete $Label package. Missing checksum for $file." }
    }
    return $true
}

function Get-ReleaseSelection {
    param([string] $Directory, [hashtable] $Checksums, [string[]] $SourceFiles,
          [hashtable] $ImageGroups, [hashtable] $BridgeGroups, [hashtable] $AppSboms, [hashtable] $BridgeSboms,
          [string] $SelectedArchitecture)

    $targets = if ($SelectedArchitecture) { @($SelectedArchitecture) } else { @('arm64', 'amd64') }
    $architectures = @()
    $bridgeArchitectures = @()
    $selectedFiles = @($SourceFiles)
    foreach ($arch in $targets) {
        $hasApp = Test-ReleaseImageGroup $Directory $Checksums $ImageGroups[$arch] $arch
        if ($SelectedArchitecture -and -not $hasApp) { throw "The release has no app image group for $arch." }
        if ($hasApp) {
            $architectures += $arch
            $selectedFiles += $ImageGroups[$arch]
        }
        $hasBridge = Test-ReleaseImageGroup $Directory $Checksums $BridgeGroups[$arch] "$arch MCP bridge"
        if ($hasBridge) {
            if (-not $hasApp) { throw "The $arch MCP bridge requires the app image for the same architecture." }
            $bridgeArchitectures += $arch
            $selectedFiles += $BridgeGroups[$arch]
        }
        foreach ($sbom in @($AppSboms[$arch], $BridgeSboms[$arch])) {
            if ($Checksums.ContainsKey($sbom) -or (Test-ReleasePath ([IO.Path]::Combine($Directory, $sbom)))) {
                $hasImage = if ($sbom -ceq $AppSboms[$arch]) { $hasApp } else { $hasBridge }
                if (-not $hasImage -or -not $Checksums.ContainsKey($sbom)) {
                    throw "CycloneDX inventory requires a matching image and checksum: $sbom"
                }
                $selectedFiles += $sbom
            }
        }
    }
    [pscustomobject] @{
        Architectures = $architectures
        BridgeArchitectures = $bridgeArchitectures
        Files = if ($SelectedArchitecture) { $selectedFiles } else { @($Checksums.Keys) }
    }
}

function Assert-ComposeImageOverride([string] $Path, [string] $Service, [string] $Tag, [string] $Platform) {
    $expected = "services:`n  $($Service):`n    build: !reset null`n    image: $Tag`n    platform: $Platform`n    pull_policy: never`n"
    if ([IO.File]::ReadAllText($Path) -cne $expected) {
        throw "Compose override does not select the expected $Platform release image for $Service."
    }
}

$existingPackage = $PSBoundParameters.ContainsKey('PackageDirectory')
$selectedArchitecture = if ($Architecture) { $Architecture.ToLowerInvariant() } else { '' }
if ($selectedArchitecture -and -not $existingPackage) { throw 'Use -Architecture with -PackageDirectory.' }
$python = Get-Command -Name python, python3, py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $python) { throw 'Install Python 3.11 or later to verify the source package.' }
$pythonArgs = @()
if ($python.Name -eq 'py.exe') { $pythonArgs += '-3' }

$repo = Split-Path -Parent $PSScriptRoot

$sourceFiles = @('fitness-log-source.tar.gz', 'fitness-log-public.bundle')
$imageGroups = @{}
$bridgeGroups = @{}
$appSboms = @{}
$bridgeSboms = @{}
foreach ($arch in @('arm64', 'amd64')) {
    $imageGroups[$arch] = @("fitness-log-image-$arch.tar.gz", "compose.$arch.yaml",
                                   "debian-packages.$arch.json")
    $bridgeGroups[$arch] = @("fitness-log-mcp-image-$arch.tar.gz", "compose.mcp.$arch.yaml",
                                     "mcp-packages.$arch.json")
    $appSboms[$arch] = "fitness-log-sbom.$arch.cdx.json"
    $bridgeSboms[$arch] = "fitness-log-mcp-sbom.$arch.cdx.json"
}
$allowedFiles = $sourceFiles
if ($existingPackage) {
    $provider = $null
    $drive = $null
    $package = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PackageDirectory, [ref] $provider, [ref] $drive)
    if ($provider.Name -ne 'FileSystem') { throw 'Pass an existing release directory to PackageDirectory.' }
    $packageRoot = ConvertTo-ExtendedPath $package
    if (-not [IO.Directory]::Exists($packageRoot)) {
        throw 'Pass an existing release directory to PackageDirectory.'
    }
    foreach ($group in $imageGroups.Values) { $allowedFiles += $group }
    foreach ($group in $bridgeGroups.Values) { $allowedFiles += $group }
    foreach ($sbom in $appSboms.Values) { $allowedFiles += $sbom }
    foreach ($sbom in $bridgeSboms.Values) { $allowedFiles += $sbom }
}
$scratch = [IO.Path]::Combine([IO.Path]::GetTempPath(), "Fitness Log package $([guid]::NewGuid().ToString('N'))")
$scratchRoot = ConvertTo-ExtendedPath $scratch
$destination = [IO.Path]::Combine($scratchRoot, 'Release candidates')
$extracted = [IO.Path]::Combine($scratch, 'Extracted source')
$extractedRoot = ConvertTo-ExtendedPath $extracted
$checkout = [IO.Path]::Combine($scratch, 'Public checkout')
$gitScratchRoot = $null
$tarCommand = if ($env:SystemRoot) {
    Join-Path $env:SystemRoot 'System32/tar.exe'
} else {
    (Get-Command tar -CommandType Application | Select-Object -First 1).Source
}

[IO.Directory]::CreateDirectory($scratchRoot) | Out-Null
try {
    [IO.Directory]::CreateDirectory($extractedRoot) | Out-Null
    if (-not $existingPackage) {
        [IO.Directory]::CreateDirectory($destination) | Out-Null
        & $python.Source @pythonArgs (Join-Path $repo 'tools/prepare_public_release.py') (ConvertFrom-ExtendedPath $destination) --ref HEAD
        if ($LASTEXITCODE -ne 0) { throw 'Audited source package creation failed.' }

        $candidates = [IO.Directory]::GetDirectories($destination)
        if ($candidates.Count -ne 1) { throw 'Expected exactly one completed release package.' }
        $packageRoot = $candidates[0]
    }

    $checksums = @{}
    $manifestPath = Get-ReleaseFile $packageRoot 'SHA256SUMS'
    foreach ($line in [IO.File]::ReadAllLines($manifestPath, [Text.Encoding]::ASCII)) {
        $entry = [regex]::Match($line, '\A([a-f0-9]{64})  ([a-z0-9.-]+)\z')
        if (-not $entry.Success -or $entry.Groups[2].Value -cnotin $allowedFiles) {
            throw 'Unexpected release package checksum entry.'
        }
        $file = $entry.Groups[2].Value
        if ($checksums.ContainsKey($file)) { throw "Duplicate checksum for $file." }
        $checksums[$file] = $entry.Groups[1].Value
    }

    foreach ($file in $sourceFiles) {
        if (-not $checksums.ContainsKey($file)) { throw "Missing checksum for $file." }
    }
    $architectures = @()
    $bridgeArchitectures = @()
    $checkedFiles = $checksums.Keys
    if ($existingPackage) {
        $selection = Get-ReleaseSelection -Directory $packageRoot -Checksums $checksums -SourceFiles $sourceFiles `
            -ImageGroups $imageGroups -BridgeGroups $bridgeGroups -AppSboms $appSboms -BridgeSboms $bridgeSboms `
            -SelectedArchitecture $selectedArchitecture
        $architectures = $selection.Architectures
        $bridgeArchitectures = $selection.BridgeArchitectures
        $checkedFiles = $selection.Files
    }

    foreach ($file in $checkedFiles) {
        $digest = Get-ReleaseDigest (Get-ReleaseFile $packageRoot $file)
        if ($digest -ine $checksums[$file]) { throw "Checksum mismatch for $file." }
    }

    $archive = Get-ReleaseFile $packageRoot 'fitness-log-source.tar.gz'
    # CreateProcessW requires a short child working directory. Python can extract to a literal extended path.
    $extractInPython = $extracted.Length -gt 257
    if ($existingPackage -or $extractInPython) {
        # Inspect the supplied archive before extraction using only the trusted checkout's code.
        $preflight = @'
import sys
import tarfile

if len(sys.argv) > 3 and not hasattr(tarfile, 'data_filter'):
    raise SystemExit('Long Windows package paths require Python with tarfile.data_filter. Use Python 3.12 or later, or a patched Python 3.11.')

sys.path.insert(0, sys.argv[1])
from audit_release import source_inventory
from prepare_public_release import verify_portable_paths

with tarfile.open(sys.argv[2]) as archive:
    verify_portable_paths(archive)
    source_inventory(archive)
    if len(sys.argv) > 3:
        # Archives use POSIX separators. The extended Windows namespace requires backslashes.
        for member in archive.getmembers():
            member.name = member.name.replace('/', chr(92))
        archive.extractall(sys.argv[3], filter='data')
'@
        $preflightArgs = @((Join-Path $repo 'tools'), $archive)
        if ($extractInPython) { $preflightArgs += $extractedRoot }
        & $python.Source @pythonArgs -I -c $preflight @preflightArgs
        if ($LASTEXITCODE -ne 0) { throw 'Source archive preflight or extraction failed.' }
    }
    if (-not $extractInPython) {
        # Keep Windows tar arguments ASCII. Open the literal archive and extraction directory with .NET.
        $tarStart = [Diagnostics.ProcessStartInfo]::new($tarCommand, '-xf -')
        $tarStart.WorkingDirectory = $extracted
        $tarStart.UseShellExecute = $false
        $tarStart.RedirectStandardInput = $true
        $archiveStream = [IO.File]::OpenRead($archive)
        try {
            $extract = [Diagnostics.Process]::Start($tarStart)
            try {
                try {
                    $archiveStream.CopyTo($extract.StandardInput.BaseStream)
                } finally {
                    $extract.StandardInput.Close()
                    $extract.WaitForExit()
                }
                if ($extract.ExitCode -ne 0) { throw 'Source archive extraction failed.' }
            } finally {
                $extract.Dispose()
            }
        } finally {
            $archiveStream.Dispose()
        }
    }
    # Git bounds GIT_DIR to PATH_MAX - 40 UTF-8 bytes even with core.longpaths.
    # Keep the original long extraction tree and audit this independent checkout in user-local scratch.
    $gitMetadataPathLimit = 220
    if ([Text.Encoding]::UTF8.GetByteCount("$checkout\.git") -gt $gitMetadataPathLimit) {
        $localAppData = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
        $gitScratch = [IO.Path]::Combine($localAppData, "Fitness Log Git $([guid]::NewGuid().ToString('N'))")
        $checkout = [IO.Path]::Combine($gitScratch, 'Public checkout')
        if (-not $localAppData -or [Text.Encoding]::UTF8.GetByteCount("$checkout\.git") -gt $gitMetadataPathLimit) {
            throw 'Git for Windows needs a shorter local metadata path. Its Local AppData scratch path is too long.'
        }
        $gitScratchRoot = ConvertTo-ExtendedPath $gitScratch
        [IO.Directory]::CreateDirectory($gitScratchRoot) | Out-Null
    }
    $checkoutRoot = ConvertTo-ExtendedPath $checkout
    # An inherited Git worktree can redirect checkout outside the temporary directory.
    $gitSettings = @{
        GIT_CONFIG_NOSYSTEM = '1'
        GIT_CONFIG_GLOBAL = '/dev/null'
        GIT_CONFIG_COUNT = '1'
        GIT_CONFIG_KEY_0 = 'core.longpaths'
        GIT_CONFIG_VALUE_0 = 'true'
        GIT_ATTR_NOSYSTEM = '1'
        GIT_NO_LAZY_FETCH = '1'
        GIT_TERMINAL_PROMPT = '0'
    }
    foreach ($entry in Get-ChildItem Env:) {
        if ($entry.Name -like 'GIT_*' -and -not $gitSettings.ContainsKey($entry.Name)) {
            $gitSettings[$entry.Name] = $null
        }
    }
    $previous = @{}
    try {
        foreach ($name in $gitSettings.Keys) {
            $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
            Set-ProcessEnvironmentValue $name ($gitSettings[$name])
        }

        $gitArgs = @('--no-replace-objects', '-c', 'protocol.allow=never', '-c', 'protocol.file.allow=always')
        $bundle = ConvertFrom-ExtendedPath (Get-ReleaseFile $packageRoot 'fitness-log-public.bundle')
        & git @gitArgs -c core.autocrlf=false clone --template= -- $bundle $checkout
        if ($LASTEXITCODE -ne 0) { throw 'Public bundle checkout failed.' }
        $count = (& git @gitArgs -C $checkout rev-list --all --count | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or $count -ne '1') { throw 'Expected a single public root commit.' }
        if ($architectures.Count) {
            $publicRevision = (& git @gitArgs -C $checkout rev-parse --verify HEAD | Out-String).Trim()
            if ($LASTEXITCODE -ne 0 -or $publicRevision -cnotmatch '\A(?:[a-f0-9]{40}|[a-f0-9]{64})\z') {
                throw 'Could not identify the public Git bundle HEAD.'
            }
        }

        & $python.Source @pythonArgs (Join-Path $repo 'tools/audit_release.py') $archive --public-repo $checkout --extracted-source $extractedRoot
        if ($LASTEXITCODE -ne 0) { throw 'The extracted source or public Git tree did not match the reviewed archive.' }
    } finally {
        foreach ($name in $previous.Keys) {
            Set-ProcessEnvironmentValue $name ($previous[$name])
        }
    }
    foreach ($file in @('compose.yaml', 'Dockerfile', 'app\portable.py', 'app\data\catalog.json')) {
        $sourceHash = Get-ReleaseDigest ([IO.Path]::Combine($extractedRoot, $file))
        $checkoutHash = Get-ReleaseDigest ([IO.Path]::Combine($checkoutRoot, $file))
        if ($sourceHash -cne $checkoutHash) { throw "Extracted file differs from Git checkout at $file." }
    }
    $imageMetadata = @'
import sys
sys.path.insert(0, sys.argv[1])
from compose_upgrade import image_archive_ids

image_archive_ids(*sys.argv[2:])
'@
    $requireSbom = [IO.File]::Exists([IO.Path]::Combine($extractedRoot, 'tools\release_sbom.py'))
    foreach ($arch in $architectures) {
        $image = Get-ReleaseFile $packageRoot "fitness-log-image-$arch.tar.gz"
        $inventoryPath = Get-ReleaseFile $packageRoot "debian-packages.$arch.json"
        $inventory = [IO.File]::ReadAllText($inventoryPath, [Text.Encoding]::ASCII) | ConvertFrom-Json
        if ($inventory.platform -cne "linux/$arch") {
            throw "Debian inventory does not identify a linux/$arch release image."
        }
        if ($inventory.revision -cne $publicRevision) {
            throw "Image inventory revision for linux/$arch does not match the public Git bundle HEAD."
        }
        $tag = "fitness-log-local:$($publicRevision.Substring(0, 12))-$arch"
        Assert-ComposeImageOverride (Get-ReleaseFile $packageRoot "compose.$arch.yaml") 'app' $tag "linux/$arch"

        & $python.Source @pythonArgs -I -c $imageMetadata (Join-Path $repo 'tests') $image $tag "linux/$arch" $publicRevision
        if ($LASTEXITCODE -ne 0) { throw "Image archive identity failed for linux/$arch." }
        $extraAudit = @()
        $sbom = $appSboms[$arch]
        if ($requireSbom -or $checksums.ContainsKey($sbom)) {
            if (-not $checksums.ContainsKey($sbom)) { throw "Missing release artifact: $sbom" }
            $extraAudit += @('--app-sbom', (Get-ReleaseFile $packageRoot $sbom))
        }
        & $python.Source @pythonArgs (Join-Path $repo 'tools/audit_release.py') $archive --image-tar $image --debian-inventory $inventoryPath @extraAudit
        if ($LASTEXITCODE -ne 0) { throw "Image and Debian inventory audit failed for linux/$arch." }
        Write-Output "Image, Debian inventory and Compose override passed for linux/$arch."
    }
    foreach ($arch in $bridgeArchitectures) {
        $bridgeImage = Get-ReleaseFile $packageRoot "fitness-log-mcp-image-$arch.tar.gz"
        $bridgeInventory = Get-ReleaseFile $packageRoot "mcp-packages.$arch.json"
        $inventory = [IO.File]::ReadAllText($bridgeInventory, [Text.Encoding]::ASCII) | ConvertFrom-Json
        if ($inventory.platform -cne "linux/$arch" -or $inventory.revision -cne $publicRevision) {
            throw "MCP bridge inventory does not identify the linux/$arch image for the public Git bundle HEAD."
        }
        $tag = "fitness-log-mcp-local:$($publicRevision.Substring(0, 12))-$arch"
        Assert-ComposeImageOverride (Get-ReleaseFile $packageRoot "compose.mcp.$arch.yaml") 'mcp' $tag "linux/$arch"

        & $python.Source @pythonArgs -I -c $imageMetadata (Join-Path $repo 'tests') $bridgeImage $tag "linux/$arch" $publicRevision
        if ($LASTEXITCODE -ne 0) { throw "MCP bridge image archive identity failed for linux/$arch." }
        $extraAudit = @()
        $sbom = $bridgeSboms[$arch]
        if ($requireSbom -or $checksums.ContainsKey($sbom)) {
            if (-not $checksums.ContainsKey($sbom)) { throw "Missing release artifact: $sbom" }
            $extraAudit += @('--mcp-sbom', (Get-ReleaseFile $packageRoot $sbom))
        }
        & $python.Source @pythonArgs (Join-Path $repo 'tools/audit_release.py') $archive --mcp-image-tar $bridgeImage --mcp-inventory $bridgeInventory @extraAudit
        if ($LASTEXITCODE -ne 0) { throw "MCP bridge image and inventory audit failed for linux/$arch." }
        Write-Output "MCP bridge image, inventory and Compose override passed for linux/$arch."
    }

    Write-Output 'Source checksums, archive extraction and clean bundle checkout passed.'
} finally {
    try {
        if ($gitScratchRoot -and [IO.Directory]::Exists($gitScratchRoot)) { Remove-ReleaseScratch $gitScratchRoot }
    } finally {
        Remove-ReleaseScratch $scratchRoot
    }
}
