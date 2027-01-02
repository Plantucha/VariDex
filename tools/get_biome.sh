#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Put the pinned Biome, the linter of the page, into a folder. `npm ci` checks the hash
# of each package against `package-lock.json`, and no package runs a script of its own.
# A person or CI starts this. The program itself opens no connection.
#   tools/get_biome.sh DIR    prints the path of the program
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$1"
cp "$root/package.json" "$root/package-lock.json" "$1"
npm ci --prefix "$1" --ignore-scripts --no-audit --no-fund --silent >&2
echo "$1/node_modules/.bin/biome"
