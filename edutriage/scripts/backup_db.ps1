<#
.SYNOPSIS
  Back up the EduTriage PostgreSQL database with pg_dump (custom format) and keep the newest dumps.

.DESCRIPTION
  Reads the connection settings (DB_*, PG_BIN) from edutriage\backend\.env and writes
  edutriage\data\backups\<DB_NAME>_<timestamp>.dump. Run it nightly with Task Scheduler and
  by hand before every major experiment run (plan section 7.7).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File edutriage\scripts\backup_db.ps1
#>
param(
    [int]$Keep = 7
)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot  # edutriage\
$envFile = Join-Path $root "backend\.env"
if (-not (Test-Path $envFile)) {
    throw "Missing $envFile. Copy backend\.env.example to backend\.env first."
}

$config = @{}
foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
        $config[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
    }
}
function Setting($name, $default) { if ($config[$name]) { $config[$name] } else { $default } }

$dbName = Setting "DB_NAME" "EduTriage"
$dbHost = Setting "DB_HOST" "localhost"
$dbPort = Setting "DB_PORT" "5432"
$dbUser = Setting "DB_USER" "postgres"
$pgDump = if ($config["PG_BIN"]) { Join-Path $config["PG_BIN"] "pg_dump.exe" } else { "pg_dump.exe" }

$backupDir = Join-Path $root "data\backups"
New-Item -ItemType Directory -Force $backupDir | Out-Null
$target = Join-Path $backupDir ("{0}_{1}.dump" -f $dbName, (Get-Date -Format "yyyyMMdd_HHmmss"))

$env:PGPASSWORD = $config["DB_PASSWORD"]
try {
    & $pgDump --format=custom --no-owner --host $dbHost --port $dbPort --username $dbUser --file $target $dbName
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed with exit code $LASTEXITCODE" }
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

$size = [math]::Round((Get-Item $target).Length / 1KB)
Write-Output "Backup written: $target ($size KB)"

Get-ChildItem $backupDir -Filter ("{0}_*.dump" -f $dbName) |
    Sort-Object LastWriteTime -Descending |
    Select-Object -Skip $Keep |
    ForEach-Object { Remove-Item $_.FullName; Write-Output "Removed old backup: $($_.Name)" }
