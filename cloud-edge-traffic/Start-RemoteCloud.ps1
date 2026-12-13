param([string]$EnvironmentFile = 'work/remote-cloud.env')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
foreach ($line in Get-Content -LiteralPath $EnvironmentFile) {
    if ($line -match '^([A-Z_]+)=(.*)$') { [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process') }
}
if (!$env:CLOUD_URL -or !$env:CLOUD_API_KEY) { throw 'CLOUD_URL and CLOUD_API_KEY are required' }
& './.venv/Scripts/python.exe' -B -m runtime.app --cloud-url $env:CLOUD_URL
