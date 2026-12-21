$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONPATH = "$PSScriptRoot\src;$PSScriptRoot\.work\core"
python -m bch_mining_stack --dev-dir .work/dev initialize
if ($LASTEXITCODE -ne 0) { throw 'Install dependencies and run python scripts/core.py first.' }
foreach ($component in 'core','web') {
    Start-Process -WindowStyle Hidden -FilePath python -ArgumentList '-m','bch_mining_stack','--dev-dir','.work/dev',$component -WorkingDirectory $PSScriptRoot -PassThru
}
Write-Output 'Development only. See README for token generation and shutdown.'
