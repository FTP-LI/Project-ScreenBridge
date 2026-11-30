import argparse, ctypes as ct, json, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0,str(Path('tests/harmony').resolve()))
from sample_surface_timing import read_records

def decoder(hdc, target):
    raw=subprocess.check_output([hdc,'-t',target,'shell','hidumper -s AVCodecService'],timeout=8)
    block=raw.split(b'CallerProcessName - com.screenbridge.screenbridge',1)[1].split(b'CallerProcessName',1)[0]
    return tuple(int(re.search(key,block)[1]) for key in (rb'InstanceId\s*-\s*(\d+)',rb'etb:(\d+)',rb'fbd:(\d+)'))

def run(args):
    k=ct.WinDLL('kernel32',use_last_error=True)
    k.OpenFileMappingW.restype=ct.c_void_p
    handle=k.OpenFileMappingW(4,False,r'Global\ScreenBridge.Frame.ScreenBridge.Display')
    if not handle:raise ct.WinError(ct.get_last_error())
    k.MapViewOfFile.restype=ct.c_void_p
    view=k.MapViewOfFile(ct.c_void_p(handle),4,0,0,44)
    try:
        if not view:raise ct.WinError(ct.get_last_error())
        assert ct.string_at(view,4)==b'SBF1'
        def snapshot():
            begin=time.perf_counter_ns()
            codec=decoder(args.hdc,args.target)
            records=read_records(args.hdc,args.target)
            bridge=ct.c_uint64.from_address(view+16).value//2
            return dict(time=time.perf_counter_ns(),query_ms=(time.perf_counter_ns()-begin)/1e6,
                        codec=codec,records=records,bridge=bridge)
        with tempfile.TemporaryDirectory() as work:
            frames=Path(work)/'source.json'
            cmd=[sys.executable,'tests/windows/display/numbered_desktop.py',str(frames),'--left',str(args.left),
                 '--width',str(args.width),'--height',str(args.height),'--fps',str(args.source_hz),'--seconds',str(args.seconds+10)]
            if args.precise_timer:
                cmd.append('--precise-timer')
            if args.present_source:
                cmd = [str(args.present_source.resolve()), str(frames), str(args.left),
                       str(args.width), str(args.height)]
                if args.output_vblank:
                    cmd.extend(['--output-vblank', str(args.phase_ms), str(args.seconds + 10)])
            proc=subprocess.Popen(cmd,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                time.sleep(3)
                first=snapshot();prev=first['records'];all_rows=set(prev)
                while True:
                    time.sleep(.65)
                    last=snapshot()
                    if last['codec'][0]!=first['codec'][0] or prev.isdisjoint(last['records']):
                        raise RuntimeError('sampling discontinuity')
                    prev=last['records'];all_rows.update(prev)
                    if last['time']-first['time']>=args.seconds * 1e9:break
                if proc.wait(timeout=15):raise RuntimeError('drawing failed')
            finally:
                if proc.poll() is None:proc.terminate();proc.wait()
            source_rows = [row for row in json.loads(frames.read_text())
                           if first['time'] < row[1] <= last['time']]
            drawn = len(source_rows)
            adapters = Path(str(frames) + '.adapters')
            topology = adapters.read_text(encoding='utf-8-sig').splitlines() if adapters.exists() else None
        low=max(b for _,b in first['records']); high=max(b for _,b in last['records'])
        ticks=sorted({b for _,b in all_rows if low<b<=high})
        gaps=[(v-u)/1e6 for u,v in zip([low]+ticks,ticks)]
        if len(gaps) < 2:
            raise RuntimeError(f"Only {len(gaps)} tablet Surface updates in the measurement window")
        report=dict(mode=[args.width,args.height],source_hz=args.source_hz,precise_source_timer=args.precise_timer,host_window_s=(last['time']-first['time'])/1e9,
                    surface_window_s=(high-low)/1e9,endpoint_query_ms=[first['query_ms'],last['query_ms']],
                    drawn=drawn,bridge_published=last['bridge']-first['bridge'],decoder_input=last['codec'][1]-first['codec'][1],
                    decoder_output=last['codec'][2]-first['codec'][2],surface_updates=len(ticks),
                    surface_p95_ms=statistics.quantiles(gaps,n=100)[94],surface_max_ms=max(gaps))
        report['source'] = ('DXGI output vblank' if args.output_vblank else 'DXGI Present(1)') if args.present_source else 'Tk numbered desktop'
        if args.present_source:
            report['source_hz'] = None  # Presentation rate is measured, not set by a timer.
        if topology:
            source_name, source_luid, output_name, output_luid = topology
            report['dxgi_adapters'] = dict(source=source_name, source_luid=source_luid,
                                           output=output_name, output_luid=output_luid)
        if args.output_vblank:
            report['source_phase_delay_ms'] = args.phase_ms
        report['surface_intervals_over_40ms'] = sum(gap > 40 for gap in gaps)
        report['surface_intervals_over_25ms'] = sum(gap > 25 for gap in gaps)
        report['surface_p99_ms'] = statistics.quantiles(gaps, n=100)[98]
        report['host_window_qpc_ns'] = [first['time'], last['time']]
        if args.present_source and source_rows and len(source_rows[0]) == 5:
            failures = sorted({row[2] for row in source_rows if row[2] != 0})
            report['dxgi_statistics_errors'] = failures
            if not failures:
                a, b = source_rows[0], source_rows[-1]
                report['dxgi_window_s'] = (b[1] - a[1]) / 1e9
                report['dxgi_present_delta'] = (b[3] - a[3]) % (2**32)
                report['dxgi_present_refresh_delta'] = (b[4] - a[4]) % (2**32)
                report['dxgi_distinct_observed_presents'] = len({row[3] for row in source_rows})
        args.output.write_text(json.dumps(report,indent=2))
        print(report)
    finally:
        if view:k.UnmapViewOfFile(ct.c_void_p(view))
        k.CloseHandle(ct.c_void_p(handle))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('hdc','target'):p.add_argument('--'+key,required=True)
    for key in ('width','height','left'):p.add_argument('--'+key,type=int,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--source-hz',type=int,choices=(30,60,90),default=60)
    p.add_argument('--precise-timer',action='store_true')
    p.add_argument('--present-source',type=Path,help='compiled present_cadence.exe on the selected 60Hz desktop')
    p.add_argument('--output-vblank',action='store_true',help='pace the Direct3D source on the selected output')
    p.add_argument('--phase-ms', type=int, choices=range(13), default=0)
    p.add_argument('--seconds', type=int, default=30)
    args = p.parse_args()
    if not 3 <= args.seconds <= 3600 or (args.present_source and not args.output_vblank and args.seconds != 30):
        p.error('choose 3 to 3600 seconds; custom DXGI duration requires output vblank pacing')
    if args.phase_ms and not (args.present_source and args.output_vblank):
        p.error('--phase-ms requires --present-source and --output-vblank')
    run(args)
