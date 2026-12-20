#!/bin/sh
# Install the moark CLI skill and its `moark` wrapper.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
DEST=${MOARK_SKILL_DIR:-$HOME/.config/opencode/skills/moark}
BIN=${MOARK_BIN_DIR:-$HOME/.local/bin}
PY=${MOARK_PYTHON:-python3}

command -v "$PY" >/dev/null 2>&1 || {
    echo "install: $PY not found; set MOARK_PYTHON" >&2
    exit 1
}

"$PY" - <<'PY'
import sys
if sys.version_info < (3, 12):
    print(
        "install: Python 3.12+ is required (found %d.%d)" % sys.version_info[:2],
        file=sys.stderr,
    )
    sys.exit(1)
missing = []
for name in (
    "argparse", "base64", "glob", "gzip", "hashlib", "json", "os", "shlex",
    "shutil", "socket", "sqlite3", "ssl", "subprocess", "sys", "tempfile",
    "time", "urllib.parse", "urllib.request", "uuid", "zlib",
):
    try:
        __import__(name)
    except ImportError:
        missing.append(name)
if missing:
    print(
        "install: missing standard-library module(s): " + ", ".join(missing),
        file=sys.stderr,
    )
    sys.exit(1)
print("install: stock CPython %d.%d.%d stdlib check ok" % sys.version_info[:3])
PY

mkdir -p "$DEST/scripts" "$DEST/references" "$DEST/tests" "$BIN"
cp -f "$HERE"/scripts/*.py "$DEST/scripts/"
cp -rf "$HERE"/references/. "$DEST/references/"
cp -rf "$HERE"/tests/. "$DEST/tests/"
for name in SKILL.md README.md LICENSE manifest.json .gitignore; do
    if [ -f "$HERE/$name" ]; then
        cp -f "$HERE/$name" "$DEST/$name"
    fi
done

cat > "$BIN/moark" <<EOF
#!/bin/sh
exec $PY $DEST/scripts/moark.py "\$@"
EOF
chmod 755 "$BIN/moark"
chmod 755 "$DEST/scripts/moark.py"
mkdir -p "$HOME/.config/moark"
chmod 700 "$HOME/.config/moark"

echo "installed moark skill to $DEST"
echo "wrapper: $BIN/moark"
echo "next: moark auth set --from-firefox   # or --access-token <token>"
