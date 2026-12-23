#!/bin/bash
# Gera o PoE2AutoFlask.app num Mac (alternativa ao GitHub Actions)
set -e
cd "$(dirname "$0")"
python3 -m pip install --upgrade pyinstaller mss numpy pillow \
  pyobjc-framework-Quartz pyobjc-framework-Cocoa pyobjc-framework-ApplicationServices
python3 -m PyInstaller --noconfirm --clean --windowed \
  --name PoE2AutoFlask --osx-bundle-identifier com.lucjedi.poe2autoflask \
  poe2_autoflask_mac.py
echo "Pronto: dist/PoE2AutoFlask.app"
