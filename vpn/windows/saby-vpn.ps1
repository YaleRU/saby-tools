<#
.SYNOPSIS
  VPN Тензора на Windows: проверка доступа к корпоративной сети и запуск штатного клиента.

.DESCRIPTION
  На Windows VPN поднимает штатный клиент (OpenVPN Connect) — там же вводится одноразовый код.
  Этот скрипт ничего не настраивает в системе. Он:
    status   — проверяет DNS и порт 443 у ci-platform.sbis.ru и s.tensor.ru
    connect  — запускает DualVpn (если задан путь DUALVPN_EXE или он лежит рядом),
               иначе OpenVPN Connect, и ждёт, пока корпоративная сеть станет доступна
  Если одновременно нужен другой VPN/прокси (Happ и т.п.), используйте DualVpn
  (репозиторий ea.rodionov1/dual-vpn на git.sbis.ru): он разводит маршруты и DNS двух туннелей.

.EXAMPLE
  saby-vpn status
  saby-vpn connect
#>
param(
    [ValidateSet("status", "connect")]
    [string]$Action = "status",
    [int]$WaitSeconds = 300
)
$ErrorActionPreference = "Stop"
$Hosts = @("ci-platform.sbis.ru", "s.tensor.ru")

function Test-Corp {
    $ok = $true
    foreach ($h in $Hosts) {
        try {
            $ip = (Resolve-DnsName -Name $h -Type A -ErrorAction Stop | Where-Object { $_.IPAddress } | Select-Object -First 1).IPAddress
            $tcp = Test-NetConnection -ComputerName $h -Port 443 -WarningAction SilentlyContinue
            if ($tcp.TcpTestSucceeded) { Write-Host "[OK]   $h -> ${ip}:443" }
            else { Write-Host "[FAIL] $h -> $ip, порт 443 закрыт"; $ok = $false }
        } catch {
            Write-Host "[FAIL] $h не резолвится ($($_.Exception.Message))"; $ok = $false
        }
    }
    return $ok
}

if ($Action -eq "status") {
    if (Test-Corp) { Write-Host "VPN: UP"; exit 0 } else { Write-Host "VPN: DOWN"; exit 1 }
}

if (Test-Corp) { Write-Host "Уже подключено."; exit 0 }
$candidates = @($env:DUALVPN_EXE,
    (Join-Path $env:LOCALAPPDATA "DualVpn\DualVpn.exe"),
    "C:\Program Files\OpenVPN Connect\OpenVPNConnect.exe") | Where-Object { $_ -and (Test-Path $_) }
if (-not $candidates) {
    Write-Host "Не найден ни DualVpn, ни OpenVPN Connect. Установите OpenVPN Connect и импортируйте свой профиль .ovpn."
    exit 2
}
$exe = $candidates[0]
Write-Host "Запускаю $exe. Подключитесь и введите одноразовый код в окне клиента."
Start-Process -FilePath $exe
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 5
    $quiet = $true
    foreach ($h in $Hosts) { try { Resolve-DnsName $h -ErrorAction Stop | Out-Null } catch { $quiet = $false } }
    if ($quiet -and (Test-Corp)) { Write-Host "VPN: UP"; exit 0 }
}
Write-Host "VPN не поднялся за $WaitSeconds с."
exit 1
