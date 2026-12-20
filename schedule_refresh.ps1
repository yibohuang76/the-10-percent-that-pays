# Runs refresh.py every day at a set time, as a Windows scheduled task for the current user.
#   .\schedule_refresh.ps1               # create or update the task (daily at 7:00 AM)
#   .\schedule_refresh.ps1 -At "18:30"   # another time
#   .\schedule_refresh.ps1 -Remove       # delete the task
# The task runs only while you are signed in to Windows, needs no admin rights, and catches up after a missed run.
# refresh.py exits early when the data hasn't changed, so a daily run costs nothing on most days.
param([string]$At = "07:00", [switch]$Remove)

$name = "The 10% That Pays - refresh"
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    "Removed scheduled task '$name'."
    return
}
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = (Get-Command python -ErrorAction Stop).Source
$action = New-ScheduledTaskAction -Execute $python -Argument "-I refresh.py" -WorkingDirectory $here
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Rebuilds The 10% That Pays (data, indicators, Claude commentary, Power BI project) when the data changes." -Force | Out-Null
"Scheduled '$name' daily at $At (python: $python)."
