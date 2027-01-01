#!/usr/bin/env bash
# Copy the lab's shared health routes (api-vitals, src/vitals) into
# bedhost/vendor/vitals, byte-for-byte. Never edit the vendored copy.
# Inside the package because bedhost is published: a top-level `vitals` would
# clash with another app's copy in the same environment.
#
#   scripts/vendor-vitals.sh [path to a checkout of databio/api-vitals]
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
UPSTREAM="${1:-$REPO/../../../assistant/webdev/api-vitals}"
SRC="$UPSTREAM/src/vitals"
[[ -f "$SRC/__init__.py" ]] || { echo "no vitals package at $SRC" >&2; exit 1; }

dest="$REPO/bedhost/vendor/vitals"
rm -rf "$dest"
mkdir -p "$dest"
rsync -a --exclude='__pycache__' "$SRC/" "$dest/"
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$dest/__init__.py")"
echo "vendored vitals $version into $dest"
