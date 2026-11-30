"""Bundle a built Windows distribution and a signed HarmonyOS application for transfer."""
import argparse
import os
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("windows", "hap", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    for relative in ("drivers/bootstrap/ScreenBridgeBootstrap.inf", "drivers/accessory/ScreenBridgeUsb.inf",
                     "drivers/display/ScreenBridgeIdd.inf", "ScreenBridgeIddHost.exe", "runtime/python.exe",
                     "Install-ScreenBridge.cmd", "ScreenBridgeFrameReader.dll", "ScreenBridgeDuplicationReader.dll",
                     "Install-UserFiles.ps1", "VC_redist.x64.exe", "CursorFreeCapture.dll", "apps/windows/helper/cursor_sender.py", "ScreenBridgeLayout.exe"):
        if not (args.windows / relative).is_file():
            parser.error(f"Missing Windows package component: {relative}")
    if not args.hap.is_file() or not args.hap.name.endswith("-signed.hap"):
        parser.error("Supply the signed application built by DevEco Studio")
    for inf in args.windows.glob("drivers/*/*.inf"):
        catalog = inf.with_suffix(".cat").resolve(strict=True)
        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "if ((Get-AuthenticodeSignature -LiteralPath $env:SB_PACKAGE_CAT).Status "
                        "-ne 'Valid') { exit 1 }"], check=True,
                       env={**{k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
                            "SB_PACKAGE_CAT": str(catalog)})
    root = Path(__file__).resolve().parents[2]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.output, "x", ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(args.windows.rglob("*")):
            if (path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
                    and path.relative_to(args.windows).parts[0] != "submission"):
                archive.write(path, Path("Windows") / path.relative_to(args.windows))
        archive.write(args.hap, "HarmonyOS/entry-default-signed.hap")
        archive.write(root / "docs/PACKAGE_GUIDE.md", "使用说明.md")
        archive.writestr("Install.cmd", '@echo off\r\ncall "%~dp0Windows\\Install-ScreenBridge.cmd"\r\n')
    with ZipFile(args.output) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError(f"Archive verification failed: {bad}")


if __name__ == "__main__":
    main()

