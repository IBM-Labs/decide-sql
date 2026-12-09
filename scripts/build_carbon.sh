#!/usr/bin/env bash
# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

# Rebuild the vendored Carbon stylesheet and fonts of the web interface (maintainers only; needs Node.js).
#   scripts/build_carbon.sh
# Writes src/decide_sql/demo/static/vendor/: carbon.css (the components in scripts/carbon/carbon.scss), the IBM Plex
# fonts (Latin-1 subsets), qrcode.mjs (the tally page's QR code), and their licenses;
# and src/decide_sql/demo/static/icons.js (the Carbon icons the interface uses).
set -euo pipefail
cd "$(dirname "$0")/.."
CARBON=1.119.0 ICONS=11.92.0 SASS=1.93.2 PLEX_SANS=1.1.0 PLEX_MONO=2.5.0 QR=2.0.4
OUT=src/decide_sql/demo/static/vendor
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
(cd "$WORK" && npm init -y >/dev/null && npm install --silent "@carbon/styles@$CARBON" "@carbon/icons@$ICONS" "sass@$SASS" \
  "@ibm/plex-sans@$PLEX_SANS" "@ibm/plex-mono@$PLEX_MONO" "qrcode-generator@$QR")
mkdir -p "$OUT/fonts" "$OUT/licenses"
"$WORK/node_modules/.bin/sass" --no-source-map --style=compressed --load-path="$WORK/node_modules" \
  scripts/carbon/carbon.scss "$OUT/carbon.css"
for w in Light Regular Italic SemiBold; do
  cp "$WORK/node_modules/@ibm/plex-sans/fonts/split/woff2/IBMPlexSans-$w-Latin1.woff2" "$OUT/fonts/"
done
for w in Regular SemiBold; do
  cp "$WORK/node_modules/@ibm/plex-mono/fonts/split/woff2/IBMPlexMono-$w-Latin1.woff2" "$OUT/fonts/"
done
cp "$WORK/node_modules/qrcode-generator/dist/qrcode.mjs" "$OUT/qrcode.mjs"     # MIT; the license is its header
cp "$WORK/node_modules/@carbon/styles/LICENSE" "$OUT/licenses/carbon-LICENSE.txt"
cp "$WORK/node_modules/@ibm/plex-sans/LICENSE.txt" "$OUT/licenses/plex-LICENSE.txt"
python3 scripts/carbon/make_icons.py "$WORK/node_modules/@carbon/icons/svg/32" src/decide_sql/demo/static/icons.js
ls -la "$OUT" "$OUT/fonts"
