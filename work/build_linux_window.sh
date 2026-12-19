#!/bin/bash
# Build the native window separately so GTK uses the distribution's libraries.
set -euo pipefail
src=$(cd -- "$(dirname -- "$0")" && pwd)
dst=$1
mkdir -p -- "$dst/view/assets/type"
pkg-config --atleast-version=2.40 webkit2gtk-4.1
gcc -O2 -Wall -Werror=implicit-function-declaration "$src/ArchiveWindow.c" \
    -o "$dst/ArchiveWindow.new" $(pkg-config --cflags --libs webkit2gtk-4.1)
install -m 644 "$src/desktop/archiver.png" "$dst/"
install -m 644 "$src"/desktop/view/{archive.html,archive.js,archive.css,desktop.css,linux.js} "$dst/view/"
install -m 644 "$src"/desktop/view/assets/type/*.{ttf,txt} "$dst/view/assets/type/"
mv -f -- "$dst/ArchiveWindow.new" "$dst/ArchiveWindow"
