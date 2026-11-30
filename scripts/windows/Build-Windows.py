"""Build the x64 development helper and unsigned driver packages, entirely offline."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
KIT_VERSION = "10.0.26100.0"
INPUTS = {
    "python-3.12.10-embed-amd64.zip": "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3",
    "av-16.1.0-cp312-cp312-win_amd64.whl": "f49243b1d27c91cd8c66fdba90a674e344eb8eb917264f36117bf2b6879118fd",
    "pyusb-1.3.1-py3-none-any.whl": "bf9b754557af4717fe80c2b07cc2b923a9151f5c08d17bdb5345dac09d6a0430",
}


def toolchain(cache):
    env = os.environ.copy()
    if cache is None:
        kit = Path(env.get("WindowsSdkDir", r"C:\Program Files (x86)\Windows Kits\10"))
        return env, kit
    # These are extracted Microsoft VS 2022 v143 VSIX and SDK/WDK NuGet packages.
    def msvc(suffix, subdir):
        paths = list(cache.glob(f"Microsoft.VC.14.44.17.14.{suffix}.base/Contents/VC/Tools/MSVC/14.44.35207/{subdir}"))
        if len(paths) != 1:
            raise FileNotFoundError(f"missing MSVC component: {suffix}/{subdir}")
        return paths[0]

    kit = cache / "microsoft.windows.wdk.x64/c"
    sdk = cache / "microsoft.windows.sdk.cpp/c/Include" / KIT_VERSION
    sdk_lib = cache / "microsoft.windows.sdk.cpp.x64/c"
    inc = kit / "Include" / KIT_VERSION
    lib = kit / "Lib" / KIT_VERSION / "um/x64"
    env["PATH"] = str(msvc("Tools.HostX64.TargetX64", "bin/Hostx64/x64")) + os.pathsep + env["PATH"]
    env["INCLUDE"] = os.pathsep.join(map(str, [msvc("CRT.Headers", "include"), sdk/"um", sdk/"shared",
                                              sdk/"ucrt", sdk/"winrt", sdk/"cppwinrt", kit/"Include/wdf/umdf/2.25",
                                              inc/"um/iddcx/1.6", inc/"um", inc/"shared"]))
    env["LIB"] = os.pathsep.join(map(str, [msvc("CRT.x64.Desktop", "lib/x64"),
                                         msvc("CRT.x64.Store", "lib/x64"), sdk_lib/"um/x64", sdk_lib/"ucrt/x64",
                                         kit/"Lib/wdf/umdf/x64/2.25", lib/"iddcx/1.6", lib]))
    return env, kit


def create_submission(work, package, run):
    drivers = package / "drivers"
    files = {p.relative_to(drivers): p for p in drivers.rglob("*") if p.is_file()}
    files[Path("display/ScreenBridgeIdd.pdb")] = work / "ScreenBridgeIdd.pdb"
    directives = [".OPTION EXPLICIT", ".Set Cabinet=on", ".Set Compress=on",
                  ".Set CompressionType=MSZIP", ".Set MaxDiskSize=0", ".Set MaxCabinetSize=0",
                  ".Set DiskDirectoryTemplate=cab", ".Set CabinetNameTemplate=ScreenBridge-x64.cab"]
    for relative, source in sorted(files.items()):
        directives.extend([f".Set DestinationDir={relative.parent}", f'"{source.relative_to(work)}"'])
    (work / "submission.ddf").write_text("\n".join(directives), encoding="ascii")
    run("makecab.exe", "/F", "submission.ddf")
    cab = work / "cab/ScreenBridge-x64.cab"
    extracted = work / "verify-cab"
    extracted.mkdir()
    run("expand.exe", cab, "-F:*", extracted)
    actual = {p.relative_to(extracted) for p in extracted.rglob("*") if p.is_file()}
    if actual != files.keys() or any((extracted / name).read_bytes() != src.read_bytes()
                                     for name, src in files.items()):
        raise ValueError("driver submission differs from the verified build inputs")
    (package / "submission").mkdir()
    cab.rename(package / "submission" / cab.name)


def build(inputs, output, cache, with_driver_submission=False):
    if output.exists():
        raise FileExistsError(f"choose a new output directory: {output}")
    env, kit = toolchain(cache)
    env["SCREENBRIDGE_DRIVER_SYMBOLS"] = "1" if with_driver_submission else "0"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="screenbridge-build-", dir=output.parent) as temp:
        work = Path(temp)
        package = work/"package"
        runtime = package/"runtime"
        package.mkdir()
        redist = inputs / "VC_redist.x64.exe"
        if hashlib.sha256(redist.read_bytes()).hexdigest() != "cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b":
            raise ValueError("expected Microsoft Visual C++ x64 runtime 14.44.35211.0")
        shutil.copy2(redist, package / redist.name)
        for name, digest in INPUTS.items():
            archive = inputs/name
            if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
                raise ValueError(f"unexpected SHA-256: {name}")
            with zipfile.ZipFile(archive) as z:
                z.extractall(runtime if name.endswith(".zip") else runtime/"packages")
        with (runtime/"python312._pth").open("a", encoding="utf8") as paths:
            paths.write("\npackages\n")
        def run(*args):
            subprocess.run(list(map(str, args)), cwd=work, env=env, check=True)

        # A relative path under our temporary directory avoids cmd path quoting
        # issues. Invoke the real script in place so its source-relative paths work.
        driver = ROOT/"drivers/windows"
        env["SCREENBRIDGE_DISPLAY_BUILD"] = str(driver/"display/Build-Display.cmd")
        (work/"build-native.cmd").write_text('@call "%SCREENBRIDGE_DISPLAY_BUILD%"\n', encoding="ascii")
        run("cmd.exe", "/d", "/c", "build-native.cmd")
        for name in ("ScreenBridgeFrameReader.dll", "ScreenBridgeDuplicationReader.dll", "CursorFreeCapture.dll", "ScreenBridgeIddHost.exe"):
            shutil.copy2(work/name, package/name)
        for relative in ("apps/windows/helper", "apps/windows/streaming", "shared/protocol", "prototypes/usb/host"):
            dest = package/relative
            dest.mkdir(parents=True)
            for source in (ROOT/relative).glob("*.py"):
                if not source.name.startswith("test_"):
                    shutil.copy2(source, dest/source.name)
        shutil.copy2(ROOT/"scripts/windows/Install-DisplayService.ps1", package)
        shutil.copy2(ROOT/"scripts/windows/Update-DisplayDriver.ps1", package)
        for setup in ("Install-ScreenBridge.cmd", "Install-ScreenBridge.ps1", "Install-UserFiles.ps1"):
            shutil.copy2(ROOT/"scripts/windows"/setup, package)
        compiler = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        run(compiler, "/nologo", "/target:winexe", "/optimize+",
            "/out:" + str(package/"ScreenBridgeLayout.exe"), ROOT/"apps/windows/layout/ScreenBridgeLayout.cs")
        shutil.copy2(ROOT/"scripts/windows/Enable-HelperAtLogon.ps1", package)
        shutil.copy2(ROOT/"LICENSE", package/"LICENSE")
        for folder, source in (("display", driver/"display/ScreenBridgeIdd.inf"),
                               ("accessory", driver/"usb/ScreenBridgeUsb.inf"),
                               ("bootstrap", driver/"usb/ScreenBridgeBootstrap.inf")):
            dest = package/"drivers"/folder
            dest.mkdir(parents=True)
            shutil.copy2(source, dest/source.name)
            if folder == "display":
                (dest/"UMDF").mkdir()
                shutil.copy2(work/"ScreenBridgeIdd.dll", dest/"UMDF/ScreenBridgeIdd.dll")
            for mode in ("/w", "/h"):
                run(kit/"tools"/KIT_VERSION/"x64/InfVerif.exe", mode, dest/source.name)
            run(kit/"bin"/KIT_VERSION/"x86/Inf2Cat.exe", "/driver:" + str(dest), "/os:10_GE_X64")
        (package/"ScreenBridgeHelper.cmd").write_text(
            '@echo off\n"%~dp0runtime\\python.exe" "%~dp0apps\\windows\\helper\\main.py" '
            '--components-dir "%~dp0." %*\n', encoding="ascii")
        run(runtime/"python.exe", "-B", package/"apps/windows/helper/main.py", "--help")
        run(runtime/"python.exe", "-B", "-c", "import av, usb.core; assert av.__version__ == '16.1.0'")
        if with_driver_submission:
            create_submission(work, package, run)
        package.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tool-cache", type=Path, help="extracted Microsoft packages instead of installed build tools")
    parser.add_argument("--with-driver-submission", action="store_true",
                        help="generate an unsigned driver submission CAB with matching symbols")
    args = parser.parse_args()
    build(args.inputs.resolve(), args.output.resolve(), args.tool_cache.resolve() if args.tool_cache else None,
          args.with_driver_submission)

