#!/bin/bash
# Only on disposable GitHub-hosted runners.
set -euo pipefail
[[ ! -e /var/lib/bch-mining-stack ]]
pkg=(./dist/*.deb)
for round in 1 2; do
    apt-get install -y --reinstall "${pkg[0]}"
    systemctl is-active --quiet bch-mining-core
    systemctl is-active --quiet bch-mining-web
    curl -fsS --retry 10 --retry-connrefused --retry-delay 1 http://127.0.0.1:8001/admin/api/v1/setup/status
    curl -fsS --retry 10 --retry-connrefused --retry-delay 1 http://127.0.0.1:8000/healthz
    bch-mining-stack status
    ! runuser -u bch-mining-web -- test -r /var/lib/bch-mining-stack/core/core.db
    ! runuser -u nobody -- test -r /var/lib/bch-mining-stack/shared/control.key
    systemctl restart bch-mining-web
    systemctl is-active --quiet bch-mining-core
done
apt-get remove -y bitcoincash-mining-stack
test -e /var/lib/bch-mining-stack/web/web.db
dpkg --purge bitcoincash-mining-stack
test ! -e /var/lib/bch-mining-stack
