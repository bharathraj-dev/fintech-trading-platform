#!/usr/bin/env bash
# Capture the five store screenshots from a running build.
#
# Screenshots are the one asset that cannot be drawn: a reviewer compares them with the
# running app, so they have to come from a real build showing real (simulated) data.
# This script drives the capture; the navigation between frames is manual because the
# frames must show a populated account, not an empty one.
#
#   cd mobile
#   npx expo run:ios            # or: npx expo run:android
#   ./scripts/capture-screenshots.sh ios
#   ./scripts/capture-screenshots.sh android
#
# Output: store/screenshots/<platform>/<order>-<name>.png

set -euo pipefail

platform="${1:-ios}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="$root/store/screenshots/$platform"
mkdir -p "$out"

if [[ "$platform" == "ios" ]]; then
  if ! xcrun simctl list devices booted | grep -q "Booted"; then
    echo "No booted iOS simulator. Start one with: open -a Simulator" >&2
    exit 1
  fi
elif [[ "$platform" == "android" ]]; then
  if ! command -v adb >/dev/null 2>&1; then
    echo "adb is not on PATH; install Android platform-tools." >&2
    exit 1
  fi
  if [[ -z "$(adb devices | awk 'NR>1 && $2=="device" {print $1}')" ]]; then
    echo "No adb device or emulator attached." >&2
    exit 1
  fi
else
  echo "usage: $0 [ios|android]" >&2
  exit 2
fi

capture() {
  local file="$1"
  if [[ "$platform" == "ios" ]]; then
    xcrun simctl io booted screenshot "$file"
  else
    adb exec-out screencap -p >"$file"
  fi
}

# Order matters: it is the order the listing shows, and the first frame has to explain
# that nothing here is real money before showing any number.
frames=(
  "01-markets|Markets tab with a chart visible and the simulated order book"
  "02-order-ticket|An instrument with the order ticket filled in, SIMULATED badge visible"
  "03-portfolio|Portfolio tab with balances and P&L (simulated cash only)"
  "04-orders|Orders tab showing at least one partially filled or filled order"
  "05-assistant|Assistant tab with a question and answer about the account"
)

echo "Sign in with a demo account that already has positions and orders."
echo "Leave the SIMULATED badge visible in every frame."
echo

for frame in "${frames[@]}"; do
  name="${frame%%|*}"
  instruction="${frame#*|}"
  read -r -p "Navigate to: $instruction — then press Enter to capture "
  capture "$out/$name.png"
  echo "saved $out/$name.png"
done

if [[ "$platform" == "ios" ]]; then
  # The 6.1" set is required alongside 6.7"; capture it on an iPhone 16 Pro (or similar)
  # simulator running the same build.
  echo
  echo "Repeat on a 6.1\" iPhone simulator so the store has both required sizes."
fi

echo
echo "Review each image before upload: no placeholder data, no overlapping text, and a"
echo "visible simulated-money qualifier in every frame."
