#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Download the pinned fastVEP into a folder and check its SHA-256 before it is unpacked.
# A person or CI starts this. The program itself opens no connection.
#   tools/get_fastvep.sh DIR    prints the path of the program
set -eu
version=0.6.2
sum=e855f88d68653426f8ec528edbb98d389ef94ec68c011522e489c024a4cd7b4c
name="fastVEP-v$version-x86_64-unknown-linux-gnu"
mkdir -p "$1"
curl --fail --silent --show-error --location --retry 3 --output "$1/fastvep.tar.gz" \
    "https://github.com/Huang-lab/fastVEP/releases/download/v$version/$name.tar.gz"
echo "$sum  $1/fastvep.tar.gz" | sha256sum --check --quiet >&2
tar -xzf "$1/fastvep.tar.gz" -C "$1"
echo "$1/$name/fastvep"
