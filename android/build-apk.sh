#!/usr/bin/env bash
# 构建「NAS 下载管理」安卓 APK（纯命令行，无需 Android Studio / Gradle）
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
SDK="${ANDROID_HOME:-/opt/android-sdk}"
BT="$SDK/build-tools/34.0.0"
PLATFORM="$SDK/platforms/android-34/android.jar"
OUT="$ROOT/NAS下载管理.apk"
BUILD="$HERE/build"

for f in "$BT/aapt2" "$BT/d8" "$BT/zipalign" "$BT/apksigner" "$PLATFORM"; do
    [ -e "$f" ] || { echo "缺少: $f"; echo "请先安装 Android SDK (platforms;android-34 + build-tools;34.0.0)"; exit 1; }
done

echo "[1/8] 清理并准备目录"
rm -rf "$BUILD"
mkdir -p "$BUILD"/{gen,classes,dex,assets,res}
cp -r "$HERE/res/." "$BUILD/res/"

echo "[2/8] 拷贝管理端页面到 assets"
for f in index.html app.js style.css manifest.webmanifest sw.js icon.svg; do
    cp "$ROOT/server/static/$f" "$BUILD/assets/$f"
done

echo "[3/8] 生成应用图标"
python3 - "$BUILD/res" <<'PY'
import os, sys
from PIL import Image, ImageDraw
res = sys.argv[1]
for name, size in [('mdpi',48),('hdpi',72),('xhdpi',96),('xxhdpi',144),('xxxhdpi',192)]:
    im = Image.new('RGBA', (size, size), (0,0,0,0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0,0,size-1,size-1], radius=int(size*0.22), fill=(31,111,235,255))
    w = max(2, int(size*0.075)); cx = size/2
    d.line([(cx, size*0.24), (cx, size*0.60)], fill='white', width=w)
    d.line([(cx-size*0.145, size*0.47), (cx, size*0.61), (cx+size*0.145, size*0.47)], fill='white', width=w, joint='curve')
    d.line([(size*0.28, size*0.745), (size*0.72, size*0.745)], fill='white', width=w)
    folder = os.path.join(res, 'mipmap-'+name)
    os.makedirs(folder, exist_ok=True)
    im.save(os.path.join(folder, 'ic_launcher.png'))
PY

echo "[4/8] 编译资源"
"$BT/aapt2" compile --dir "$BUILD/res" -o "$BUILD/res.zip"

echo "[5/8] 链接 APK 骨架（含 assets）"
"$BT/aapt2" link \
    -o "$BUILD/base.apk" \
    -I "$PLATFORM" \
    --manifest "$HERE/AndroidManifest.xml" \
    -R "$BUILD/res.zip" \
    -A "$BUILD/assets" \
    --java "$BUILD/gen" \
    --min-sdk-version 24 --target-sdk-version 34 \
    --auto-add-overlay

echo "[6/8] 编译 Java 并转为 dex"
mapfile -t JAVA_FILES < <(find "$BUILD/gen" "$HERE/src" -name '*.java')
javac --release 8 -nowarn -cp "$PLATFORM" -d "$BUILD/classes" "${JAVA_FILES[@]}"
mapfile -t CLASS_FILES < <(find "$BUILD/classes" -name '*.class')
"$BT/d8" --lib "$PLATFORM" --min-api 24 \
    --classpath "$BUILD/classes" --output "$BUILD/dex" "${CLASS_FILES[@]}"
(cd "$BUILD/dex" && zip -q -g "$BUILD/base.apk" classes.dex)

echo "[7/8] 对齐并签名"
"$BT/zipalign" -f 4 "$BUILD/base.apk" "$BUILD/aligned.apk"
KS="$HERE/debug.keystore"
if [ ! -f "$KS" ]; then
    keytool -genkeypair -keystore "$KS" -alias nasbridge \
        -storepass nasbridge123 -keypass nasbridge123 \
        -keyalg RSA -keysize 2048 -validity 10000 \
        -dname "CN=NAS Bridge, OU=OpenSource, O=NAS Bridge, C=CN" >/dev/null 2>&1
fi
"$BT/apksigner" sign \
    --ks "$KS" --ks-pass pass:nasbridge123 --key-pass pass:nasbridge123 \
    --out "$OUT" "$BUILD/aligned.apk"

echo "[8/8] 校验签名"
"$BT/apksigner" verify --print-certs "$OUT" | head -4
echo
echo "✅ 构建完成: $OUT"
ls -lh "$OUT"
sha256sum "$OUT"
