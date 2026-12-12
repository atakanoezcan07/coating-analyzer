#!/bin/sh
# Builds dist/CoatingAnalyzer.app and dist/CoatingAnalyzer-macos.zip (run on a Mac)
set -e
cd "$(dirname "$0")/.."
command -v uv >/dev/null || { echo "Install uv first: curl -LsSf https://astral.sh/uv/install.sh | sh"; exit 1; }
[ -d .venv ] || uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/pyinstaller --noconfirm --clean coating_analyzer.spec
rm -rf dist/CoatingAnalyzer                      # keep only the .app
ditto -c -k --keepParent dist/CoatingAnalyzer.app dist/CoatingAnalyzer-macos.zip
echo "Done: dist/CoatingAnalyzer.app"
echo "Unsigned app: the first time, right-click it and choose Open."
