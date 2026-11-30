"""Measure tablet cursor lead over a moving marker or a native Windows caption drag."""
import argparse, ctypes as ct, json, statistics, subprocess, tempfile, threading, time, tkinter as tk, uuid
from ctypes import wintypes
from pathlib import Path
import av

def run(args):
    u=ct.windll.user32
    u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    left=args.left+100; scale=2800/args.width
    saved=wintypes.POINT();u.GetCursorPos(ct.byref(saved))
    win=tk.Tk();win.overrideredirect(True)
    win.geometry("1800x340+0+0")
    canvas=tk.Canvas(win,bg="#386698",bd=0,highlightthickness=0,cursor="arrow")
    canvas.pack(fill="both",expand=True)
    mark=canvas.create_rectangle(0,180,16,212,fill="white",outline="")
    win.update()
    u.GetAncestor.argtypes=[ct.c_void_p,ct.c_uint];u.GetAncestor.restype=ct.c_void_p
    u.SetWindowPos.argtypes=[ct.c_void_p,ct.c_void_p]+[ct.c_int]*4+[ct.c_uint]
    if not u.SetWindowPos(u.GetAncestor(win.winfo_id(),2),-1,left,450,1800,340,0x10):raise ct.WinError()
    win.update()
    if canvas.winfo_rootx()!=left: raise RuntimeError("patch misplaced")
    drag_thread=None
    if args.drag_window:
        # Keep the uniform backdrop fixed. The white stripe belongs to a
        # second HWND, moved by the native caption-drag loop.
        canvas.delete(mark)
        popup=tk.Toplevel(win)
        popup.overrideredirect(True)
        patch=tk.Canvas(popup,bg="#386698",highlightthickness=0,bd=0,cursor="arrow")
        patch.pack(fill="both",expand=True)
        patch.create_rectangle(40,110,56,142,fill="white",outline="")
        if args.large_window:
            for row in range(12):
                patch.create_text(28,205+row*32,anchor="w",fill="#c5d4ea",
                                  text=f"ScreenBridge     Window drag verification     {row+1:02d}")
        popup.update()
        hwnd=u.GetAncestor(popup.winfo_id(),2)
        patch_width,patch_height=(960,640) if args.large_window else (180,180)
        if not u.SetWindowPos(hwnd,-1,left+40,520,patch_width,patch_height,0):raise ct.WinError()
        popup.update()
        # Give the test patch native non-client hit testing on its client HWND.
        wndproc=ct.WINFUNCTYPE(ct.c_ssize_t,ct.c_void_p,ct.c_uint,ct.c_size_t,ct.c_ssize_t)
        u.CallWindowProcW.argtypes=[ct.c_void_p,ct.c_void_p,ct.c_uint,ct.c_size_t,ct.c_ssize_t]
        u.CallWindowProcW.restype=ct.c_ssize_t
        u.SetWindowLongPtrW.argtypes=[ct.c_void_p,ct.c_int,ct.c_void_p]
        u.SetWindowLongPtrW.restype=ct.c_void_p
        hooks={}
        @wndproc
        def hit_test(handle,message,wparam,lparam):
            # WM_NCHITTEST: children pass through to the wrapper's caption.
            if message==0x84:
                return 2 if handle==hwnd else -1
            return u.CallWindowProcW(hooks[handle],handle,message,wparam,lparam)
        for handle in set((hwnd,popup.winfo_id(),patch.winfo_id())):
            hooks[handle]=u.SetWindowLongPtrW(handle,-4,hit_test)
            if not hooks[handle]:raise ct.WinError()
        u.WindowFromPoint.argtypes=[wintypes.POINT]
        u.WindowFromPoint.restype=ct.c_void_p
    speed=900
    start=time.perf_counter()
    finish=threading.Event()
    rows=[];errors=[];unmatched=[];host_offsets=[]
    drag_restarts=0
    def draw():
        x=80+int((time.perf_counter()-start)*speed)%1600
        u.SetCursorPos(left+x,550)
        canvas.coords(mark,x,180,x+16,212)
        if not finish.is_set():win.after(4,draw)
        else:win.quit()
    def move_window():
        u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        nonlocal drag_restarts
        pressed=False
        try:
            x=left+80
            u.SetCursorPos(x,550)
            if u.GetAncestor(u.WindowFromPoint(wintypes.POINT(x,550)),2)!=hwnd:
                raise RuntimeError("test window does not own the drag hotspot")
            u.mouse_event(2,0,0,0,0)
            pressed=True
            time.sleep(.15)
            begin=time.perf_counter()
            verified=False
            next_check=0.2
            misses=0
            while not finish.is_set():
                elapsed=time.perf_counter()-begin
                travel=int(elapsed*speed)
                # The lag probe needs a known signed velocity. For cadence,
                # reverse at the edge so the HWND never teleports across the desktop.
                offset=1600-abs(travel%3200-1600) if args.cadence_seconds else travel%1600
                u.SetCursorPos(x+offset,550)
                if not verified and elapsed>.35:
                    rect=wintypes.RECT()
                    if not u.GetWindowRect(ct.c_void_p(hwnd),ct.byref(rect)) or rect.left<left+200:
                        raise RuntimeError("Windows caption drag did not move the test window")
                    verified=True
                if elapsed>=next_check:
                    next_check=elapsed+.05
                    rect=wintypes.RECT()
                    if not u.GetWindowRect(ct.c_void_p(hwnd),ct.byref(rect)):raise ct.WinError()
                    host_offset=(x+offset)-(rect.left+40)
                    if 160<offset<1440:
                        # A caption move can end even while the test is driving
                        # the cursor. Re-grab only the test HWND, and invalidate
                        # any screenshot whose acquisition spanned that recovery.
                        misses=misses+1 if abs(host_offset)>100 else 0
                        if misses==3:
                            if args.cadence_seconds:
                                raise RuntimeError("native caption move was interrupted during cadence sampling")
                            drag_restarts+=1
                            if drag_restarts>5:raise RuntimeError("Windows repeatedly ended the test caption move")
                            u.mouse_event(4,0,0,0,0)
                            pressed=False
                            time.sleep(.08)
                            if not u.SetWindowPos(hwnd,-1,left+40,520,0,0,0x11):raise ct.WinError()
                            u.SetCursorPos(x,550)
                            time.sleep(.08)
                            if u.GetAncestor(u.WindowFromPoint(wintypes.POINT(x,550)),2)!=hwnd:
                                raise RuntimeError("test window lost the drag hotspot")
                            u.mouse_event(2,0,0,0,0)
                            pressed=True
                            time.sleep(.1)
                            begin=time.perf_counter()
                            next_check=.2
                            misses=0
                        elif not misses:
                            host_offsets.append(host_offset)
                time.sleep(.004)
        except Exception as exc:
            errors.append(exc)
            finish.set()
        finally:
            if pressed:u.mouse_event(4,0,0,0,0)
    def check_finished():
        if finish.is_set():win.quit()
        else:win.after(50,check_finished)
    cadence={}
    def sample_drag_cadence():
        from sample_surface_timing import read_records
        try:
            time.sleep(2)
            previous=read_records(args.hdc,args.target)
            begin_ns=time.perf_counter_ns()
            start=max(b for _,b in previous)
            end=start
            ticks={start}
            deadline=time.monotonic()+args.cadence_seconds+12
            while end-start < args.cadence_seconds*1_000_000_000:
                if finish.is_set():return
                if time.monotonic()>deadline:raise RuntimeError("insufficient desktop Surface updates during drag")
                time.sleep(.65)
                records=read_records(args.hdc,args.target)
                if records.isdisjoint(previous):raise RuntimeError("discontinuous Surface history")
                ticks.update(b for _,b in records if b>start)
                previous=records
                end=max(ticks)
            times=sorted(ticks)
            gaps=[(b-a)/1e6 for a,b in zip(times,times[1:])]
            cadence.update(host_window_qpc_ns=[begin_ns,time.perf_counter_ns()],
                           surface_updates=len(gaps),duration_s=(end-start)/1e9,
                           surface_fps=len(gaps)*1e9/(end-start),
                           p99_ms=statistics.quantiles(gaps,n=100)[98],max_ms=max(gaps),
                           intervals_over_25ms=sum(gap>25 for gap in gaps))
        except Exception as exc:errors.append(exc)
        finally:finish.set()
    def sample():
        remote='/data/local/tmp/sb-cursor-lead-'+uuid.uuid4().hex+'.jpeg'
        def hdc(*cmd):
            out=subprocess.check_output([args.hdc,'-t',args.target,*cmd],timeout=10)
            if b'[Fail' in out:raise RuntimeError('HDC capture failed')
        try:
            time.sleep(2)
            with tempfile.TemporaryDirectory() as temp:
                f=Path(temp)/'panel.jpeg'
                for _ in range(args.count):
                    if finish.is_set():break
                    generation=drag_restarts
                    hdc('shell','snapshot_display','-f',remote)
                    hdc('file','recv',remote,str(f))
                    if generation!=drag_restarts:
                        unmatched.append("Windows caption move restarted during capture")
                        continue
                    with av.open(str(f)) as media:
                        frame=next(media.decode(video=0)).reformat(format='gray')
                    if (frame.width,frame.height)!=(2800,1840):raise RuntimeError('unexpected panel mode')
                    plane=frame.planes[0];pixels=memoryview(plane);stride=plane.line_size
                    def bright(y):
                        line=pixels[y*stride:(y+1)*stride]
                        return [x for x in range(round(135*scale),round(1840*scale)) if line[x]>195]
                    marker=bright(round(641*scale))
                    arrow=[]
                    for y in range(round(550*scale),round(571*scale),2):arrow.extend(bright(y))
                    if not marker or not arrow:
                        unmatched.append("missing marker" if not marker else "missing pointer")
                        continue
                    # A 16-source-pixel stripe should be a single bright region.
                    # Disallow unrelated bright desktop content in the scan line.
                    span=(max(marker)-min(marker)+1)/scale
                    if not 10<=span<=22 or len(marker)<(max(marker)-min(marker)+1)*.8:
                        unmatched.append("ambiguous video marker")
                        continue
                    spread=max(arrow)-min(arrow)
                    if spread>70:
                        unmatched.append("multiple pointer regions")
                        continue
                    # White arrow interior begins a few pixels to the right of the hotspot.
                    lead_px=(min(arrow)-min(marker))/scale
                    if abs(lead_px)>400:
                        unmatched.append(f"outside motion window {lead_px:g}px; marker {min(marker)}..{max(marker)} ({len(marker)} pixels), arrow {min(arrow)}..{max(arrow)}")
                        continue
                    rows.append(dict(lead_source_px=lead_px,lead_ms=lead_px/speed*1000))
        except Exception as exc:errors.append(exc)
        finally:
            try:hdc('shell','rm','-f',remote)
            finally:finish.set()
    t=threading.Thread(target=sample_drag_cadence if args.cadence_seconds else sample,daemon=True)
    try:
        t.start()
        if args.drag_window:
            drag_thread=threading.Thread(target=move_window)
            drag_thread.start()
            check_finished()
        else:draw()
        win.mainloop()
        t.join()
        if errors:raise errors[0]
        if cadence:
            cadence.update(motion="bidirectional caption drag",window_size=[patch_width,patch_height],
                           source_width=args.width,source_left=args.left,
                           source_speed_px_s=speed)
            args.output.write_text(json.dumps(cadence,indent=2))
            print(cadence)
            return
        if args.drag_window and host_offsets:
            print("Windows cursor minus window marker (pixels), median/p95:",
                  statistics.median(host_offsets),statistics.quantiles(host_offsets,n=100)[94])
        if len(rows)<args.count//2:raise RuntimeError(f'only {len(rows)} matched pointer/marker pairs: {unmatched}')
        r=dict(motion="caption drag" if args.drag_window else "canvas marker",source_width=args.width,source_left=args.left,source_speed_px_s=speed,requested=args.count,matched=len(rows),unmatched=unmatched,samples=rows,
               median_lead_ms=statistics.median(x['lead_ms'] for x in rows))
        if args.drag_window:
            r['window_size']=[patch_width,patch_height]
            r['host_drag_restarts']=drag_restarts
            if host_offsets:
                r['host_follow_median_px']=statistics.median(host_offsets)
                r['host_follow_p95_px']=statistics.quantiles(host_offsets,n=100)[94]
        args.output.write_text(json.dumps(r,indent=2));print(r['matched'],r['median_lead_ms'])
    finally:
        finish.set()
        if drag_thread:drag_thread.join()
        u.SetCursorPos(saved.x,saved.y)
        if args.drag_window:
            for handle,original in hooks.items():u.SetWindowLongPtrW(handle,-4,original)
        win.destroy()
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('hdc');p.add_argument('target');p.add_argument('output',type=Path);p.add_argument('--count',type=int,default=18)
    p.add_argument("--width",type=int,choices=(2100,2800),default=2100)
    p.add_argument("--left",type=int,default=-2100)
    p.add_argument("--drag-window",action="store_true",help="measure an actual Windows caption drag")
    p.add_argument("--large-window",action="store_true",help="drag a 960x640 text window")
    p.add_argument("--cadence-seconds",type=int,default=0,help="sample Surface updates during the caption drag")
    args=p.parse_args()
    if args.large_window and not args.drag_window:p.error("--large-window requires --drag-window")
    if args.cadence_seconds and (not args.drag_window or args.cadence_seconds<3):
        p.error("drag cadence requires --drag-window and at least 3 seconds")
    run(args)


