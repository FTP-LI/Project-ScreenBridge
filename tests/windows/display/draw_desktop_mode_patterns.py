"""Paint calibration marks on each available ScreenBridge desktop mode, then restore it."""
import argparse
import ctypes
import json
import re
import subprocess
import tkinter as tk
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("modes", nargs="+", help="for example 2100x1380@60")
    args = parser.parse_args()
    probe = str(args.probe.resolve(strict=True))

    def inspect():
        text = subprocess.check_output([probe], text=True)
        current = re.search(r"^current (\d+x\d+@\d+) position (-?\d+) (-?\d+)$", text, re.M)
        if not current:
            raise RuntimeError("extended desktop not available")
        return current[1], int(current[2]), int(current[3]), set(re.findall(r"^available (\S+)$", text, re.M))

    original, _, _, modes = inspect()
    if set(args.modes) - modes:
        parser.error("unavailable mode: " + ", ".join(sorted(set(args.modes) - modes)))
    ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    active = original
    try:
        for stage, mode in enumerate(args.modes):
            if active != mode:
                subprocess.run([probe, "--set", mode], check=True)
            active, x, y, _ = inspect()
            if active != mode:
                raise RuntimeError("display mode changed unexpectedly")
            w, h = map(int, mode.split("@")[0].split("x"))
            win = tk.Tk()
            try:
                win.withdraw()
                win.overrideredirect(True)
                win.geometry(f"{w}x{h}+0+0")
                canvas = tk.Canvas(win, bg="#293950", highlightthickness=0, bd=0)
                canvas.pack(fill="both", expand=True)
                colors = ("#f00000", "#00f000", "#0000f0", "#f0f000")
                edges = ((0,0,24,h), (w-24,0,w,h), (0,0,w,24), (0,h-24,w,h))
                for i, edge in enumerate(edges):
                    canvas.create_rectangle(*edge, fill=colors[(i+stage)%4], outline="")
                side = 96 + 4*stage
                left, top = (w-side)//2, (h-side)//2
                canvas.create_rectangle(left, top, left+side, top+side, fill="#f0f0f0", outline="")
                win.update_idletasks()
                win.deiconify()
                win.update_idletasks()
                win.update()
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                user32.GetAncestor.restype = ctypes.c_void_p
                hwnd = user32.GetAncestor(win.winfo_id(), 2)
                user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
                if not hwnd or not user32.SetWindowPos(hwnd, -1, x, y, w, h, 0x0010):
                    raise ctypes.WinError()
                win.update()
                if (canvas.winfo_rootx(), canvas.winfo_rooty(), canvas.winfo_width(), canvas.winfo_height()) != (x,y,w,h):
                    raise RuntimeError("drawing surface does not cover the extended display")
                win.after(800, lambda: publish(args.state, stage, w, h))
                win.after(9000, win.quit)
                win.mainloop()
            finally:
                win.destroy()
    finally:
        if original != active or inspect()[0] != original:
            subprocess.run([probe, "--set", original], check=True)


def publish(path, stage, width, height):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps([stage, width, height]), encoding="utf8")
    temp.replace(path)


if __name__ == "__main__":
    main()
