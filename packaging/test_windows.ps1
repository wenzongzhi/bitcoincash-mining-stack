# Disposable hosted runner only.
$ErrorActionPreference='Stop'
$package=(Get-Item dist/*.exe).FullName
$data=Join-Path $env:ProgramData 'BCH Mining Stack'
if (Test-Path -LiteralPath $data) { throw 'Expected clean runner' }
$app=Join-Path $env:ProgramFiles 'BCH Mining Stack'
function Invoke-SetupSmoke([string]$File) {
    $process=Start-Process -FilePath $File -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw 'Installer failed' }
}
foreach ($round in 1,2) {
    Invoke-SetupSmoke $package
    if (-not (Test-Path -LiteralPath "$app\unins000.exe")) { throw 'Missing uninstaller' }
    & "$app\bch-mining-stack.exe" status
    if ($LASTEXITCODE -ne 0) { throw 'Service failure' }
    Invoke-RestMethod http://127.0.0.1:8000/healthz
    Invoke-RestMethod http://127.0.0.1:8001/admin/api/v1/setup/status
    foreach ($name in 'BCHMiningCore','BCHMiningWeb') {
        $svc=Get-CimInstance Win32_Service -Filter "Name='$name'"
        if ($svc.State -ne 'Running' -or $svc.StartName -ne "NT SERVICE\$name") { throw 'Service identity failure' }
        if ($svc.PathName -ne ('"' + (Join-Path $app "$name.exe") + '"')) { throw 'Incorrect service path quoting' }
    }
    if (-not (Get-Acl "$data\shared").AreAccessRulesProtected) { throw 'Unprotected IPC directory' }
    Restart-Service BCHMiningWeb
    if ((Get-Service BCHMiningCore).Status -ne 'Running') { throw 'Core interrupted' }
}
Invoke-SetupSmoke "$app\unins000.exe"
if (-not (Test-Path -LiteralPath "$data\web\web.db")) { throw 'Uninstall destroyed data' }
if (Get-Service -Name BCHMiningCore,BCHMiningWeb -ErrorAction SilentlyContinue) { throw 'Services remain' }
