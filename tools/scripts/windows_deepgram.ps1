$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$configuration = Join-Path $root '.env'
if (-not (Test-Path -LiteralPath $configuration -PathType Leaf)) {
    throw 'Create a local .env with DEEPGRAM_API_KEY before starting cloud voice.'
}
if ($env:AIRFLOW_CLOUD -in @('0', 'false', 'no', 'off')) {
    throw 'Cloud voice is disabled by AIRFLOW_CLOUD.'
}
if (-not $env:AIRFLOW_WINDOWS_PAYLOAD) {
    throw 'Set AIRFLOW_WINDOWS_PAYLOAD to the verified staged runtime first.'
}

$entries = @(Get-Content -LiteralPath $configuration | Where-Object { $_.Trim() })
if ($entries.Count -ne 1 -or $entries[0] -notmatch '^DEEPGRAM_API_KEY=([A-Za-z0-9_-]{20,256})$') {
    throw 'The local .env must contain only DEEPGRAM_API_KEY with a valid key.'
}

$executable = Join-Path $root 'clients\windows\app\src-tauri\target\debug\airflow-windows.exe'
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw 'Build the Windows app before starting cloud voice.'
}

$env:DEEPGRAM_API_KEY = $entries[0].Substring('DEEPGRAM_API_KEY='.Length)
$env:AIRFLOW_VOICE_PROVIDER = 'deepgram'
try {
    & $executable
} finally {
    Remove-Item Env:DEEPGRAM_API_KEY -ErrorAction SilentlyContinue
    Remove-Item Env:AIRFLOW_VOICE_PROVIDER -ErrorAction SilentlyContinue
}
