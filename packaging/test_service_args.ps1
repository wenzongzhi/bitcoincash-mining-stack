# Run without elevation under Windows PowerShell 5.1. No SCM writes.
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$file = Join-Path $PSScriptRoot 'windows\services.ps1'
$tree = [System.Management.Automation.Language.Parser]::ParseFile($file,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw $errors[0] }
$definition = $tree.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Register-MiningService'
}, $true)
if (-not $definition) { throw 'Missing service registration' }
. ([scriptblock]::Create($definition.Extent.Text))
function Invoke-CimMethod($ClassName,$MethodName,$Arguments) {
    if ($ClassName -ne 'Win32_Service' -or $MethodName -ne 'Create') { throw 'Unexpected WMI call' }
    if ($Arguments.PathName -cne ('"C:\Program Files\BCH Mining Stack\' + $expected + '.exe"')) { throw 'Path split or unquoted' }
    if ($Arguments.StartName -ne "NT SERVICE\$expected" -or $Arguments.StartMode -ne 'Automatic') { throw 'Service identity or startup mismatch' }
    if ($Arguments.ContainsKey('StartPassword')) { throw 'Unexpected password' }
    $script:calls += 1
    return @{ReturnValue=$code}
}
$calls=0
$code=0
foreach ($expected in 'BCHMiningCore','BCHMiningWeb') {
    Register-MiningService $expected "C:\Program Files\BCH Mining Stack\$expected.exe"
}
$code=5
try {
    Register-MiningService $expected "C:\Program Files\BCH Mining Stack\$expected.exe"
    throw 'Ignored failed registration'
} catch {
    if ($_.Exception.Message -notlike '*returned 5') { throw }
}
if ($calls -ne 3) { throw 'Incomplete test' }
Write-Output "Windows PowerShell $($PSVersionTable.PSVersion) service registration arguments OK"
