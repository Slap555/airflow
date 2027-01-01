param(
    [switch]$DryRun,
    [switch]$EnableInput,
    [switch]$Visual,
    [switch]$Launch
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$models = Join-Path $env:LOCALAPPDATA 'Airflow\models'

if ($Visual -and -not $Launch) {
    throw 'Use -Visual together with -Launch.'
}

if ($DryRun) {
    Write-Output 'PLAN: cargo test/build native, wire and transport; npm build; cargo test/build Tauri; stage --verify'
    Write-Output "PLAN: desktop-input=$([bool]$EnableInput); launch=$([bool]$Launch); visual=$([bool]$Visual)"
    Write-Output 'PLAN: use existing local models; no model download or credentials in the script'
    return
}

function Invoke-Checked([string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable failed (exit $LASTEXITCODE)." }
}

Push-Location $root
try {
    $branch = (& git branch --show-current).Trim()
    if ($LASTEXITCODE -ne 0 -or $branch -ne 'feat/windows-actions') {
        throw 'Run from a feat/windows-actions checkout.'
    }
    if (-not (Test-Path -LiteralPath $models -PathType Container)) {
        throw 'Local models are missing from %LOCALAPPDATA%\Airflow\models.'
    }
    if ($Visual -and (-not $env:MODAL_KEY -or -not $env:MODAL_SECRET)) {
        throw 'Set MODAL_KEY and MODAL_SECRET in the private process environment first.'
    }

    $nativeManifest = 'clients/windows/native/Cargo.toml'
    $nativeArguments = @('test', '--locked', '--manifest-path', $nativeManifest)
    if ($EnableInput) { $nativeArguments += @('--features', 'desktop-input') }
    Invoke-Checked 'cargo' $nativeArguments
    $nativeArguments[0] = 'build'
    Invoke-Checked 'cargo' $nativeArguments
    Invoke-Checked 'cargo' @('test', '--locked', '--manifest-path', 'clients/windows/wire/Cargo.toml')
    Invoke-Checked 'cargo' @('test', '--locked', '--manifest-path', 'clients/windows/transport/Cargo.toml')
    Invoke-Checked 'npm' @('ci', '--prefix', 'clients/windows/app')
    Invoke-Checked 'npm' @('run', 'build', '--prefix', 'clients/windows/app')
    Invoke-Checked 'cargo' @('test', '--locked', '--manifest-path', 'clients/windows/app/src-tauri/Cargo.toml')
    Invoke-Checked 'cargo' @('build', '--locked', '--manifest-path', 'clients/windows/app/src-tauri/Cargo.toml')

    $managed = (& uv python find --managed-python --system --no-project --no-python-downloads 3.12).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $managed) { throw 'uv-managed Python 3.12 is unavailable.' }
    $managed = (& python.exe -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))' $managed).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $managed) { throw 'Could not resolve the managed interpreter.' }
    $native = (Resolve-Path 'clients/windows/native/target/debug/airflow_native.dll').Path
    $payload = Join-Path $root ('dist/windows-agent-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    Invoke-Checked 'python.exe' @('-m', 'tools.packaging.windows.stage', '--python', $managed,
                                  '--native', $native, '--out', $payload, '--verify')
    Write-Output "Verified payload: $payload"
    Write-Output 'Manual checks: Actions/Dictation, two continuous turns, Stop/double Escape, Calculator launch, UIA/visual preview.'
    if (-not $Launch) { return }

    $executable = (Resolve-Path 'clients/windows/app/src-tauri/target/debug/airflow-windows.exe').Path
    $names = @('AIRFLOW_WINDOWS_PAYLOAD', 'AIRFLOW_MODELS', 'AIRFLOW_CLOUD', 'AIRFLOW_MODELS_OFFLINE',
               'HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'AIRFLOW_ENABLE_SENDINPUT', 'AIRFLOW_UI_TARS_ENABLED')
    $previous = @{}
    foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
    try {
        $env:AIRFLOW_WINDOWS_PAYLOAD = $payload
        $env:AIRFLOW_MODELS = $models
        $env:AIRFLOW_CLOUD = if ($Visual) { 'on' } else { 'off' }
        $env:AIRFLOW_MODELS_OFFLINE = '1'
        $env:HF_HUB_OFFLINE = '1'
        $env:TRANSFORMERS_OFFLINE = '1'
        $env:AIRFLOW_ENABLE_SENDINPUT = if ($EnableInput) { '1' } else { '0' }
        $env:AIRFLOW_UI_TARS_ENABLED = if ($Visual) { '1' } else { '0' }
        Write-Output 'Launching Airflow. Cloud consent and desktop input remain explicit in the application.'
        Invoke-Checked $executable @()
    } finally {
        foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
    }
} finally {
    Pop-Location
}
