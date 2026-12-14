$ErrorActionPreference = "Stop"

$TaskName = "CarWatcherTelegram"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BotPath = Join-Path $ScriptDir "bot.py"

$PythonCmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    $PythonCmd = Get-Command python.exe -ErrorAction Stop
}
$PythonExe = $PythonCmd.Source

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$BotPath`"" -WorkingDirectory $ScriptDir
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Days 0) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Бот '$TaskName' установлен в автозапуск и уже запущен в фоне!"
Write-Host "Теперь вы можете управлять им командами прямо в Telegram: /check, /price, /pause, /resume, /status"
Write-Host "Остановить и удалить из автозапуска: Stop-ScheduledTask -TaskName '$TaskName'; Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
