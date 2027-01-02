#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Turn on the hooks of this repository for this clone. Worktrees share them.
set -eu
cd "$(dirname "$0")/.."
git config core.hooksPath tools/hooks
echo "hooks on: $(git config core.hooksPath)"
