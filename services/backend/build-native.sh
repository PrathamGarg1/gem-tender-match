#!/usr/bin/env bash
# Runs only in the native Docker build stage. Update source and digest together.
set -euo pipefail
umask 022
arch=$(dpkg --print-architecture)
multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
case "$arch" in arm64|amd64) ;; *) exit 2 ;; esac
mkdir -p /packages /build
cd /build

fetch() {
  local url=$1 digest=$2 dir=$3
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --retry 4 --max-time 150 "$url" -o "$dir.tar.gz"
  echo "$digest  $dir.tar.gz" | sha256sum -c -
  mkdir "$dir"
  tar --extract --gzip --file="$dir.tar.gz" --directory="$dir" --strip-components=1 --no-same-owner
  printf 'Upstream: %s\nSHA256: %s\n' "$url" "$digest" > "$dir/source.txt"
}

package() {
  local name=$1 source=$2 version=$3 depends=$4 doc
  doc="/build/$name/usr/share/doc/$name"
  install -d "$doc" "/build/$name/DEBIAN"
  install -m 0644 "/build/$source-source/source.txt" "$doc/"
  cat > "/build/$name/DEBIAN/control" <<EOF
Package: $name
Source: $source
Version: $version-0+onbusiness1
Architecture: $arch
Maintainer: OnBusiness Tenders <root@localhost>
Depends: $depends
Description: OnBusiness runtime build of $source $version
EOF
  if [[ $name == libsqlite3-0 ]]; then
    echo 'Multi-Arch: same' >> "/build/$name/DEBIAN/control"
  fi
  dpkg-deb --build --root-owner-group "/build/$name" "/packages/$name.deb"
}

# The upstream SQLite download page also publishes SHA3-256 for this archive.
fetch https://sqlite.org/2026/sqlite-autoconf-3550000.tar.gz \
  1d9c4569215c99f8e8e1c4a8aa405a89105de45bb1ce010a6bfba9dfa74049e8 sqlite3-source
fetch https://github.com/DanBloomberg/leptonica/releases/download/1.87.0/leptonica-1.87.0.tar.gz \
  c73363397f96eb1295602bf44d708a994ad42046c791bf03ea0505d829bdb6a7 leptonlib-source
fetch https://codeload.github.com/tesseract-ocr/tesseract/tar.gz/refs/tags/5.5.5 \
  b02cf6f37cfc95be5bf7e4b2d39e51997b1ac41f7beb4e2bd16777bb67561c79 tesseract-source

hardening=(-O2 -D_FORTIFY_SOURCE=2 -fstack-protector-strong '-Wl,-z,relro,-z,now')
lib="/build/libsqlite3-0/usr/lib/$multiarch"
install -d "$lib" /build/sqlite3/usr/bin
cc "${hardening[@]}" -fPIC -shared -Wl,-soname,libsqlite3.so.0 \
  -DSQLITE_THREADSAFE=1 -DSQLITE_ENABLE_COLUMN_METADATA -DSQLITE_ENABLE_DBSTAT_VTAB \
  -DSQLITE_ENABLE_FTS3 -DSQLITE_ENABLE_FTS3_PARENTHESIS -DSQLITE_ENABLE_FTS4 \
  -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_MATH_FUNCTIONS -DSQLITE_ENABLE_RTREE \
  -DSQLITE_ENABLE_SESSION -DSQLITE_ENABLE_PREUPDATE_HOOK -DSQLITE_ENABLE_STMTVTAB \
  -DSQLITE_ENABLE_UNLOCK_NOTIFY -DHAVE_USLEEP=1 -DHAVE_FDATASYNC=1 \
  sqlite3-source/sqlite3.c -o "$lib/libsqlite3.so.0" -pthread -ldl -lm
cc "${hardening[@]}" -fPIE -pie -DSQLITE_HAVE_ZLIB=1 -Isqlite3-source \
  sqlite3-source/shell.c -o /build/sqlite3/usr/bin/sqlite3 -L"$lib" -l:libsqlite3.so.0 -lz -ldl -lm -pthread
LD_LIBRARY_PATH="$lib" /build/sqlite3/usr/bin/sqlite3 :memory: \
  "CREATE VIRTUAL TABLE probe USING fts5(title); SELECT sqlite_version();" | grep -Fx 3.55.0
package libsqlite3-0 sqlite3 3.55.0 libc6
package sqlite3 sqlite3 3.55.0 'libc6, zlib1g, libsqlite3-0 (= 3.55.0-0+onbusiness1)'

# PyMuPDF renders PDF pages first. The OCR process only needs ordinary raster
# input. Avoid pulling OpenJPEG into that second parser through Debian's liblept5.
(
  cd leptonlib-source
  CFLAGS="-O2 -D_FORTIFY_SOURCE=2 -fstack-protector-strong" LDFLAGS="-Wl,-z,relro,-z,now" \
    ./configure --prefix=/usr --libdir="/usr/lib/$multiarch" --disable-static --disable-programs \
    --with-libpng --with-jpeg --with-libtiff --with-zlib \
    --without-libopenjpeg --without-giflib --without-libwebp --without-libwebpmux
  make -j3
  make install
)
ldconfig
pkg-config --exact-version=1.87.0 lept
lept_dir="/build/libleptonica6/usr/lib/$multiarch"
install -d "$lept_dir"
cp -a "/usr/lib/$multiarch/"libleptonica.so.6* "$lept_dir/"
strip --strip-unneeded "$lept_dir/libleptonica.so.6.0.0"
install -D -m 0644 leptonlib-source/leptonica-license.txt /build/libleptonica6/usr/share/doc/libleptonica6/copyright
package libleptonica6 leptonlib 1.87.0 'libc6, libjpeg62-turbo, libpng16-16, libtiff6, zlib1g'

# GCC 12 cannot inline the optional ARM dot-product routine with the baseline
# architecture. Clang 14 selects Tesseract's portable NEON implementation instead.
# Do not use -march=native on a CI runner destined for another CPU.
ocr_compiler=(-DOPENMP_BUILD=ON)
if [[ $arch == arm64 ]]; then
  apt-get install -y --no-install-recommends clang-14
  ocr_compiler=(-DCMAKE_CXX_COMPILER=clang++-14 -DOPENMP_BUILD=OFF)
fi

# Keep OSD and TIFF for scanned pages. No network access, archives, GUI or training tools.
cmake -S tesseract-source -B ocr -DCMAKE_BUILD_TYPE=Release -DENABLE_NATIVE=OFF \
  -DCMAKE_EXE_LINKER_FLAGS="-Wl,-z,relro,-z,now" -DCMAKE_CXX_FLAGS="-fstack-protector-strong -D_FORTIFY_SOURCE=2" \
  -DBUILD_SHARED_LIBS=OFF -DBUILD_TRAINING_TOOLS=OFF -DBUILD_TESTS=OFF \
  -DDISABLE_CURL=ON -DDISABLE_ARCHIVE=ON -DGRAPHICS_DISABLED=ON "${ocr_compiler[@]}"
cmake --build ocr --target tesseract --parallel 3
dest=/build/tesseract-ocr/usr
install -D -s ocr/bin/tesseract "$dest/bin/tesseract"
install -D -m 0644 tesseract-source/LICENSE "$dest/share/doc/tesseract-ocr/copyright"
install -d "$dest/share/tesseract-ocr/5/tessdata"
cp -r tesseract-source/tessdata/{configs,tessconfigs} "$dest/share/tesseract-ocr/5/tessdata/"
"$dest/bin/tesseract" --version
package tesseract-ocr tesseract 5.5.5 'libc6, libstdc++6, libgcc-s1, libgomp1, libleptonica6 (= 1.87.0-0+onbusiness1), libtiff6, tesseract-ocr-eng, tesseract-ocr-osd'
