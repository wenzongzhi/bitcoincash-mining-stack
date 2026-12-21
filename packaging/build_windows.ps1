$ErrorActionPreference='Stop'
Set-Location -LiteralPath (Split-Path $PSScriptRoot)
if ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or -not [Environment]::Is64BitProcess) { throw 'Windows x64 only' }
# The installer uses Windows PowerShell 5.1 even when the build uses pwsh.
& "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PSScriptRoot\test_service_args.ps1"
if ($LASTEXITCODE -ne 0) { throw 'Service registration regression' }
function Invoke-PythonBuild {
    & python @args
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
}
function Get-BuildDependency([string]$Url,[string]$File,[string]$Digest) {
    if (-not (Test-Path -LiteralPath $File)) { Invoke-WebRequest -Uri $Url -OutFile $File }
    if ((Get-FileHash -LiteralPath $File).Hash -ne $Digest) { throw 'Dependency checksum mismatch' }
}
Invoke-PythonBuild scripts/core.py
$env:PYTHONPATH="$PWD\src;$PWD\.work\core"
Invoke-PythonBuild -m pip install --require-hashes --only-binary=:all: -r requirements.lock
Invoke-PythonBuild -m pip check
Invoke-PythonBuild -m unittest discover -s .work/core/test
Invoke-PythonBuild -m pytest -q
Get-BuildDependency 'https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe' .work/WinSW-x64.exe '05B82D46AD331CC16BDC00DE5C6332C1EF818DF8CEEFCD49C726553209B3A0DA'
Get-BuildDependency 'https://api.nuget.org/v3-flatcontainer/tools.innosetup/6.4.3/tools.innosetup.6.4.3.nupkg' .work/inno.zip '9D67A2B1155CA5BC825475CEB907AA357C5FEB42E474CFD5347EDDEEF5AD92A5'
Expand-Archive .work/inno.zip .work/inno -Force
if ((Get-AuthenticodeSignature .work/inno/tools/ISCC.exe).Status -ne 'Valid') { throw 'Invalid compiler signature' }
$version=Invoke-PythonBuild scripts/artifacts.py version
Invoke-PythonBuild -m PyInstaller --noconfirm packaging/stack.spec
$cli='dist/bch-mining-stack/bch-mining-stack.exe'
if ((& $cli --version) -ne $version) { throw 'Version mismatch' }
& $cli --help
if ($LASTEXITCODE -ne 0) { throw 'CLI failure' }
& $cli self-test
if ($LASTEXITCODE -ne 0) { throw 'Frozen smoke failure' }
Invoke-PythonBuild scripts/artifacts.py notices
& .work/inno/tools/ISCC.exe /Q "/DProductVersion=$version" packaging/windows/installer.iss
if ($LASTEXITCODE -ne 0) { throw 'Installer build failure' }
Invoke-PythonBuild scripts/artifacts.py "dist/bitcoincash-mining-stack_$($version)_windows_x64.exe"
