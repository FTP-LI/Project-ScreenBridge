"""Check cursor-only updates on a static patch of the left-hand 2100x1380 tablet desktop."""
import argparse
import ctypes as ct
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import tempfile
import time
import tkinter as tk
import uuid

import av


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("hdc")
    p.add_argument("target")
    p.add_argument("output", type=Path)
    args = p.parse_args()
    u = ct.windll.user32
    u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    saved = wintypes.POINT()
    if not u.GetCursorPos(ct.byref(saved)):
        raise ct.WinError()
    win = tk.Tk()
    win.withdraw()
    win.overrideredirect(True)
    win.configure(bg="#386698", cursor="arrow")
    win.geometry("600x400+0+0")
    win.update_idletasks()
    win.deiconify()
    win.update()
    u.GetAncestor.argtypes = [ct.c_void_p, ct.c_uint]
    u.GetAncestor.restype = ct.c_void_p
    u.SetWindowPos.argtypes = [ct.c_void_p, ct.c_void_p] + [ct.c_int]*4 + [ct.c_uint]
    remote = "/data/local/tmp/screenbridge-cursor-" + uuid.uuid4().hex + ".jpeg"
    def hdc(*cmd):
        r = subprocess.run([args.hdc, "-t", args.target, *cmd], capture_output=True, check=True, timeout=10)
        if b"[Fail" in r.stdout:
            raise RuntimeError(r.stdout.decode(errors="replace"))
    def move(x, y):
        point = wintypes.POINT()
        if not u.SetCursorPos(x,y) or not u.GetCursorPos(ct.byref(point)) or (point.x,point.y) != (x,y):
            raise RuntimeError("cursor position mismatch")
    try:
        if not u.SetWindowPos(u.GetAncestor(win.winfo_id(),2), -1, -1500, 400, 600, 400, 0x10):
            raise ct.WinError()
        win.update()
        if (win.winfo_rootx(), win.winfo_rooty()) != (-1500,400):
            raise RuntimeError("test patch misplaced")
        points = [(-1400,500),(-1100,650)]
        with tempfile.TemporaryDirectory() as folder:
            samples = []
            for x,y in [(-1250,740), *points]:
                move(x,y)
                win.update()
                time.sleep(1)
                hdc("shell","snapshot_display","-f",remote)
                local = Path(folder)/"panel.jpeg"
                hdc("file","recv",remote,str(local))
                with av.open(str(local)) as media:
                    frame = next(media.decode(video=0)).reformat(format="rgb24")
                if (frame.width,frame.height) != (2800,1840):
                    raise RuntimeError("unexpected tablet mode")
                plane = frame.planes[0]
                pixels = memoryview(plane)
                patches = []
                for px,py in points:
                    cx,cy = round((px+2100)*4/3),round(py*4/3)
                    patch = []
                    for row in range(cy-8,cy+64):
                        start = row*plane.line_size+(cx-8)*3
                        patch.extend(pixels[start:start+72*3])
                    patches.append(patch)
                samples.append(patches)
        result = []
        for i in range(2):
            base = samples[0][i]
            rgb = [sum(base[c::3])/len(base[c::3]) for c in range(3)]
            if max(abs(v-b) for v,b in zip(rgb,(56,102,152))) > 25:
                raise RuntimeError("tablet does not show calibration background")
            def changed(patch):
                return sum(max(abs(a-b) for a,b in zip(base[k:k+3],patch[k:k+3])) > 55
                           for k in range(0,len(base),3))
            result.append(dict(source=list(points[i]),background_rgb=rgb,
                               cursor_present_pixels=changed(samples[i+1][i]),
                               cursor_elsewhere_pixels=changed(samples[2-i][i])))
        passed = all(r["cursor_present_pixels"] >= 30 and r["cursor_elsewhere_pixels"] < 15 for r in result)
        args.output.write_text(json.dumps(dict(positions=result,passed=passed),indent=2))
        print(result)
        if not passed:
            raise RuntimeError("cursor movement not reproduced on tablet")
    finally:
        u.SetCursorPos(saved.x,saved.y)
        win.destroy()
        hdc("shell","rm","-f",remote)


if __name__ == "__main__":
    main()
