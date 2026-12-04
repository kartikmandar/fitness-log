# Run in Windows PowerShell with Docker Desktop started in Linux container mode.
# From a local Git checkout:
# powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\tools\verify-windows-compose.ps1
[CmdletBinding(DefaultParameterSetName = 'Source', PositionalBinding = $false)]
param(
    [Parameter(ParameterSetName = 'Source')]
    [ValidatePattern('\A[A-Za-z0-9][A-Za-z0-9._/-]*\z')]
    [string] $UpgradeFrom,

    [Parameter(Mandatory = $true, ParameterSetName = 'Prebuilt')]
    [ValidateNotNullOrEmpty()]
    [string] $ImageOverride,

    [Parameter(ParameterSetName = 'Prebuilt')]
    [ValidateNotNullOrEmpty()]
    [string] $McpImageOverride,

    [Parameter(ParameterSetName = 'Prebuilt')]
    [ValidateNotNullOrEmpty()]
    [string] $UpgradeFromSource,

    [Parameter(ParameterSetName = 'Prebuilt')]
    [ValidateNotNullOrEmpty()]
    [string] $UpgradeFromImageOverride
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'Run this check from Windows PowerShell on the Windows host.'
}

function Set-ProcessEnvironmentValue([string] $Name, $Value) {
    # Native programs distinguish an absent variable from one set to an empty string.
    if ($null -eq $Value) {
        Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue
    } else {
        [Environment]::SetEnvironmentVariable($Name, $Value, 'Process')
    }
}

function Find-Application([string] $Name) {
    Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
}

$runSourceUpgrade = $PSBoundParameters.ContainsKey('UpgradeFrom')
$runPrebuilt = $PSCmdlet.ParameterSetName -eq 'Prebuilt'
$runMcp = $PSBoundParameters.ContainsKey('McpImageOverride')
$hasOlderSource = $PSBoundParameters.ContainsKey('UpgradeFromSource')
$hasOlderImage = $PSBoundParameters.ContainsKey('UpgradeFromImageOverride')
if ($hasOlderSource -ne $hasOlderImage) {
    throw 'Pass UpgradeFromSource and UpgradeFromImageOverride together for the prebuilt upgrade check.'
}
$runPrebuiltUpgrade = $hasOlderSource -and $hasOlderImage
$runUpgrade = $runSourceUpgrade -or $runPrebuiltUpgrade

$docker = Find-Application 'docker.exe'
if (-not $docker) {
    throw 'Docker Desktop CLI was not found. Start Docker Desktop in Linux container mode and make docker.exe available on PATH.'
}

$context = 'desktop-linux'
$endpoint = (& $docker.Source context inspect $context --format '{{.Endpoints.docker.Host}}' | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $endpoint -notin @(
    'npipe:////./pipe/dockerDesktopLinuxEngine', 'npipe:////./pipe/docker_engine'
)) {
    throw 'Docker Desktop needs a desktop-linux context that points to a local Windows named pipe.'
}

$repo = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repo 'compose.yaml'
$smokeTest = Join-Path $repo 'tests\compose_smoke.py'
$requiredFiles = @($composeFile, $smokeTest)
if ($runPrebuilt) {
    $overridePath = (Resolve-Path -LiteralPath $ImageOverride).ProviderPath
    if (-not (Test-Path -LiteralPath $overridePath -PathType Leaf)) {
        throw 'Choose the generated Compose override file from the reviewed image package.'
    }
}
if ($runMcp) {
    $mcpOverridePath = (Resolve-Path -LiteralPath $McpImageOverride).ProviderPath
    if (-not (Test-Path -LiteralPath $mcpOverridePath -PathType Leaf)) {
        throw 'Choose the generated MCP Compose override from the same package as the app override.'
    }
    $mcpTest = Join-Path $repo 'tests\compose_mcp.py'
    $requiredFiles += $mcpTest
}
if ($runUpgrade) {
    $upgradeTest = Join-Path $repo 'tests\compose_upgrade.py'
    $requiredFiles += $upgradeTest
}
if ($runSourceUpgrade) {
    $git = Find-Application 'git.exe'
    if (-not $git) { throw 'Install Git for Windows and make git.exe available on PATH for the upgrade check.' }
}
if ($runPrebuiltUpgrade) {
    $olderSource = (Resolve-Path -LiteralPath $UpgradeFromSource).ProviderPath
    $olderOverride = (Resolve-Path -LiteralPath $UpgradeFromImageOverride).ProviderPath
    if (-not (Test-Path -LiteralPath (Join-Path $olderSource 'compose.yaml') -PathType Leaf) -or
        -not (Test-Path -LiteralPath $olderOverride -PathType Leaf) -or $olderOverride -eq $overridePath) {
        throw 'Use an extracted older release directory and a different generated image override.'
    }
}
foreach ($required in $requiredFiles) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw 'Run this script from a complete Fitness Log source checkout.'
    }
}

$localGitArgs = @('--no-replace-objects', '-c', 'protocol.allow=never', '-C', $repo)
function Resolve-LocalCommit([string] $Ref) {
    $commit = (& $git.Source @localGitArgs rev-parse --verify --end-of-options "${Ref}^{commit}" | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $commit -cnotmatch '\A(?:[a-f0-9]{40}|[a-f0-9]{64})\z') {
        throw "The Git ref '$Ref' must resolve to one commit in the local checkout."
    }
    return $commit
}

# Keep both checks on the verified Desktop engine and pin the smoke Compose file.
# Restore the calling session's process environment, even if a check fails.
$settings = @{
    DOCKER_CONTEXT = $context
    DOCKER_HOST = $null
    DOCKER_TLS_VERIFY = $null
    DOCKER_CERT_PATH = $null
    DOCKER_DEFAULT_PLATFORM = $null
    COMPOSE_FILE = $composeFile
    COMPOSE_PATH_SEPARATOR = $null
    COMPOSE_PROFILES = $null
    COMPOSE_ENV_FILES = $null
    COMPOSE_DISABLE_ENV_FILE = '1'
    FITNESSLOG_HEALTH_TOKEN_FILE = $null
}
if (-not $runPrebuilt) { $settings.BUILDX_BUILDER = $context }
if ($runSourceUpgrade) {
    # Git hooks can export paths that override the explicitly selected checkout.
    foreach ($entry in Get-ChildItem Env:) {
        if ($entry.Name -like 'GIT_*') { $settings[$entry.Name] = $null }
    }
    $settings.GIT_CONFIG_NOSYSTEM = '1'
    $settings.GIT_CONFIG_GLOBAL = '/dev/null'
    $settings.GIT_ATTR_NOSYSTEM = '1'
    $settings.GIT_NO_LAZY_FETCH = '1'
    $settings.GIT_TERMINAL_PROMPT = '0'
}
$previous = @{}
try {
    foreach ($name in $settings.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        Set-ProcessEnvironmentValue $name ($settings[$name])
    }

    if ($runSourceUpgrade) {
        $baseline = Resolve-LocalCommit $UpgradeFrom
        $current = Resolve-LocalCommit 'HEAD'
        & $git.Source @localGitArgs merge-base --is-ancestor $baseline $current
        if ($LASTEXITCODE -ne 0 -or $baseline -eq $current) {
            throw 'Choose an upgrade baseline strictly older than HEAD and on its Git history.'
        }
    }

    $engine = (& $docker.Source info --format '{{.OSType}}|{{.Architecture}}|{{.OperatingSystem}}' | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $engine -notmatch '^linux\|([^|]+)\|Docker Desktop$') {
        throw 'Could not reach Docker Desktop running local Linux containers.'
    }
    $engineArchitecture = $Matches[1]
    $hostArchitecture = [Environment]::GetEnvironmentVariable('PROCESSOR_ARCHITEW6432', 'Process')
    if (-not $hostArchitecture) {
        $hostArchitecture = $env:PROCESSOR_ARCHITECTURE
    }
    if ((($hostArchitecture -ne 'AMD64') -or ($engineArchitecture -notmatch '^(amd64|x86_64)$')) -and
        (($hostArchitecture -ne 'ARM64') -or ($engineArchitecture -notmatch '^(arm64|aarch64)$'))) {
        throw "Docker Engine architecture $engineArchitecture does not match Windows architecture $hostArchitecture."
    }

    $nativePlatform = if ($hostArchitecture -eq 'ARM64') { 'linux/arm64' } else { 'linux/amd64' }
    if (-not $runPrebuilt) {
        $builder = (& $docker.Source buildx inspect $context | Out-String)
        if ($LASTEXITCODE -ne 0 -or $builder -notmatch '(?m)^Driver:\s+docker\s*$') {
            throw 'Docker Desktop needs its local desktop-linux builder with the docker driver.'
        }
    }

    & $docker.Source compose version
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose is unavailable.' }
    if (-not $runPrebuilt) {
        & $docker.Source compose config --quiet
        if ($LASTEXITCODE -ne 0) { throw 'The Fitness Log Compose configuration could not be loaded.' }
    }
    Write-Output "Windows $hostArchitecture, local Docker Desktop Linux Engine $engineArchitecture"

    $python = Find-Application 'py.exe'
    $pythonArgs = @('-3')
    if (-not $python) {
        $python = Find-Application 'python.exe'
        $pythonArgs = @()
    }
    if (-not $python) { throw 'Install Python 3 for Windows to run the Compose smoke test.' }
    if ($runUpgrade) {
        & $python.Source @pythonArgs -I -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'
        if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12 or later for the Compose upgrade check.' }
    }

    if ($runMcp) {
        # Keep the sibling Compose helper imports while ignoring Python environment and user packages.
        $mcpArgs = @($mcpTest, '--app-override', $overridePath, '--mcp-override', $mcpOverridePath,
                     '--require-image-platform', $nativePlatform)
        & $python.Source @pythonArgs -E -s -B @mcpArgs
        if ($LASTEXITCODE -ne 0) { throw 'The Fitness Log prebuilt MCP Compose smoke test failed.' }
    }

    $smokeArgs = @($smokeTest)
    if ($runPrebuilt) {
        $smokeArgs += @('--image-override', $overridePath, '--require-image-platform', $nativePlatform)
    }
    # Keep the sibling package audit helper available without Python environment or user packages.
    & $python.Source @pythonArgs -E -s -B @smokeArgs
    if ($LASTEXITCODE -ne 0) { throw 'The Fitness Log Compose smoke test failed.' }
    if ($runUpgrade) {
        # The upgrade must use the source Compose file for each release.
        Set-ProcessEnvironmentValue 'COMPOSE_FILE' $null
        # Keep the sibling compose_smoke import available while ignoring Python environment and user packages.
        $upgradeArgs = @($upgradeTest, '--platform', $nativePlatform)
        if ($runPrebuiltUpgrade) {
            $upgradeArgs += @('--older-source', $olderSource, '--older-image-override', $olderOverride,
                              '--newer-image-override', $overridePath, '--with-health')
        } else {
            $upgradeArgs += @($baseline, $current)
        }
        & $python.Source @pythonArgs -E -s -B @upgradeArgs
        if ($LASTEXITCODE -ne 0) { throw 'The Fitness Log Compose upgrade and restore failed.' }
    }
    Write-Output 'Windows-local Fitness Log Compose verification passed.'
} finally {
    foreach ($name in $previous.Keys) {
        Set-ProcessEnvironmentValue $name ($previous[$name])
    }
}
