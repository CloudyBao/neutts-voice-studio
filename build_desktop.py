"""Build a desktop bundle on the current operating system."""

from pathlib import Path
import sys

import PyInstaller.__main__


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    args = [
        str(root / "studio.py"), "--name", "NeuTTS Voice Studio",
        "--onedir", "--windowed", "--noconfirm",
        "--collect-all", "neutts",
        "--copy-metadata", "neutts",
    ]
    if sys.platform == "darwin":
        args += ["--osx-bundle-identifier", "io.github.cloudybao.neutts-voice-studio"]
    PyInstaller.__main__.run(args)
