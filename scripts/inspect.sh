#!/usr/bin/env bash
# Show the layers, fields, feature count and coordinate system of a dataset
# before loading it. Run this first on every new download.
#
# Usage: scripts/inspect.sh data/raw/<file> [layer]
source "$(dirname "$0")/lib.sh"

[[ $# -ge 1 ]] || die "usage: $0 data/raw/<file> [layer]"
src="$(to_container_path "$1")"
layer="${2:-}"

echo "== Layers in $src"
gdal ogrinfo -ro -q "$src"

echo
echo "== Summary (fields, feature count, SRS)"
if [[ -n "$layer" ]]; then
  gdal ogrinfo -ro -so "$src" "$layer"
else
  gdal ogrinfo -ro -so -al "$src"
fi
