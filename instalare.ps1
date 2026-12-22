# Instalare eSurvey Dosare pe Windows (serverul BLADE, alături de Server Manager și eSurvey AI Hub)
# Rulează din PowerShell deschis ca Administrator, din dosarul aplicației (recomandat C:\eSurveyDosare):
#   powershell -ExecutionPolicy Bypass -File .\instalare.ps1
# Portul aplicației e deschis doar pentru rețeaua locală (LocalSubnet). Nu-l redirecționa din router: accesul din internet se activează din Server Manager.

param(
    [string]$PermiteDeLa = "LocalSubnet",
    [int]$Port = 8700,
    [string]$Python = "",     # calea către python.exe (instalarea din Server Manager); altfel îl caută în PATH
    [string]$Admin = ""       # primul administrator, fără întrebări (parola în variabila DOSARE_ADMIN_PASSWORD)
)
$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"; $env:PYTHONUTF8 = "1"   # mesajele cu diacritice/✔ nu mai cad când ieșirea e redirecționată
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir

$esteAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $esteAdmin) { Write-Host "Rulează scriptul din PowerShell deschis ca Administrator." -ForegroundColor Red; exit 1 }

# 1. Python (același ca pentru Server Manager)
$py = $null
if ($Python) {
    if (-not (Test-Path $Python)) { Write-Host "Nu există $Python" -ForegroundColor Red; exit 1 }
    $py = "`"$Python`""
}
if (-not $py) { foreach ($c in @("py -3", "python")) {
    try { $v = & cmd /c "$c --version" 2>$null; if ($v -match "Python 3\.(1[0-9])") { $py = $c; break } } catch {}
} }
if (-not $py) {
    if ($Admin) { Write-Host "Nu am găsit Python 3.10+." -ForegroundColor Red; exit 1 }
    Write-Host "Nu am găsit Python 3.10+. Îl instalez cu winget..." -ForegroundColor Yellow
    winget install -e --id Python.Python.3.12 --scope machine --accept-package-agreements --accept-source-agreements
    Write-Host "Python a fost instalat. Închide PowerShell, deschide-l din nou ca Administrator și rulează din nou scriptul." -ForegroundColor Yellow
    exit 0
}
Write-Host "✔ Python: $py"

# 2. Mediu virtual + pachete
if (-not (Test-Path ".venv")) { if ($Python) { & $Python -m venv .venv } else { cmd /c "$py -m venv .venv" } }
if (-not (Test-Path ".venv\Scripts\python.exe")) { Write-Host "Mediul Python (.venv) nu a putut fi creat." -ForegroundColor Red; exit 1 }
$vpy = Join-Path $dir ".venv\Scripts\python.exe"
# Aplicația rulează sub LOCAL SERVICE: Python-ul de bază trebuie să fie instalat pentru toți utilizatorii
$pyHome = ((Get-Content ".venv\pyvenv.cfg") | Where-Object { $_ -like "home*" }) -replace "^home\s*=\s*", ""
if ($pyHome -like "C:\Users\*") {
    Write-Host "Python e instalat doar pentru contul tău ($pyHome); serviciul aplicației nu-l poate folosi." -ForegroundColor Red
    Write-Host "Instalează-l pentru toți utilizatorii: winget install -e --id Python.Python.3.12 --scope machine" -ForegroundColor Yellow
    Write-Host "apoi șterge dosarul .venv și rulează din nou scriptul." -ForegroundColor Yellow
    exit 1
}
& $vpy -m pip install --upgrade pip -q
# versiuni fixe, verificate după hash (requirements.lock)
& $vpy -m pip install --require-hashes --only-binary ":all:" -r requirements.lock -q
if ($LASTEXITCODE -ne 0) { Write-Host "Instalarea pachetelor Python a eșuat." -ForegroundColor Red; exit 1 }
Write-Host "✔ Pachete instalate"

# 3. Certificatul firmei: dacă eSurvey AI Hub e deja instalat, folosim același CA intern, ca pe calculatoarele din birou
#    să nu trebuiască instalat încă un certificat. Se copiază o singură dată, înainte de prima pornire.
$data = Join-Path $dir "data"
New-Item -ItemType Directory -Force -Path $data | Out-Null
if (-not (Test-Path (Join-Path $data "ca.key"))) {
    foreach ($h in @("C:\eSurveyAIHub\data", "D:\eSurveyAIHub\data")) {
        if ((Test-Path (Join-Path $h "ca.key")) -and (Test-Path (Join-Path $h "ca.crt"))) {
            Copy-Item (Join-Path $h "ca.key"), (Join-Path $h "ca.crt") $data
            Write-Host "✔ Certificatul firmei preluat de la eSurvey AI Hub ($h)"
            break
        }
    }
}

# 4. Primul administrator, certificat (la reinstalare păstrează conturile existente)
if ($Admin) { & $vpy configurare.py --admin $Admin } else { & $vpy configurare.py --fara-cont }
if ($LASTEXITCODE -ne 0) { exit 1 }

# 5. Port în config
$cfgPath = Join-Path $dir "data\config.json"
$cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
$cfg.port = $Port
$cfg | ConvertTo-Json -Depth 5 | Set-Content $cfgPath -Encoding UTF8

# 6. Drepturi Windows
#    Codul: doar Administratorii și SYSTEM îl pot modifica; serviciul (LOCAL SERVICE) doar îl citește.
#    Fără asta, dosarul moștenește din C:\ dreptul „Modify” pentru orice cont Windows de pe server.
#    Datele (dosarele, parole, 2FA, cheia CA-ului): serviciul le modifică; în rest doar SYSTEM și Administratorii.
icacls $dir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-19:(OI)(CI)RX" /C /Q | Out-Null
icacls "$dir\*" /reset /T /C /Q | Out-Null
icacls $data /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-19:(OI)(CI)M" /C /Q | Out-Null
icacls "$data\*" /reset /T /C /Q 2>$null | Out-Null
Write-Host "✔ Drepturi: codul doar citibil de serviciu, datele doar pentru serviciu și Administratori"

# 7. Firewall: doar rețeaua locală
Remove-NetFirewallRule -Name "eSurveyDosare" -ErrorAction SilentlyContinue
New-NetFirewallRule -Name "eSurveyDosare" -DisplayName "eSurvey Dosare" -Direction Inbound -Action Allow `
    -Protocol TCP -LocalPort $Port -RemoteAddress ($PermiteDeLa -split ",") -Profile Any | Out-Null
Write-Host "✔ Firewall: portul $Port deschis pentru: $PermiteDeLa"

# 8. Pornire automată la boot, sub contul LOCAL SERVICE (drepturi reduse, nu SYSTEM), cu repornire dacă se oprește
$action = New-ScheduledTaskAction -Execute $vpy -Argument "-m app.main" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = "PT60S"     # după Server Manager
$principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\LOCAL SERVICE" -LogonType ServiceAccount -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName "eSurveyDosare" -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Stop-ScheduledTask -TaskName "eSurveyDosare" -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName "eSurveyDosare"
Write-Host "✔ Aplicația pornește automat la boot și a fost pornită acum"

$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -like "192.168.*" -or $_.IPAddress -like "10.*" } | Select-Object -First 1).IPAddress
$name = (Get-Content $cfgPath -Raw | ConvertFrom-Json).name
Write-Host ""
Write-Host "Datele din pagina veche Dosare OCPI se importă din aplicație: Administrare -> Import date."
Write-Host "Gata! Deschide în browser:  https://${name}:$Port   (sau https://${ip}:$Port)" -ForegroundColor Green
Write-Host "Pentru numele ${name}: în ClouDNS, înregistrare A  '$($name.Split('.')[0])'  ->  $ip"
Write-Host "Pe fiecare calculator din birou instalează o dată certificatul firmei (dacă nu e deja instalat pentru AI Hub): https://${ip}:$Port/ca.crt"
Write-Host "  (deschizi fișierul -> Install Certificate -> Local Machine -> Trusted Root Certification Authorities)"
