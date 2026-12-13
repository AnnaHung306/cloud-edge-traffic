$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Test-Path -LiteralPath '.venv/Scripts/python.exe')) { throw 'Run Start-FlowLab.ps1 once to install the project environment' }
if (!(Test-Path -LiteralPath 'work/research.env')) {
    & './.venv/Scripts/python.exe' -B -c "from pathlib import Path; import secrets; p=Path('work/research.env'); p.parent.mkdir(exist_ok=True); p.write_text(chr(10).join(k+'='+secrets.token_hex(24) for k in ('CLOUD_API_KEY','WORKER_API_KEY','EMERGENCY_SECRET'))+chr(10),encoding='utf-8')"
    if ($LASTEXITCODE -ne 0) { throw 'Research credential creation failed' }
}
foreach ($line in Get-Content -LiteralPath 'work/research.env') {
    $parts=$line.Split('=',2)
    [Environment]::SetEnvironmentVariable($parts[0],$parts[1],'Process')
}
& './.venv/Scripts/python.exe' -B -m deploy.prepare_research_db --database work/services/cloud.db
if ($LASTEXITCODE -ne 0) { throw 'Research database migration failed' }
docker compose --env-file work/research.env -f deploy/compose.research.yaml -p flowlab-cloud-research up -d --build --scale worker=1
if ($LASTEXITCODE -ne 0) { throw 'Local research containers failed to start' }
$env:PLANNING_BACKEND='inline'
& './.venv/Scripts/python.exe' -B -m runtime.app
