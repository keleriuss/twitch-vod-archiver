#!/usr/bin/env bash
# Build stock FFmpeg/FFprobe with the native codecs plus x264 for Windows x64.
# Debian 12 amd64 packages: make gcc gcc-mingw-w64-x86-64-posix binutils-mingw-w64-x86-64
# mingw-w64-x86-64-dev nasm pkg-config xz-utils bzip2 tar gzip coreutils.
# Run: bash build_ffmpeg_windows.sh /path/to/source-archives /path/to/new-output
set -euo pipefail
export LC_ALL=C
if [ "$#" -ne 2 ]; then echo "Usage: $0 SOURCE_DIR NEW_OUTPUT_DIR" >&2; exit 2; fi
src=$(realpath "$1")
mkdir -- "$2"
out=$(realpath "$2")
ffmpeg=ffmpeg-8.1.4.tar.xz
x264=x264_0.164.3095+gitbaee400.orig.tar.gz
(
 cd "$src"
 printf '%s  %s\n' 8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac "$ffmpeg" \
    8b237e94b08c196a1da22f2f25875f10be4cff3648df4eeff21e00da8f683fc2 "$x264" | sha256sum -c -
)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
jobs=${JOBS:-$(nproc)}
cross=x86_64-w64-mingw32-
mkdir -p "$tmp/x264" "$tmp/ffmpeg"
tar -xf "$src/$x264" -C "$tmp/x264" --strip-components=1
tar -xf "$src/$ffmpeg" -C "$tmp/ffmpeg" --strip-components=1
cd "$tmp/x264"
./configure --prefix="$tmp/static" --host=x86_64-w64-mingw32 --cross-prefix="$cross" \
  --enable-static --disable-cli --disable-opencl
make -j"$jobs" install
cd "$tmp/ffmpeg"
export PKG_CONFIG_LIBDIR="$tmp/static/lib/pkgconfig"
./configure --arch=x86_64 --target-os=mingw32 --cross-prefix="$cross" --enable-cross-compile \
  --pkg-config=pkg-config --pkg-config-flags=--static --disable-autodetect \
  --enable-gpl --enable-version3 --enable-libx264 --enable-schannel --enable-w32threads \
  --disable-pthreads --enable-static --disable-shared --disable-ffplay --disable-doc --disable-debug \
  --extra-ldflags="-static -static-libgcc -Wl,--no-insert-timestamp"
make -j"$jobs" ffmpeg.exe ffprobe.exe
for tool in ffmpeg ffprobe; do
 install -m 755 "$tool.exe" "$out/"
 "${cross}objdump" -p "$out/$tool.exe" | grep -i 'DLL Name'
done
