[CmdletBinding()]
param([string] $Checker = (Join-Path $PSScriptRoot 'check-windows-release-package.ps1'))

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

# Exercise the exact selection and artifact checks without requiring Windows tar, Git, or Docker.
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Checker, [ref] $tokens, [ref] $parseErrors)
if ($parseErrors.Count) { throw 'The Windows package checker did not parse.' }
foreach ($name in @('Test-ReleasePath', 'Get-ReleaseFile', 'Get-ReleaseDigest', 'Test-ReleaseImageGroup', 'Get-ReleaseSelection')) {
    $definition = $ast.Find({ param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name
    }, $true)
    if (-not $definition) { throw "Missing release function: $name" }
    . ([ScriptBlock]::Create($definition.Extent.Text))
}

function Expect-Error([scriptblock] $Action, [string] $Expected) {
    try { & $Action | Out-Null }
    catch {
        if ($_.Exception.Message -like $Expected) { return }
        throw
    }
    throw "Expected failure matching '$Expected'."
}

$sourceFiles = @('fitness-log-source.tar.gz', 'fitness-log-public.bundle')
$imageGroups = @{}
$bridgeGroups = @{}
$appSboms = @{}
$bridgeSboms = @{}
foreach ($arch in @('arm64', 'amd64')) {
    $imageGroups[$arch] = @("fitness-log-image-$arch.tar.gz", "compose.$arch.yaml", "debian-packages.$arch.json")
    $bridgeGroups[$arch] = @("fitness-log-mcp-image-$arch.tar.gz", "compose.mcp.$arch.yaml", "mcp-packages.$arch.json")
    $appSboms[$arch] = "fitness-log-sbom.$arch.cdx.json"
    $bridgeSboms[$arch] = "fitness-log-mcp-sbom.$arch.cdx.json"
}

function Select-Fixture([string] $Architecture, [hashtable] $Checksums = $manifest) {
    Get-ReleaseSelection -Directory $scratch -Checksums $Checksums -SourceFiles $sourceFiles `
        -ImageGroups $imageGroups -BridgeGroups $bridgeGroups -AppSboms $appSboms -BridgeSboms $bridgeSboms `
        -SelectedArchitecture $Architecture
}

function Check-FixtureHashes($Selection, [hashtable] $Checksums = $manifest) {
    foreach ($file in $Selection.Files) {
        if ((Get-ReleaseDigest (Get-ReleaseFile $scratch $file)) -ine $Checksums[$file]) { throw "Checksum mismatch for $file." }
    }
}

$scratch = [IO.Path]::Combine([IO.Path]::GetTempPath(), "Fitness Log test selection $([guid]::NewGuid().ToString('N'))")
[void] [IO.Directory]::CreateDirectory($scratch)
try {
    $manifest = @{}
    $neutralAndArm = $sourceFiles + $imageGroups['arm64'] + $bridgeGroups['arm64'] + @($appSboms['arm64'], $bridgeSboms['arm64'])
    $amd = $imageGroups['amd64'] + $bridgeGroups['amd64'] + @($appSboms['amd64'], $bridgeSboms['amd64'])
    foreach ($file in $neutralAndArm + $amd) {
        $data = [Text.Encoding]::ASCII.GetBytes("synthetic $file")
        $algorithm = [Security.Cryptography.SHA256]::Create()
        try { $manifest[$file] = [BitConverter]::ToString($algorithm.ComputeHash($data)).Replace('-', '') }
        finally { $algorithm.Dispose() }
        if ($file -cin $neutralAndArm) { [IO.File]::WriteAllBytes((Join-Path $scratch $file), $data) }
    }

    $selected = Select-Fixture 'arm64'
    if ((@($selected.Architectures) -join ',') -cne 'arm64' -or (@($selected.BridgeArchitectures) -join ',') -cne 'arm64' `
            -or @($selected.Files).Count -ne 10) { throw 'The checker selected an incorrect list of artifacts.' }
    Check-FixtureHashes $selected
    $wrongDigest = $manifest.Clone()
    $wrongDigest['fitness-log-sbom.arm64.cdx.json'] = $manifest['fitness-log-sbom.amd64.cdx.json']
    Expect-Error { Check-FixtureHashes (Select-Fixture 'arm64' $wrongDigest) $wrongDigest } '*Checksum mismatch for fitness-log-sbom.arm64.cdx.json.'
    $entire = Select-Fixture ''
    if (@($entire.Files).Count -ne 18 -or @($entire.Architectures).Count -ne 2 -or @($entire.BridgeArchitectures).Count -ne 2) {
        throw 'Default verification must still cover every declared artifact.'
    }
    Expect-Error { Check-FixtureHashes $entire } '*Missing release artifact: *amd64*'

    Remove-Item -LiteralPath (Join-Path $scratch 'fitness-log-mcp-image-arm64.tar.gz')
    Expect-Error { Check-FixtureHashes (Select-Fixture 'arm64') } '*Missing release artifact: fitness-log-mcp-image-arm64.tar.gz'
    Remove-Item -LiteralPath (Join-Path $scratch 'fitness-log-public.bundle')
    Expect-Error { Check-FixtureHashes (Select-Fixture 'arm64') } '*Missing release artifact: fitness-log-public.bundle'

    $partial = $manifest.Clone()
    $partial.Remove('mcp-packages.arm64.json')
    Expect-Error { Select-Fixture 'arm64' $partial } '*Incomplete arm64 MCP bridge package. Missing checksum for mcp-packages.arm64.json.'
    $appOnly = $manifest.Clone()
    foreach ($file in $bridgeGroups['arm64'] + @($bridgeSboms['arm64'])) {
        $appOnly.Remove($file)
        $path = Join-Path $scratch $file
        if ([IO.File]::Exists($path)) { Remove-Item -LiteralPath $path }
    }
    $selectedApp = Select-Fixture 'arm64' $appOnly
    if (@($selectedApp.Files).Count -ne 6 -or @($selectedApp.BridgeArchitectures).Count) {
        throw 'A release with only the selected app group must remain valid.'
    }
    $withoutArm = $manifest.Clone()
    foreach ($file in $neutralAndArm) {
        if ($file -cin $sourceFiles) { continue }
        $withoutArm.Remove($file)
        $path = Join-Path $scratch $file
        if ([IO.File]::Exists($path)) { Remove-Item -LiteralPath $path }
    }
    Expect-Error { Select-Fixture 'arm64' $withoutArm } '*The release has no app image group for arm64.'
    Expect-Error { & $Checker -Architecture arm64 } '*Use -Architecture with -PackageDirectory.'
    Write-Output 'Windows release selections passed.'
} finally {
    Remove-Item -LiteralPath $scratch -Force -Recurse
}
