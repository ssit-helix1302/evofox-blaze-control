#!/usr/bin/env bash
# Build script that packages EvoFox Blaze Control into a standalone Linux AppImage

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
DIST_DIR="$PROJECT_ROOT/dist"
BUILD_DIR="$PROJECT_ROOT/build/linux_appimage"
APP_DIR="$BUILD_DIR/AppDir"
ARCH="$(uname -m)"

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR" "$DIST_DIR"

echo "==> Checking Python and PyInstaller..."
python3 -m PyInstaller --version

echo "==> Bundling application with PyInstaller..."
EVOFOX_ONEFILE=0 python3 -m PyInstaller --noconfirm --clean \
    --distpath "$BUILD_DIR/pyi_dist" \
    --workpath "$BUILD_DIR/pyi_work" \
    "$PROJECT_ROOT/packaging/windows/evofox_blaze.spec"

echo "==> Populating AppDir..."
mkdir -p "$APP_DIR/usr/bin" "$APP_DIR/usr/share/icons/hicolor/256x256/apps" "$APP_DIR/usr/share/udev/rules.d"
cp -a "$BUILD_DIR/pyi_dist/EvoFox-Blaze-Control/." "$APP_DIR/usr/bin/"
ln -sf EvoFox-Blaze-Control "$APP_DIR/usr/bin/evofox-blaze-control"
cp "$PROJECT_ROOT/assets/app_logo.png" "$APP_DIR/evofox-blaze-control.png"
cp "$PROJECT_ROOT/assets/app_logo.png" "$APP_DIR/usr/share/icons/hicolor/256x256/apps/evofox-blaze-control.png"
cp "$SCRIPT_DIR/evofox-blaze-control.desktop" "$APP_DIR/evofox-blaze-control.desktop"
cp "$PROJECT_ROOT/99-evofox-blaze.rules" "$APP_DIR/usr/share/udev/rules.d/99-evofox-blaze.rules"

cat > "$APP_DIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$HERE/usr/bin:$PATH"
exec "$HERE/usr/bin/EvoFox-Blaze-Control" "$@"
EOF
chmod +x "$APP_DIR/AppRun"

APPIMAGETOOL=""
if command -v appimagetool >/dev/null 2>&1; then
    APPIMAGETOOL="$(command -v appimagetool)"
else
    APPIMAGETOOL="$BUILD_DIR/appimagetool-$ARCH.AppImage"
    echo "==> Downloading appimagetool for $ARCH..."
    curl -fL "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-$ARCH.AppImage" -o "$APPIMAGETOOL"
    chmod +x "$APPIMAGETOOL"
fi

OUT_APPIMAGE="$DIST_DIR/EvoFox-Blaze-Control-$ARCH.AppImage"
echo "==> Creating $OUT_APPIMAGE..."
ARCH="$ARCH" APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" "$APP_DIR" "$OUT_APPIMAGE"
chmod +x "$OUT_APPIMAGE"

echo "==> Done: $OUT_APPIMAGE"
