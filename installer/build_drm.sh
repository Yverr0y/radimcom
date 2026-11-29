#!/bin/bash
# Builds dream.exe (DRM decoder, Dream 2.1.1, console mode, no Qt at run time) for RADIMCOM and copies it to lib\drm.
# Run from Git Bash or PowerShell:  C:\msys64\usr\bin\bash.exe -l C:/RADIMCOM/installer/build_drm.sh
# Needs MSYS2 in C:\msys64 and internet (packages + source).
#
# Dream (Volker Fischer, Alexander Kurpiers, Julian Cable and others, GPLv2+, https://sourceforge.net/projects/drm/)
# is built with our patch (dream_radimcom.patch): the signal is read from stdin (16 bit I/Q, 48 kHz), the audio is
# written to stdout (16 bit stereo, 48 kHz) and the receiver state goes to stderr as one JSON line every 0.5 s.
# FAAD2 (AAC + SBR + PS with the DRM interface, libfaad_drm), FFTW and zlib are linked in statically: one exe, no DLLs.
# qmake (from qt5-base) is only the build tool; console mode does not link Qt.
set -e
export MSYSTEM=UCRT64
export PATH=/ucrt64/bin:/usr/bin:$PATH
DEST=${DEST:-/c/RADIMCOM/lib/drm}
SRC=${TMP:-/tmp}/dream-build
URL=https://sourceforge.net/projects/drm/files/dream/2.1.1/dream-2.1.1-svn808.tar.gz/download
PATCH="$(dirname "$(readlink -f "$0")")/dream_radimcom.patch"

pacman -S --noconfirm --needed patch mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-make mingw-w64-ucrt-x86_64-qt5-base \
    mingw-w64-ucrt-x86_64-fftw mingw-w64-ucrt-x86_64-faad2 mingw-w64-ucrt-x86_64-zlib

rm -rf "$SRC"
mkdir -p "$SRC"
curl -sSL -o "$SRC/dream.tar.gz" "$URL"
tar xzf "$SRC/dream.tar.gz" -C "$SRC"
patch -d "$SRC/dream" -p1 --binary < "$PATCH"

# dream.pro looks for neaacdec.h in <build>/include to link FAAD2 directly (instead of loading a DLL at run time)
B="$SRC/dream/build"
mkdir -p "$B/include"
cp /ucrt64/include/neaacdec.h "$B/include/"
cd "$B"
QMAKE=$(command -v qmake-qt5 || command -v qmake)    # MSYS2 names it qmake-qt5
"$QMAKE" ../dream.pro CONFIG+=console CONFIG+=radimcom CONFIG+=release CONFIG-=debug_and_release \
      "QMAKE_LFLAGS+=-static" "QMAKE_CXXFLAGS+=-O2 -std=gnu++11 -Wno-deprecated-declarations"
# gnu++11: Dream (2013) has "using namespace std", which clashes with std::byte of C++17 in the Windows headers
mingw32-make -j"$(nproc)"

mkdir -p "$DEST"
EXE=$(find "$B" -name dream.exe | head -1)
cp "$EXE" "$DEST/dream.exe"
cp "$SRC/dream/COPYING" "$DEST/COPYING.txt"
echo "dream.exe -> $DEST"
