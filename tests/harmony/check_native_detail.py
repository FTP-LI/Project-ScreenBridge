"""Test single-pixel detail through the native 2800x1840 desktop path."""
import argparse
import ctypes as ct
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
import tkinter as tk
import uuid

import av

def read_text_patch(canvas, width, height):
    """Read the Windows raster of the test text, including its actual font hinting."""
    user, gdi = ct.windll.user32, ct.windll.gdi32
    handle = ct.c_void_p
    user.GetDC.argtypes = [handle]
    user.GetDC.restype = handle
    user.ReleaseDC.argtypes = [handle, handle]
    gdi.CreateCompatibleDC.argtypes = [handle]
    gdi.CreateCompatibleDC.restype = handle
    gdi.CreateCompatibleBitmap.argtypes = [handle, ct.c_int, ct.c_int]
    gdi.CreateCompatibleBitmap.restype = handle
    gdi.SelectObject.argtypes = [handle, handle]
    gdi.SelectObject.restype = handle
    gdi.BitBlt.argtypes = [handle, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
                           handle, ct.c_int, ct.c_int, ct.c_uint]
    gdi.GetPixel.argtypes = [handle, ct.c_int, ct.c_int]
    gdi.DeleteObject.argtypes = gdi.DeleteDC.argtypes = [handle]
    hwnd = canvas.winfo_id()
    source = user.GetDC(hwnd)
    dc = gdi.CreateCompatibleDC(source)
    bitmap = gdi.CreateCompatibleBitmap(source, width, height)
    previous = gdi.SelectObject(dc, bitmap)
    try:
        if not gdi.BitBlt(dc, 0, 0, width, height, source, 10, 155, 0x00CC0020):
            raise ct.WinError()
        pixels = [gdi.GetPixel(dc, x, y) for y in range(height) for x in range(width)]
        return [((color & 255)*54 + ((color >> 8) & 255)*183 + ((color >> 16) & 255)*19)//256
                for color in pixels]
    finally:
        gdi.SelectObject(dc, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
        user.ReleaseDC(hwnd, source)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("hdc")
    p.add_argument("target")
    p.add_argument("output", type=Path)
    p.add_argument("--left", type=int, required=True)
    args = p.parse_args()
    u = ct.windll.user32
    u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    win = tk.Tk()
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry("320x200+0+0")
    canvas = tk.Canvas(win, bg="#555555", bd=0, highlightthickness=0)
    canvas.pack(fill="both",expand=True)
    for i in range(96):
        c = "white" if i % 2 else "black"
        canvas.create_line(32+i,32,32+i,128,fill=c)
        canvas.create_line(160,32+i,256,32+i,fill=c)
    canvas.create_rectangle(5,148,312,183,fill="white",outline="")
    canvas.create_text(10,155,anchor="nw",font=("Segoe UI",-12),fill="black",
                       text="ScreenBridge 2800 x 1840   AaBb 0123456789")
    remote = "/data/local/tmp/sb-native-detail-"+uuid.uuid4().hex+".jpeg"
    def hdc(*command):
        msg = subprocess.check_output([args.hdc,"-t",args.target,*command],timeout=10)
        if b"[Fail" in msg:
            raise RuntimeError("tablet capture failed")
    try:
        win.update()
        u.GetAncestor.argtypes=[ct.c_void_p,ct.c_uint]
        u.GetAncestor.restype=ct.c_void_p
        u.SetWindowPos.argtypes=[ct.c_void_p,ct.c_void_p]+[ct.c_int]*4+[ct.c_uint]
        if not u.SetWindowPos(u.GetAncestor(win.winfo_id(),2),-1,args.left+900,450,320,200,0x10):
            raise ct.WinError()
        win.update()
        assert (canvas.winfo_rootx(),canvas.winfo_rooty()) == (args.left+900,450)
        time.sleep(1.5)
        text_width,text_height=285,21
        reference=read_text_patch(canvas,text_width,text_height)
        hdc("shell","snapshot_display","-f",remote)
        with tempfile.TemporaryDirectory() as temp:
            f=Path(temp)/"panel.jpeg"
            hdc("file","recv",remote,str(f))
            with av.open(str(f)) as media:
                frame=next(media.decode(video=0)).reformat(format="gray")
            assert (frame.width,frame.height) == (2800,1840)
            plane=frame.planes[0]
            pix=memoryview(plane)
            results={}
            for axis in ("vertical","horizontal"):
                values=[]
                for i in range(4,92):
                    x,y=(932+i,520) if axis=="vertical" else (1100,482+i)
                    values.append(pix[y*plane.line_size+x])
                correct=sum(a>145 if i%2 else a<110 for i,a in enumerate(values))
                results[axis]=dict(correct=correct,total=len(values),
                                   median_white=statistics.median(values[1::2]),
                                   median_black=statistics.median(values[::2]))
            report=dict(mode=[2800,1840],left=args.left,samples=results)
            actual=[pix[(605+y)*plane.line_size+910+x] for y in range(text_height) for x in range(text_width)]
            dark=[value for value,source in zip(actual,reference) if source<=64]
            light=[value for value,source in zip(actual,reference) if source>=192]
            if len(dark)<50 or len(light)<50:raise RuntimeError("Windows text raster is missing")
            report["text_12px"]=dict(dark_total=len(dark),dark_correct=sum(x<128 for x in dark),
                                     light_total=len(light),light_correct=sum(x>=128 for x in light))
            args.output.write_text(json.dumps(report,indent=2))
            print(report)
            text=report["text_12px"]
            if (text["dark_correct"] < .99*text["dark_total"] or
                    text["light_correct"] < .99*text["light_total"]):
                raise RuntimeError("12-pixel text contrast mismatch")
            if not all(r["correct"]==r["total"] for r in results.values()):
                raise RuntimeError("single-pixel pattern mismatch")
    finally:
        win.destroy()
        hdc("shell","rm","-f",remote)

if __name__=="__main__":
    main()
