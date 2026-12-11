param(
    [string]$TaskName = "SmartFileOrganizer",
    [string]$SourceFolder = "$env:USERPROFILE\Downloads",
    [string]$Time = "21:00",
    [switch]$DryRun,
    [switch]$Unregister
)

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$OrganizerScript = Join-Path $ScriptDir "organizer.py"
$LogFile = Join-Path $ScriptDir "organizer.log"
$PythonExe = (Get-Command python -ErrorAction Stop).Source

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task '$TaskName' (if it existed)."
    exit 0
}

$Arguments = "`"$OrganizerScript`" --source `"$SourceFolder`" --log-file `"$LogFile`""
if ($DryRun) {
    $Arguments += " --dry-run"
}

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument $Arguments
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Automatically organizes files in $SourceFolder using Smart File Organizer." `
    -Force | Out-Null

Write-Host "Scheduled task '$TaskName' registered to run daily at $Time for '$SourceFolder'."
