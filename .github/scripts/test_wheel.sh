#!/usr/bin/env bash
# Install the one wheel found in $1 into a fresh virtual environment outside
# the checkout and run scripts/wheel_smoke.py from a temporary directory, so
# the installed package, not the checkout, is what gets tested. Run it from
# the repository root with the Python to test first on PATH.
set -euo pipefail

dist="$1"
repo="$(pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

shopt -s nullglob
wheels=("$dist"/*.whl)
test "${#wheels[@]}" -eq 1 || { echo "expected one wheel in $dist, found ${#wheels[@]}"; exit 1; }
wheel="$(cd "$(dirname "${wheels[0]}")" && pwd)/$(basename "${wheels[0]}")"

# The wheel installs one top-level package, grounded_agency, and its
# .dist-info: the data it needs lies inside the package.
python - "$wheel" <<'EOF'
import sys
import zipfile

names = zipfile.ZipFile(sys.argv[1]).namelist()
tops = {n.split("/", 1)[0] for n in names}
extra = sorted(t for t in tops if t != "grounded_agency" and not t.endswith(".dist-info"))
if extra:
    sys.exit(f"the wheel installs more than grounded_agency: {extra}")
data = [n for n in names if n.startswith("grounded_agency/_data/schemas/")]
print(f"{sys.argv[1]}: {len(names)} files, {len(data)} under grounded_agency/_data/schemas/")
if not data:
    sys.exit("the wheel carries no grounded_agency/_data/schemas/")
EOF

python -m venv "$work/venv"
"$work/venv/bin/python" -m pip install --quiet "$wheel"

cp "$repo/scripts/wheel_smoke.py" "$work/"
cd "$work"
"$work/venv/bin/python" -I wheel_smoke.py
