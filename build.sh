#!/bin/sh
set -eu
umask 022
cd "$(dirname "$0")"
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
root="$stage/pkg"
assets="$root/usr/share/swiftget"
mkdir -p "$assets/app" "$assets/extension" "$root/DEBIAN" "$root/usr/bin"
cat >"$root/DEBIAN/control" <<'CONTROL'
Package: swiftget
Version: 1.3.0
Section: net
Priority: optional
Architecture: all
Maintainer: SwiftGet Project <swiftget@localhost>
Depends: python3 (>= 3.5), python3-gi, gir1.2-gtk-3.0 (>= 3.18), librsvg2-common, ca-certificates
Recommends: yt-dlp, ffmpeg, quickjs
Description: Desktop download manager with Chrome integration
 Multi-connection HTTP and HTTPS transfers with a persistent queue,
 pause and resume, and a companion Chrome extension.
CONTROL
install -m 644 app/*.py app/*.css app/*.svg "$assets/app/"
chmod 755 "$assets/app/manager.py" "$assets/app/bridge.py"
install -m 644 extension/* "$assets/extension/"
ln -s ../share/swiftget/app/manager.py "$root/usr/bin/swiftget"
install -Dm644 swiftget.desktop "$root/usr/share/applications/swiftget.desktop"
install -Dm644 app/logo.svg "$root/usr/share/icons/hicolor/scalable/apps/swiftget.svg"
install -Dm644 native.json "$root/etc/opt/chrome/native-messaging-hosts/io.swiftget.bridge.json"
install -Dm644 native.json "$root/etc/chromium/native-messaging-hosts/io.swiftget.bridge.json"
install -Dm644 README.md "$root/usr/share/doc/swiftget/README.md"
chmod 755 "$root"
if dpkg-deb --help | grep -q root-owner-group; then
    dpkg-deb --root-owner-group -Zxz --build "$root" ../swiftget_1.3.0_all.deb
else
    fakeroot sh -c 'chown -R root:root "$1"; dpkg-deb -Zxz --build "$1" ../swiftget_1.3.0_all.deb' _ "$root"
fi
zip -q -j -FS ../SwiftGet-Chrome-1.2.0.zip extension/*
