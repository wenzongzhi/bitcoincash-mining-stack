param([Parameter(Mandatory)][ValidateSet('Prepare','Install','Remove','Purge')][string]$Action,[switch]$Lan)
$ErrorActionPreference = 'Stop'
$root = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'BCH Mining Stack'
$cli = Join-Path $PSScriptRoot 'bch-mining-stack.exe'
$sc = "$env:SystemRoot\System32\sc.exe"
$names = 'BCHMiningCore','BCHMiningWeb'
function Invoke-Checked([string]$Tool, [string[]]$Arguments) {
    & $Tool @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed to run $Tool" }
}
function Assert-SafeDirectory([string]$Folder) {
    if ((Get-Item -LiteralPath $Folder -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected reparse point' }
}
function Set-ProductAccess([string]$Folder,[string[]]$Rights) {
    if (-not (Test-Path -LiteralPath $Folder)) { New-Item -ItemType Directory -Path $Folder | Out-Null }
    Assert-SafeDirectory $Folder
    $acl = New-Object System.Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true,$false)
    foreach ($entry in (@('S-1-5-18|FullControl','S-1-5-32-544|FullControl') + $Rights)) {
        $account,$access = $entry.Split('|')
        if ($account.StartsWith('S-')) { $sid=[Security.Principal.SecurityIdentifier]::new($account) }
        else { $sid=([Security.Principal.NTAccount]::new($account)).Translate([Security.Principal.SecurityIdentifier]) }
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,$access,'ContainerInherit,ObjectInherit','None','Allow'))
    }
    Set-Acl -LiteralPath $Folder -AclObject $acl
}
if (Test-Path -LiteralPath $root) { Assert-SafeDirectory $root }
if ($Action -eq 'Purge') {
    if ([IO.Path]::GetFullPath($root) -ne (Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'BCH Mining Stack')) { throw 'Path mismatch' }
    if (Test-Path -LiteralPath $root) {
        Get-ChildItem -Force -Recurse -LiteralPath $root | ForEach-Object { Assert-SafeDirectory $_.FullName }
        Remove-Item -LiteralPath $root -Recurse -Force
    }
    exit 0
}
if ($Action -ne 'Install') {
    foreach ($name in $names) {
        $svc=Get-Service -Name $name -ErrorAction SilentlyContinue
        if ($svc) {
            Stop-Service -Name $name
            $svc.WaitForStatus('Stopped',[TimeSpan]::FromSeconds(55))
            if ($Action -eq 'Remove') { Invoke-Checked $sc @('delete',$name) }
        }
    }
    if ($Action -eq 'Prepare' -and (Test-Path -LiteralPath "$root\core\core.db")) {
        Invoke-Checked $cli @('backup','--out',"$root\backup-$([guid]::NewGuid())")
    }
    if ($Action -eq 'Remove') {
        Get-NetFirewallRule -Name 'BCHMiningStack-LAN' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    }
    exit 0
}
foreach ($name in $names) {
    $wrapper=Join-Path $PSScriptRoot "$name.exe"
    if (-not (Get-Service -Name $name -ErrorAction SilentlyContinue)) {
        Invoke-Checked $sc @('create',$name,'binPath=',('\"' + $wrapper + '\"'),'obj=',"NT SERVICE\$name",'start=','auto')
    }
    Invoke-Checked $sc @('sidtype',$name,'unrestricted')
    Invoke-Checked $sc @('failure',$name,'reset=','86400','actions=','restart/5000')
    $actual = Get-CimInstance Win32_Service -Filter "Name='$name'"
    if ($actual.StartName -ne "NT SERVICE\$name" -or $actual.PathName.Trim('"') -ne $wrapper) { throw 'Invalid service registration' }
}
$core = 'NT SERVICE\BCHMiningCore|Modify'
$web = 'NT SERVICE\BCHMiningWeb|Modify'
$read = 'NT SERVICE\BCHMiningCore|ReadAndExecute','NT SERVICE\BCHMiningWeb|ReadAndExecute'
Set-ProductAccess $root $read
Set-ProductAccess "$root\shared" $read
Set-ProductAccess "$root\core" @($core)
Set-ProductAccess "$root\web" @($web)
Set-ProductAccess "$root\runtime" @($core,$read[1])
Set-ProductAccess "$root\logs" $read
Set-ProductAccess "$root\logs\core" @($core)
Set-ProductAccess "$root\logs\web" @($web)
Invoke-Checked $cli @('initialize')
foreach ($name in $names) { Start-Service $name }
for ($i=0;$i -lt 30;$i++) {
    & $cli status
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 1
}
if ($LASTEXITCODE -ne 0) { throw 'Check service logs' }
if ($Lan -and -not (Get-NetFirewallRule -Name 'BCHMiningStack-LAN' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name 'BCHMiningStack-LAN' -DisplayName 'BCH Mining Stack LAN' -Direction Inbound -Profile Private -RemoteAddress LocalSubnet -Protocol TCP -LocalPort 3333,8000 -Action Allow -Program $cli
}
