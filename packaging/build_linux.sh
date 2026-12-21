#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
arch=$(dpkg --print-architecture)
case "$arch/$(uname -m)" in amd64/x86_64|arm64/aarch64) ;; *) exit 2;; esac
if [[ $# -gt 0 ]]; then [[ "$1" == --arch && ("$2" == auto || "$2" == "$arch") ]]; fi
[[ $(cut -d. -f1 /etc/debian_version) == 12 ]]
python scripts/core.py
export PYTHONPATH="$PWD/src:$PWD/.work/core"
python -m pip install --require-hashes --only-binary=:all: -r requirements.lock
python -m pip check
python -m unittest discover -s .work/core/test
python -m pytest -q
python -m PyInstaller --noconfirm packaging/stack.spec
app=dist/bch-mining-stack
version=$(python scripts/artifacts.py version)
[[ $("$app/bch-mining-stack" --version) == "$version" ]]
"$app/bch-mining-stack" --help
"$app/bch-mining-stack" self-test
file "$app/bch-mining-stack"
readelf -h "$app/bch-mining-stack" | grep -E 'Advanced Micro Devices X86-64|AArch64'
ldd "$app/bch-mining-stack"
python scripts/artifacts.py notices
pkg=$(mktemp -d)
mkdir -p "$pkg"/{DEBIAN,opt,usr/bin,lib/systemd/system,usr/lib/tmpfiles.d,usr/share/doc/bitcoincash-mining-stack}
cp -a "$app" "$pkg/opt/"
cp dist/THIRD-PARTY-NOTICES.txt "$pkg/usr/share/doc/bitcoincash-mining-stack/copyright"
ln -s /opt/bch-mining-stack/bch-mining-stack "$pkg/usr/bin/bch-mining-stack"
for script in preinst postinst prerm postrm; do
    install -m755 "packaging/debian/$script" "$pkg/DEBIAN/$script"
done
cp packaging/debian/*.service "$pkg/lib/systemd/system/"
echo 'd /run/bch-mining-stack 0750 bch-mining-core bch-mining-ipc -' > "$pkg/usr/lib/tmpfiles.d/bch-mining-stack.conf"
cat > "$pkg/DEBIAN/control" <<EOF
Package: bitcoincash-mining-stack
Version: $version
Architecture: $arch
Maintainer: BCH Mining Stack maintainers <noreply@users.noreply.github.com>
Depends: libc6 (>= 2.36), libgcc-s1, libstdc++6, zlib1g, adduser, init-system-helpers, systemd
Description: Self-hosted BCH solo mining and local administration
EOF
file="dist/bitcoincash-mining-stack_${version}_${arch}.deb"
dpkg-deb --root-owner-group --build "$pkg" "$file"
dpkg-deb --info "$file"
python scripts/artifacts.py "$file"
