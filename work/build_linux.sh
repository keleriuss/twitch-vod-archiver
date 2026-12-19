#!/bin/bash
set -euo pipefail

# Debian 12 build tools: python3-venv python3-tk libpython3.11 gcc make libc6-dev nasm pkg-config binutils fonts-dejavu-core libwebkit2gtk-4.1-dev.
if [[ $# != 1 || $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    printf 'Usage on Linux x86_64: bash build_linux.sh NEW_OUTPUT_DIRECTORY\n' >&2
    exit 2
fi
if [[ $(getconf GNU_LIBC_VERSION) != 'glibc 2.36' ]]; then
    printf 'Build on Debian 12 (glibc 2.36) to keep the minimum glibc requirement.\n' >&2
    exit 2
fi

src=$(cd -- "$(dirname -- "$0")" && pwd)
mkdir -- "$1"
out=$(realpath -- "$1")
jobs=${JOBS:-$(nproc)}
ffmpeg_version=8.1.4
ffmpeg_source="ffmpeg-$ffmpeg_version.tar.xz"
ffmpeg_sha256=8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac
app=TwitchVODArchiver
version=$(sed -nE 's/^VERSION = "([0-9]+[.][0-9]+[.][0-9]+)"\r?$/\1/p' "$src/app.py")
[[ -n $version ]] || { echo "Missing release number in app.py" >&2; exit 1; }
x264_source=x264_0.164.3095+gitbaee400.orig.tar.gz
x264_sha256=8b237e94b08c196a1da22f2f25875f10be4cff3648df4eeff21e00da8f683fc2

build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
python3 -m venv "$build/venv"
python="$build/venv/bin/python"
"$python" -m pip install --disable-pip-version-check -r "$src/requirements-linux.txt" \
    'pyinstaller==6.22.3' 'cryptg==0.6.0'

"$python" -m PyInstaller --noconfirm --workpath "$build/build" --distpath "$build/dist" \
    "$src/$app.spec"

bundle="$build/dist/$app"
bash "$src/build_linux_window.sh" "$bundle/_internal/desktop"
mkdir -- "$bundle/bin" "$bundle/licenses" "$bundle/fonts"
cp -- "$src/README.md" "$bundle/README.md"
cp -- "$src/GUIDE.en.md" "$bundle/GUIDE.en.md"
cp -- "$src/../LICENSE" "$bundle/LICENSE"
# PyInstaller excludes libxcb even though its bundled libX11 links to it.
install -m 755 /usr/lib/x86_64-linux-gnu/libxcb.so.1 "$bundle/_internal/libxcb.so.1"
cp -- "$src/fonts-linux.conf" "$bundle/fonts/fonts.conf"
cp -- /usr/share/fonts/truetype/dejavu/DejaVu{Sans,Sans-Bold,SansMono,Serif}.ttf "$bundle/fonts/"

if [[ -n ${FFMPEG_SOURCE:-} ]]; then
    cp -- "$FFMPEG_SOURCE" "$build/$ffmpeg_source"
else
    curl --fail --silent --show-error --location "https://ffmpeg.org/releases/$ffmpeg_source" \
        --output "$build/$ffmpeg_source"
fi
(cd -- "$build"; printf '%s  %s\n' "$ffmpeg_sha256" "$ffmpeg_source" | sha256sum -c -; tar -xf "$ffmpeg_source")

curl --fail --silent --show-error --location "https://deb.debian.org/debian/pool/main/x/x264/$x264_source" \
    --output "$build/$x264_source"
(
    cd -- "$build"
    printf '%s  %s\n' "$x264_sha256" "$x264_source" | sha256sum -c -
    mkdir x264-src
    tar -xf "$x264_source" -C x264-src --strip-components=1
    cd x264-src
    ./configure --prefix="$build/x264" --enable-static --enable-pic --disable-cli
    make -j "$jobs" install
    cp COPYING "$bundle/licenses/x264-COPYING"
)

(
    cd -- "$build/ffmpeg-$ffmpeg_version"
    # Enable H.264 encoding for local clips.
    PKG_CONFIG_PATH="$build/x264/lib/pkgconfig" ./configure --enable-gpl --enable-libx264 --disable-autodetect --disable-doc --disable-debug --disable-ffplay \
        --disable-everything --disable-shared --enable-static --enable-small \
        --enable-avcodec --enable-avformat --enable-avfilter --enable-swresample --enable-swscale \
        --enable-demuxer=hls,mov,mpegts,matroska,flv,aac,mp3,concat --enable-indev=lavfi \
        --enable-muxer=image2pipe,mp4,mov,segment,mpegts,adts,matroska,null \
        --enable-parser=aac,aac_latm,av1,h264,hevc,mp3,mpegvideo,opus,vp8,vp9,mpeg4video \
        --enable-decoder=h264,hevc,aac,mp3,opus,vorbis,pcm_s16le,mpeg2video,mpeg4,vp8,vp9,av1,wrapped_avframe \
        --enable-encoder=mjpeg,libx264,aac,mpeg4,wrapped_avframe,pcm_s16le \
        --enable-bsf=aac_adtstoasc,h264_mp4toannexb,hevc_mp4toannexb,vp9_superframe,extract_extradata \
        --enable-protocol=file,pipe,http,httpproxy,tcp,crypto,data \
        --enable-filter=pad,testsrc2,sine,aresample,format,aformat,scale,trim,atrim,null,anull,buffer,buffersink,abuffer,abuffersink
    make -j "$jobs" ffmpeg ffprobe
    install -m 755 ffmpeg ffprobe "$bundle/bin/"
    cp -- COPYING.GPLv2 COPYING.LGPLv2.1 LICENSE.md "$bundle/licenses/"
)
cp -- "$build/$ffmpeg_source" "$build/$x264_source" "$src/build_linux.sh" "$bundle/licenses/"

# Retain the redistributable license notices supplied with the Python packages and Debian libraries.
cp -a "$build"/venv/lib/python*/site-packages/*.dist-info "$bundle/licenses/"
for pkg in python3.11 libpython3.11 libtcl8.6 libtk8.6 tcl8.6 tk8.6 libssl3 libsqlite3-0 libblt2.5 \
           libx11-6 libxau6 libxcb1 libxdmcp6 libxext6 libxft2 libxrender1 libxss1 \
           libfontconfig1 libfreetype6 libpng16-16 libbrotli1 zlib1g libbz2-1.0 liblzma5 libexpat1 \
           libreadline8 libtinfo6 libuuid1 libffi8 libbsd0 libmd0 fonts-dejavu-core; do
    if [[ -f /usr/share/doc/$pkg/copyright ]]; then
        cp -- "/usr/share/doc/$pkg/copyright" "$bundle/licenses/$pkg.txt"
    fi
done

tar --owner=0 --group=0 --numeric-owner -czf "$out/$app-v$version-Linux-x86_64.tar.gz" \
    -C "$build/dist" "$app"
