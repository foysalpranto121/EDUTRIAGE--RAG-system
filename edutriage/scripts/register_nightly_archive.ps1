<#
.SYNOPSIS
  Register the nightly research archive (database backup + experiment CSVs) with Task Scheduler.

.DESCRIPTION
  Creates or replaces the task "EduTriage nightly archive", which runs scripts\nightly_archive.cmd
  every day as the current user. The laptop must be on and the user logged in (it is during
  overnight experiments); a run missed while it was off starts as soon as it is back.
  The log is edutriage\data\backups\nightly.log.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File edutriage\scripts\register_nightly_archive.ps1
  powershell -ExecutionPolicy Bypass -File edutriage\scripts\register_nightly_archive.ps1 -At 03:00
  powershell -ExecutionPolicy Bypass -File edutriage\scripts\register_nightly_archive.ps1 -Remove
#>
param(
    [string]$At = "02:30",
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$taskName = "EduTriage nightly archive"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Output "Removed the task '$taskName'."
    return
}

$script = Join-Path $PSScriptRoot "nightly_archive.cmd"
if (-not (Test-Path $script)) { throw "Missing $script" }

# Run the .cmd directly: no cmd.exe /c quoting, so any folder name works.
$action = New-ScheduledTaskAction -Execute $script -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force `
    -Description "EduTriage: pg_dump backup and per-experiment CSV archive (implementation plan, Phase 9)." | Out-Null

Write-Output "Registered '$taskName': daily at $At -> $script"
Write-Output "Log: $(Join-Path (Split-Path -Parent $PSScriptRoot) 'data\backups\nightly.log')"
