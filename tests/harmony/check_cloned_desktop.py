import ctypes as ct
import json,subprocess,sys,tempfile,time,tkinter as tk,uuid
from pathlib import Path
import av
import argparse
parser = argparse.ArgumentParser(description="Verify Windows clone content on the connected tablet")
parser.add_argument("topology_probe", type=Path, help="compiled check_clone_topology.cpp")
parser.add_argument("hdc")
parser.add_argument("target")
parser.add_argument("output", type=Path)
args = parser.parse_args()
hdc, target = args.hdc, args.target
def run(*args):
    b=subprocess.check_output([hdc,'-t',target,*args],timeout=8)
    if b'[Fail' in b:raise RuntimeError('tablet screenshot failed')
u=ct.windll.user32
u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
p=subprocess.Popen([str(args.topology_probe.resolve(strict=True))],stdout=subprocess.PIPE,text=True)
win=None
remote='/data/local/tmp/sb-clone-'+uuid.uuid4().hex+'.jpeg'
r={'topology':[],'samples':[]}
try:
    for i in range(3):
        line=p.stdout.readline().strip()
        r['topology'].append(line)
        if line!='clone-validate 0' and i==0:raise RuntimeError(line)
        if i==1 and line!='clone-apply 0':raise RuntimeError(line)
        if i==2 and line!='clone-paths 2 desktops 1':raise RuntimeError(line)
    w,h=u.GetSystemMetrics(0),u.GetSystemMetrics(1)
    r['primary']=[w,h]
    win=tk.Tk();win.overrideredirect(True);win.attributes('-topmost',True)
    win.geometry(f'400x400+{w//2-200}+{h//2-200}')
    canvas=tk.Canvas(win,width=400,height=400,bd=0,highlightthickness=0)
    canvas.pack()
    colors=['#f00000','#00f000','#0000f0','#f0f000']
    win.update()
    assert abs(canvas.winfo_rootx()+200-w//2)<=2
    assert abs(canvas.winfo_rooty()+200-h//2)<=2
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/'center.jpeg'
        for i in range(2):
            expected=[]
            for j in range(4):
                x=j%2*200;y=j//2*200;c=colors[(j+i)%4]
                canvas.create_rectangle(x,y,x+200,y+200,fill=c,outline='')
                expected.append(bytes.fromhex(c[1:]))
            win.update()
            for trial in range(4):
                time.sleep(.8)
                run('shell','snapshot_display','-f',remote)
                run('file','recv',remote,str(f))
                with av.open(str(f)) as media:frame=next(media.decode(video=0)).reformat(format='rgb24')
                plane=frame.planes[0];pix=memoryview(plane)
                rgb=[]
                for j in range(4):
                    x=frame.width//2+(-35,35)[j%2];y=frame.height//2+(-35,35)[j//2]
                    k=y*plane.line_size+3*x;rgb.append(list(pix[k:k+3]))
                match=all(max(abs(a-b) for a,b in zip(actual,want))<55 for actual,want in zip(rgb,expected))
                if match:break
            r['samples'].append({'colors':rgb,'match':match,'panel':[frame.width,frame.height]})
            if not match:break
finally:
    if win:win.destroy()
    r['topology'].extend(p.communicate(timeout=32)[0].splitlines())
    r['exit']=p.returncode
    run('shell','rm','-f',remote)
    print(r)
    args.output.write_text(json.dumps(r,indent=2))

if r['exit'] or len(r['samples']) != 2 or not all(s['match'] for s in r['samples']):
    raise RuntimeError('clone verification failed')

