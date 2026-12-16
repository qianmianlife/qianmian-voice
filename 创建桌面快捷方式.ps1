$root = $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$lnkPath = Join-Path $desktop "千面声匣 QianmianVoice.lnk"
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnkPath)
$sc.TargetPath = "wscript.exe"
$sc.Arguments = "`"$root\launch.vbs`""
$sc.WorkingDirectory = $root
$sc.IconLocation = "$root\assets\voicetypist.ico,0"
$sc.Description = "千面声匣 QianmianVoice - 本地离线 AI 语音输入法（按 Alt 开关录音）"
$sc.Save()
Write-Host "已创建桌面快捷方式：$lnkPath"
