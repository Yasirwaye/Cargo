"""Build the Windows program and its installer.   python build_executable.py     (CI does this: .github/workflows/build.yml)

Windows: dist/LabuuhCargo-Setup-<version>.exe     (needs Inno Setup)
"""
import importlib.metadata
import platform
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import config

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
NAME = "Labuuh Cargo"
SEPARATOR = ";" if platform.system() == "Windows" else ":"
LICENSES = ROOT / "build" / "licenses"
DATA = [("database/*.sql", "database"), ("database/upgrades/*.sql", "database/upgrades"), ("printing/fonts", "printing/fonts"), ("cloud/rules.json", "cloud"), ("ui/styles/icons", "ui/styles/icons"), ("build/licenses", "licenses")]
QT_PACKAGES = {"pyside6-essentials", "shiboken6"}   # their licence is in licenses/, not in the packages


def run(*command) -> None:
    subprocess.run([str(part) for part in command], cwd=ROOT, check=True)


def collect_licenses() -> None:
    """Put the licence of every library in the app in one folder. Stops the build if one is missing."""
    from packaging.requirements import Requirement

    shutil.copytree(ROOT / "licenses", LICENSES)
    python = [Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE.txt"]
    shutil.copy(next(path for path in python if path.exists()), LICENSES / "Python.txt")
    lines = (ROOT / "requirements.txt").read_text().splitlines()
    waiting, done = [line for line in lines if line.strip() and not line.startswith("#")], set()
    while waiting:
        needed = Requirement(waiting.pop())
        name = needed.name.lower().replace("_", "-")
        if name in done or (needed.marker and not needed.marker.evaluate({"extra": ""})):
            continue
        done.add(name)
        package = importlib.metadata.distribution(name)
        waiting += package.requires or []
        texts = [Path(package.locate_file(file)).read_text(encoding="utf-8", errors="replace")
                 for file in package.files or [] if file.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE"))
                 and file.suffix not in (".py", ".pyc")]
        if name not in QT_PACKAGES:
            if not texts:
                sys.exit(f"Not built: no licence text was found for {name}.")
            (LICENSES / f"{name}.txt").write_text(f"{name} {package.version}\n\n" + "\n\n".join(texts), encoding="utf-8")


def build_app() -> None:
    for folder in (ROOT / "build", DIST):
        shutil.rmtree(folder, ignore_errors=True)
    collect_licenses()
    command = [sys.executable, "-m", "PyInstaller", "--name", NAME, "--windowed", "--noconfirm", "--clean", "--specpath", ROOT / "build",
               "--paths", ROOT, "--hidden-import", "PySide6.QtSvg", "--collect-all", "sqlcipher3", "--exclude-module", "tkinter"]
    for source, target in DATA:
        command += ["--add-data", f"{ROOT / source}{SEPARATOR}{target}"]
    command += ["--icon", ROOT / "ui" / "styles" / "icons" / "app.ico"]
    run(*command, ROOT / "app.py")


def build_windows_installer() -> None:
    found = shutil.which("iscc") or next((path for folder in (r"C:\Program Files (x86)", r"C:\Program Files")
                                          for path in Path(folder).glob("Inno Setup */ISCC.exe")), None)
    if not found:
        sys.exit("Not built: Inno Setup is not installed.")
    run(found, f"/DVersion={config.APP_VERSION}", ROOT / "deploy" / "installer.iss")


def main() -> None:
    build_app()
    if platform.system() == "Windows":
        build_windows_installer()
    print("Ready:", *(p.name for p in DIST.iterdir()))


if __name__ == "__main__":
    main()
