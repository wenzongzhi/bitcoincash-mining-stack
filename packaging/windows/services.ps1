param([Parameter(Mandatory)][ValidateSet('Prepare','Install','Remove','Purge')][string]$Action,[switch]$Lan)
$ErrorActionPreference = 'Stop'
$root = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'BCH Mining Stack'
$cli = Join-Path $PSScriptRoot 'bch-mining-stack.exe'
$sc = "$env:SystemRoot\System32\sc.exe"
$names = 'BCHMiningCore','BCHMiningWeb'
trap {
    # An early SCM failure may occur before ProgramData exists.
    $failure = "{0:u} {1} line {2}: {3}" -f (Get-Date),$Action,$_.InvocationInfo.ScriptLineNumber,$_.Exception.Message
    Add-Content -LiteralPath (Join-Path $PSScriptRoot 'service-install.log') -Value $failure -Encoding UTF8
    [Console]::Error.WriteLine($failure)
    exit 1
}
function Invoke-Checked([string]$Tool, [string[]]$Arguments) {
    & $Tool @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Tool $($Arguments[0]) failed, exit $LASTEXITCODE" }
}
function Register-MiningService([string]$Name, [string]$Wrapper) {
    # Pass the quoted path as a single string. Windows PowerShell 5.1 can split
    # sc.exe's binPath into multiple arguments at spaces in Program Files.
    $properties = @{
        Name = $Name
        DisplayName = $Name
        PathName = '"' + $Wrapper + '"'
        StartName = "NT SERVICE\$Name"
        ServiceType = [byte]16
        ErrorControl = [byte]1
        StartMode = 'Automatic'
        DesktopInteract = $false
    }
    $result = Invoke-CimMethod -ClassName Win32_Service -MethodName Create -Arguments $properties
    if ($result.ReturnValue -ne 0) { throw "Win32_Service.Create $Name returned $($result.ReturnValue)" }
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
        Register-MiningService $name $wrapper
    }
    $actual = Get-CimInstance Win32_Service -Filter "Name='$name'"
    if ($actual.StartName -ne "NT SERVICE\$name" -or $actual.PathName -ne ('"' + $wrapper + '"')) { throw "Invalid service registration for $name" }
    Invoke-Checked $sc @('sidtype',$name,'unrestricted')
    Invoke-Checked $sc @('failure',$name,'reset=','86400','actions=','restart/5000')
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
foreach ($name in $names) { Start-Service -Name $name }
for ($i=0;$i -lt 30;$i++) {
    & $cli status
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 1
}
if ($LASTEXITCODE -ne 0) { throw 'Service readiness check failed. Check ProgramData\BCH Mining Stack\logs.' }
if ($Lan -and -not (Get-NetFirewallRule -Name 'BCHMiningStack-LAN' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name 'BCHMiningStack-LAN' -DisplayName 'BCH Mining Stack LAN' -Direction Inbound -Profile Private -RemoteAddress LocalSubnet -Protocol TCP -LocalPort 3333,8000 -Action Allow -Program $cli
}
exit 0
