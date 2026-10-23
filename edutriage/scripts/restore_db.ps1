<#
.SYNOPSIS
  Restore a copy of the EduTriage database (a .dump from backup_db.ps1), for example on a reviewer's laptop.

.DESCRIPTION
  Reads the connection settings (DB_*, PG_BIN) from edutriage\backend\.env, creates the database named
  in DB_NAME (or -Database) and restores the dump into it. If that database already exists it is replaced, but only
  after you type REPLACE: every review saved on this laptop is then lost, so download your reviews file
  first ("Download my reviews") and make sure the researcher has imported it. -Force skips the question.
  Close the EduTriage windows (backend and worker) before restoring.

  The dump must come from the same PostgreSQL major version or an older one (the team uses 18).
  See docs\two-laptop-review.md.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File edutriage\scripts\restore_db.ps1 -Dump "$HOME\Downloads\EduTriage_20261023_120000.dump"
#>
param(
    [Parameter(Mandatory = $true)][string]$Dump,
    [string]$Database,
    [switch]$Force
)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot  # edutriage\
$envFile = Join-Path $root "backend\.env"
if (-not (Test-Path $envFile)) {
    throw "Missing $envFile. Copy backend\.env.example to backend\.env first."
}
if (-not (Test-Path $Dump)) {
    throw "No dump file at $Dump"
}

$config = @{}
foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
        $config[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
    }
}
function Setting($name, $default) { if ($config[$name]) { $config[$name] } else { $default } }
function Tool($name) { if ($config["PG_BIN"]) { Join-Path $config["PG_BIN"] "$name.exe" } else { "$name.exe" } }

$dbName = if ($Database) { $Database } else { Setting "DB_NAME" "EduTriage" }
$connection = @("--host", (Setting "DB_HOST" "localhost"), "--port", (Setting "DB_PORT" "5432"), "--username", (Setting "DB_USER" "postgres"))

$env:PGPASSWORD = $config["DB_PASSWORD"]
try {
    # createdb writes to stderr when the database exists; keep that from stopping the script.
    $ErrorActionPreference = "Continue"
    $created = & (Tool "createdb") @connection --encoding=UTF8 --template=template0 $dbName 2>&1 | Out-String
    $createdCode = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($createdCode -ne 0) {
        if ($created -notmatch "already exists") { throw "createdb failed: $created" }
        if (-not $Force) {
            Write-Warning "Database '$dbName' already exists. Replacing it deletes every review saved on this laptop."
            $answer = Read-Host "Has the researcher imported your newest reviews file? Type REPLACE to continue"
            if ($answer -cne "REPLACE") {
                Write-Output "Nothing was changed."
                exit 1
            }
        }
        & (Tool "dropdb") @connection --if-exists $dbName
        if ($LASTEXITCODE -ne 0) { throw "dropdb failed. Close the EduTriage backend and worker windows, then try again." }
        & (Tool "createdb") @connection --encoding=UTF8 --template=template0 $dbName
        if ($LASTEXITCODE -ne 0) { throw "createdb failed with exit code $LASTEXITCODE" }
    }
    & (Tool "pg_restore") @connection --no-owner --no-privileges --dbname $dbName $Dump
    if ($LASTEXITCODE -ne 0) { throw "pg_restore failed with exit code $LASTEXITCODE" }
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

Write-Output "Restored $Dump into database '$dbName'."
Write-Output "Next: double-click scripts\start_dev.cmd and log in with your own reviewer account."
