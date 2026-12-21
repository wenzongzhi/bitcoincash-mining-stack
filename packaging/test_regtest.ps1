$ErrorActionPreference='Stop'
$release='https://github.com/bitcoin-cash-node/bitcoin-cash-node/releases/download/v29.2.0/bitcoin-cash-node-29.2.0-win64.zip'
Invoke-WebRequest $release -OutFile .work/bchn.zip
if ((Get-FileHash .work/bchn.zip).Hash -ne '764ad61419a541148bc501ffd187c619eafea3b2e3f9c3a85e8db9550652b599') { throw 'BCHN SHA256 mismatch' }
Expand-Archive .work/bchn.zip .work/bchn -Force
$env:PYTHONPATH="$PWD/src;$PWD/.work/core;$PWD/.work/core/test"
python tests/regtest.py .work/bchn/bitcoin-cash-node-29.2.0/bin/bitcoind.exe --latency
if ($LASTEXITCODE -ne 0) { throw 'Regtest failed' }
