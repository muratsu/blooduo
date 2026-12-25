#!/usr/bin/env bash
# Build and package BloodUO.app for macOS.
#
# Official release target: macOS 15.0+ on Apple Silicon (arm64), matching the
# current Blood toolchain. Intel (x86_64) macs are not supported by the default
# release; an x64 slice can be built with a matching Blood toolchain, but it is
# not signed/notarized by this default workflow.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BLOOD_WS="$(cd "$SCRIPT_DIR/../../.." && pwd)"
REPO_ROOT="$(cd "$BLOOD_WS/.." && pwd)"
APP_NAME="BloodUO"
BUNDLE_ID="com.blooduo.app"
VERSION="0.1.0"
MIN_MACOS="15.0"
OUT_DIR="${OUT_DIR:-$REPO_ROOT/dist}"
BINARY=""
ICON_SOURCE=""
SIGN_IDENTITY="${CODESIGN_IDENTITY:-}"
NOTARY_PROFILE="${NOTARY_PROFILE:-}"
DO_NOTARIZE=0
SKIP_BUILD=0

usage() {
  cat <<USAGE
Usage: $0 [options]

Options:
  --binary PATH         Use an existing BloodUO executable instead of building
  --skip-build          Use the cached release binary in the build directory
  --out DIR             Output directory for BloodUO.app (default: $REPO_ROOT/dist)
  --version VERSION     CFBundleShortVersionString (default: 0.1.0)
  --icon PATH           Source .icns or .png; otherwise a default icon is generated
  --sign IDENTITY       Developer ID Application identity (or '-' for ad-hoc only)
  --notarize            Submit a signed zip with xcrun notarytool and staple the app
  --help                Show this help

Environment:
  BLOOD                 Path to the blood compiler (default: blood from PATH)
  CODESIGN_IDENTITY     Same as --sign
  NOTARY_PROFILE        notarytool keychain profile for --notarize
  APPLE_ID, APPLE_TEAM_ID, APPLE_APP_PASSWORD
                        Alternative notarytool credentials

Release baseline: $APP_NAME $VERSION, bundle id $BUNDLE_ID, macOS $MIN_MACOS+ arm64.
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --binary) BINARY="${2:-}"; shift 2 ;;
    --skip-build) SKIP_BUILD=1; shift ;;
    --out) OUT_DIR="${2:-}"; shift 2 ;;
    --version) VERSION="${2:-}"; shift 2 ;;
    --icon) ICON_SOURCE="${2:-}"; shift 2 ;;
    --sign) SIGN_IDENTITY="${2:-}"; shift 2 ;;
    --notarize) DO_NOTARIZE=1; shift ;;
    --help|-h) usage; exit 0 ;;
    *) echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ "$(uname -s)" != "Darwin" ]; then
  echo "error: packaging BloodUO.app requires macOS" >&2
  exit 1
fi

BUILD_DIR="${BLOODUO_BUILD_DIR:-$OUT_DIR/build}"
if [ -n "${BINARY}" ]; then
  if [ ! -x "$BINARY" ]; then
    echo "error: binary not found or not executable: $BINARY" >&2
    exit 1
  fi
else
  mkdir -p "$BUILD_DIR"
  BINARY="$BUILD_DIR/$APP_NAME"
  if [ "$SKIP_BUILD" -eq 0 ] || [ ! -x "$BINARY" ]; then
    BLOOD_BIN="${BLOOD:-}"
    if [ -z "$BLOOD_BIN" ]; then
      if command -v blood >/dev/null 2>&1; then
        BLOOD_BIN="$(command -v blood)"
      elif [ -x "$HOME/.blood/bin/blood" ]; then
        BLOOD_BIN="$HOME/.blood/bin/blood"
      else
        echo "error: blood compiler not found (set BLOOD or add ~/.blood/bin to PATH)" >&2
        exit 1
      fi
    fi
    echo "==> building $APP_NAME release binary with $BLOOD_BIN"
    (cd "$BLOOD_WS" && "$BLOOD_BIN" build classicuo.app.main --release -o "$BINARY")
  fi
fi

APP="$OUT_DIR/$APP_NAME.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BINARY" "$APP/Contents/MacOS/$APP_NAME"
chmod 755 "$APP/Contents/MacOS/$APP_NAME"
cp "$SCRIPT_DIR/Info.plist" "$APP/Contents/Info.plist"
printf 'APPL????' > "$APP/Contents/PkgInfo"

PLIST="$APP/Contents/Info.plist"
if [ -x /usr/libexec/PlistBuddy ]; then
  /usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST" >/dev/null
  /usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $MIN_MACOS" "$PLIST" >/dev/null 2>&1 || true
fi

if command -v lipo >/dev/null 2>&1; then
  ARCHS="$(lipo -archs "$APP/Contents/MacOS/$APP_NAME" 2>/dev/null || true)"
  echo "==> binary architectures: ${ARCHS:-unknown}"
  case " $ARCHS " in
    *" x86_64 "*)
      if [ "$ARCHS" != "arm64" ]; then
        echo "warning: Intel x86_64 slice detected; official release baseline is macOS $MIN_MACOS arm64 only" >&2
      fi
      ;;
  esac
fi

ICNS="$APP/Contents/Resources/AppIcon.icns"
if [ -n "$ICON_SOURCE" ]; then
  if [ ! -f "$ICON_SOURCE" ]; then
    echo "error: icon not found: $ICON_SOURCE" >&2
    exit 1
  fi
  case "$ICON_SOURCE" in
    *.icns) cp "$ICON_SOURCE" "$ICNS" ;;
    *.png)
      TMP_ICONSET="$(mktemp -d "${TMPDIR:-/tmp}/blooduo-icon.XXXXXX")/AppIcon.iconset"
      mkdir -p "$TMP_ICONSET"
      for spec in "16 icon_16x16.png" "32 icon_16x16@2x.png" "32 icon_32x32.png" \
                  "64 icon_32x32@2x.png" "128 icon_128x128.png" "256 icon_128x128@2x.png" \
                  "256 icon_256x256.png" "512 icon_256x256@2x.png" "512 icon_512x512.png" \
                  "1024 icon_512x512@2x.png"; do
        set -- $spec
        sips -z "$1" "$1" "$ICON_SOURCE" --out "$TMP_ICONSET/$2" >/dev/null
      done
      iconutil -c icns "$TMP_ICONSET" -o "$ICNS"
      rm -rf "$(dirname "$TMP_ICONSET")"
      ;;
    *) echo "error: unsupported icon format (expected .icns or .png): $ICON_SOURCE" >&2; exit 1 ;;
  esac
else
  python3 "$SCRIPT_DIR/make_icon.py" --out "$ICNS"
fi

if [ -n "${SIGN_IDENTITY}" ] && [ "${SIGN_IDENTITY}" != "-" ]; then
  echo "==> signing with Developer ID identity: $SIGN_IDENTITY"
  codesign --force --options runtime --timestamp --sign "$SIGN_IDENTITY" "$APP"
  codesign --verify --strict --verbose=2 "$APP"
else
  echo "==> ad-hoc signing (set --sign 'Developer ID Application: ...' for Gatekeeper distribution)"
  codesign --force --sign - "$APP" >/dev/null 2>&1 || echo "warning: ad-hoc codesign failed" >&2
fi

if [ "$DO_NOTARIZE" -eq 1 ]; then
  if [ -z "${SIGN_IDENTITY}" ] || [ "${SIGN_IDENTITY}" = "-" ]; then
    echo "error: --notarize requires a Developer ID signing identity (--sign)" >&2
    exit 1
  fi
  ZIP="$OUT_DIR/$APP_NAME-$VERSION.zip"
  echo "==> notarizing $ZIP"
  ditto -c -k --keepParent "$APP" "$ZIP"
  if [ -n "${NOTARY_PROFILE}" ]; then
    xcrun notarytool submit "$ZIP" --keychain-profile "$NOTARY_PROFILE" --wait
  elif [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ] && [ -n "${APPLE_APP_PASSWORD:-}" ]; then
    xcrun notarytool submit "$ZIP" \
      --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD" --wait
  else
    echo "error: no notary credentials (set NOTARY_PROFILE or APPLE_ID/APPLE_TEAM_ID/APPLE_APP_PASSWORD)" >&2
    exit 1
  fi
  xcrun stapler staple "$APP"
  spctl --assess --type execute --verbose=2 "$APP"
fi

echo "==> packaged $APP"
echo "    min macOS: $MIN_MACOS (arm64; Intel x86_64 not part of the default release)"
echo "    data root: ~/Library/Application Support/BloodUO"
