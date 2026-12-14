param(
    [string]$Out = "output/calendar",
    [int]$Port = 8765
)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
$previousPythonPath = $env:PYTHONPATH
$previousKey = $env:MAI_API_KEY
try {
    $env:PYTHONPATH = Join-Path $PSScriptRoot "src"
    if (-not $env:MAI_API_KEY) {
        $secureKey = Read-Host "MAI API key" -AsSecureString
        $env:MAI_API_KEY = [System.Net.NetworkCredential]::new("", $secureKey).Password
    }
    python -X utf8 -m factor_analysis.portfolio_assistant --out $Out --port $Port --ca-file certs/russian-trusted.pem
    if ($LASTEXITCODE -ne 0) { throw "Assistant exited with code $LASTEXITCODE" }
}
finally {
    $env:MAI_API_KEY = $previousKey
    $env:PYTHONPATH = $previousPythonPath
    Pop-Location
}
