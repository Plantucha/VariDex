#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Download the source of the pinned bcftools, check its SHA-256 and build it in a folder.
# A person or CI starts this. The program itself opens no connection, and this build of
# bcftools cannot open one: it has no libcurl.
# The build needs a C compiler and the header files of zlib.
#   tools/get_bcftools.sh DIR    prints the path of the program
set -eu
version=1.25
sum=f96e583d2315998645bb56756f1c8f230c489512db2655b0f623198ebc8a2d99
name="bcftools-$version"
mkdir -p "$1"
cd "$1"
curl --fail --silent --show-error --location --retry 3 --output "$name.tar.bz2" \
    "https://github.com/samtools/bcftools/releases/download/$version/$name.tar.bz2"
echo "$sum  $name.tar.bz2" | sha256sum --check --quiet >&2
tar -xjf "$name.tar.bz2"
cd "$name"
{
    ./configure --disable-bz2 --disable-lzma --disable-libcurl --disable-bcftools-plugins &&
        make --jobs="$(nproc)" bcftools
} >build.log 2>&1 || { tail -n 20 build.log >&2; exit 1; }
echo "$PWD/bcftools"
