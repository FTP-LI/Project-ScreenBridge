"""Draw numbered test frames on a specified Windows extended display."""
import argparse
import atexit
import ctypes
import json
import time
import tkinter as tk
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
parser.add_argument("--left", type=int, required=True)
parser.add_argument("--top", type=int, default=0)
parser.add_argument("--width", type=int, default=1920)
parser.add_argument("--height", type=int, default=1080)
parser.add_argument("--seconds", type=int, default=45)
parser.add_argument("--fps", type=int, choices=(30, 60, 90), default=30)
parser.add_argument("--precise-timer", action="store_true", help="request 1ms timer resolution for the pattern generator")
args = parser.parse_args()
if not 0 < args.seconds * args.fps <= 4096:
    parser.error("duration exceeds the 12-bit frame identifier range")
ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
if args.precise_timer:
    if ctypes.windll.winmm.timeBeginPeriod(1):
        raise RuntimeError("could not request 1ms timer resolution")
    atexit.register(ctypes.windll.winmm.timeEndPeriod, 1)
window = tk.Tk()
window.overrideredirect(True)
window.geometry(f"{args.width}x{args.height}+0+0")
canvas = tk.Canvas(window, bg="#14364f", highlightthickness=0)
canvas.pack(fill="both", expand=True)
label = canvas.create_text(960, 280, text="", font=("Consolas", 98), fill="white")
# Pilot bits and complemented copies allow the receiver to reject mixed frames.
cells = [canvas.create_rectangle(160 + col*100, 430 + row*170,
                                 250 + col*100, 560 + row*170, outline="")
         for row in range(2) for col in range(16)]
drawn = []
canvas.scale("all", 0, 0, args.width / 1920, args.height / 1080)
window.update()
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
user32.GetAncestor.restype = ctypes.c_void_p
hwnd = user32.GetAncestor(window.winfo_id(), 2)
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
if not user32.SetWindowPos(hwnd, -1, args.left, args.top, args.width, args.height, 0x0010):
    raise ctypes.WinError()
window.update()
if (canvas.winfo_rootx(), canvas.winfo_rooty()) != (args.left, args.top):
    raise RuntimeError("test pattern is outside the requested desktop position")
start = time.perf_counter_ns()

def draw():
    now = time.perf_counter_ns()
    elapsed = now-start
    if elapsed >= args.seconds * 1_000_000_000:
        window.destroy()
        return
    number = elapsed * args.fps // 1_000_000_000
    if not drawn or drawn[-1][0] != number:
        bits = [1, 0] + [(number >> bit) & 1 for bit in range(12)] + [0, 1]
        for item, value in zip(cells, bits + [1-b for b in bits]):
            canvas.itemconfigure(item, fill="white" if value else "black")
        canvas.itemconfigure(label, text=f"ScreenBridge  {number:04d}")
        canvas.update_idletasks()
        drawn.append([number,time.perf_counter_ns()])
    window.after(3, draw)

draw()
window.mainloop()
args.output.write_text(json.dumps(drawn), encoding="utf8")
