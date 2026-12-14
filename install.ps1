<#
.SYNOPSIS
  Установка saby-tools на Windows. Повторный запуск безопасен.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -Cursor          # прописать серверы в %USERPROFILE%\.cursor\mcp.json
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -NonInteractive
#>
param([switch]$Cursor, [switch]$NonInteractive)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
function Step($t) { Write-Host "`n== $t" -ForegroundColor Cyan }

Step "uv (запуск Python-частей без системного Python)"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
uv --version
uv python install 3.13 | Out-Null

Step "Node.js (для mcp-remote: Jenkins, tensor-search и sabyverter)"
if (Get-Command npx -ErrorAction SilentlyContinue) { node --version }
else { Write-Host "Node.js не найден: winget install OpenJS.NodeJS.LTS" -ForegroundColor Yellow }

Step "Каталог bin в PATH пользователя"
$bin = Join-Path $Root "bin"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (($userPath -split ";") -notcontains $bin) {
    [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(";") + ";" + $bin), "User")
    Write-Host "Добавлено: $bin (откройте новый терминал)"
} else { Write-Host "Уже в PATH: $bin" }
$env:Path = "$bin;$env:Path"
$st = Join-Path $bin "saby-tools.cmd"

Step "Настройки разработчика (логины, пароли, токены — только у вас локально)"
if ($NonInteractive) { & $st show } else { & $st init }

Step "Корпоративный CA Тензора (нужен Node.js; Python берёт CA из хранилища Windows)"
$ca = Join-Path $env:APPDATA "saby-tools\corp-ca.pem"
if (Test-Path $ca) { Write-Host "уже есть" } else {
    & $st ca-fetch
    if ($LASTEXITCODE -ne 0) { Write-Host "не скачан (нужен VPN). Позже: saby-tools ca-fetch" }
}

Step "Навыки для ИИ-агента (%USERPROFILE%\.cursor\skills: правила качества кода, git, wasaby-cli)"
uv run --no-project --python 3.13 python (Join-Path $Root "tools\install_skills.py")
if ($LASTEXITCODE -ne 0) { Write-Host "Навыки не установлены — см. сообщение выше." -ForegroundColor Yellow }

Step "Конфиг MCP-клиента"
if ($Cursor) { & $st mcp-config --client cursor --write }
else { Write-Host "Посмотреть: saby-tools mcp-config   Записать в Cursor: saby-tools mcp-config --client cursor --write" }

Step "Проверка"
& $st doctor
