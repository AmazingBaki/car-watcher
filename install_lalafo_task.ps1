$ErrorActionPreference = "Stop"

$TaskName = "LalafoWatcherTelegram"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ScriptPath = Join-Path $ScriptDir "car_watcher.py"

$PythonCmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    $PythonCmd = Get-Command python.exe -ErrorAction Stop
}
$PythonExe = $PythonCmd.Source

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$ScriptPath`" --lalafo-only --once" -WorkingDirectory $ScriptDir
$Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 20)
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Тихий мониторинг Lalafo '$TaskName' запущен (каждые 20 минут, без конфликта с Railway)!"
Write-Host "Удалить: Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
