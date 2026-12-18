#!/usr/bin/env python3
"""Збирає пакет Lambda у functions/build/ (код + залежності).

Запускати перед `terraform apply`:   python functions/build.py
Працює однаково на Windows / macOS / Linux. boto3 уже є в середовищі Lambda.
"""
import shutil
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
build = root / "build"

if build.exists():
    shutil.rmtree(build)
build.mkdir()

subprocess.check_call([
    sys.executable, "-m", "pip", "install",
    "--requirement", str(root / "requirements.txt"),
    "--target", str(build),
    "--upgrade", "--no-compile", "--quiet",
])
for src in (root / "src").glob("*.py"):
    shutil.copy(src, build / src.name)

print("Built %d source files + dependencies into %s" % (len(list((root / "src").glob("*.py"))), build))
