using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Forms;

class ScreenBridgeLayout : Form {
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct Device {
        public int size;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string name;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string description;
        public int flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string id;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string key;
    }
    // Win32 DEVMODEW display union. Preserve the mode returned by Windows.
    [StructLayout(LayoutKind.Explicit, Size=220)]
    struct Mode {
        [FieldOffset(68)] public ushort size;
        [FieldOffset(72)] public uint fields;
        [FieldOffset(76)] public int x;
        [FieldOffset(80)] public int y;
        [FieldOffset(172)] public int width;
        [FieldOffset(176)] public int height;
    }
    [DllImport("user32",CharSet=CharSet.Unicode)] static extern bool EnumDisplayDevices(string name,int index,ref Device dev,int flags);
    [DllImport("user32",CharSet=CharSet.Unicode)] static extern bool EnumDisplaySettings(string name,int index,ref Mode mode);
    [DllImport("user32",CharSet=CharSet.Unicode)] static extern int ChangeDisplaySettingsEx(string name,ref Mode mode,IntPtr window,uint flags,IntPtr param);
    [DllImport("user32")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);

    sealed class Monitor {
        public string Name, Label;
        public bool Tablet, Primary;
        public Rectangle Bounds;
    }
    static List<Monitor> Screens() {
        var result=new List<Monitor>();
        for(int i=0;;i++) {
            var d=new Device { size=Marshal.SizeOf(typeof(Device)) };
            if(!EnumDisplayDevices(null,i,ref d,0)) break;
            var m=new Mode {size=220};
            if((d.flags&1)==0 || !EnumDisplaySettings(d.name,-1,ref m)) continue;
            bool primary=(d.flags&4)!=0, tablet=d.description=="ScreenBridge Display";
            result.Add(new Monitor {Name=d.name,Primary=primary,Tablet=tablet,
                Label=tablet ? "平板" : primary ? "主屏" : d.name.Substring(d.name.LastIndexOf('Y')+1),
                Bounds=new Rectangle(m.x,m.y,m.width,m.height)});
        }
        return result;
    }
    static string Place(string direction) {
        var screens=Screens();
        var tablet=screens.SingleOrDefault(s=>s.Tablet);
        var main=screens.SingleOrDefault(s=>s.Primary);
        if(main==null || tablet==null || tablet.Primary || tablet.Bounds.IntersectsWith(main.Bounds))
            throw new InvalidOperationException("请先在Windows显示设置中启用扩展，并将电脑屏幕设为主屏。");
        var p=main.Bounds; var b=tablet.Bounds;
        switch(direction) {
            case "left": b.Location=new Point(p.Left-b.Width,p.Top); break;
            case "right": b.Location=new Point(p.Right,p.Top); break;
            case "above": b.Location=new Point(p.Left,p.Top-b.Height); break;
            case "below": b.Location=new Point(p.Left,p.Bottom); break;
            default: throw new ArgumentException("方向无效。");
        }
        return MoveTo(screens,tablet,b);
    }
    static string MoveTo(List<Monitor> screens, Monitor tablet, Rectangle b) {
        if(screens.Any(s=>s!=tablet && s.Bounds.IntersectsWith(b)))
            throw new InvalidOperationException("该位置已有显示器，请使用Windows自由排列。");
        var m=new Mode {size=220};
        if(!EnumDisplaySettings(tablet.Name,-1,ref m)) throw new InvalidOperationException("无法读取屏桥显示模式。");
        // Preserve the active pixel mode when saving a position. Windows can
        // otherwise apply the older registry resolution together with the move.
        m.fields=0x20 | 0x80000 | 0x100000; // DM_POSITION | DM_PELSWIDTH | DM_PELSHEIGHT
        m.x=b.X; m.y=b.Y;
        if(ChangeDisplaySettingsEx(tablet.Name,ref m,IntPtr.Zero,2,IntPtr.Zero)!=0 ||
           ChangeDisplaySettingsEx(tablet.Name,ref m,IntPtr.Zero,1,IntPtr.Zero)!=0)
            throw new InvalidOperationException("Windows未接受此排列。");
        var actual=Screens().Single(s=>s.Tablet).Bounds;
        if(actual!=b) throw new InvalidOperationException("Windows返回了不同的排列，请在显示设置中查看。");
        return actual.ToString();
    }
    readonly Panel diagram=new Panel {Left=12,Top=12,Width=530,Height=175,BackColor=Color.White};
    readonly Label status=new Label {Left=18,Top=196,Width=520,Height=25};
    readonly Timer timer=new Timer {Interval=1200};
    static string Relation(Rectangle t, Rectangle p) {
        var parts=new List<string>();
        if(t.Right<=p.Left) parts.Add("左"); else if(t.Left>=p.Right) parts.Add("右");
        if(t.Bottom<=p.Top) parts.Add("上"); else if(t.Top>=p.Bottom) parts.Add("下");
        return parts.Count==0 ? "重叠" : String.Join("",parts)+"侧";
    }
    Rectangle tabletBox;
    Point? drag;
    Point cursor;
    double diagramScale;
    static int Clamp(int value,int lo,int hi) { return Math.Max(lo,Math.Min(value,hi)); }
    void DropTablet(Point point) {
        var screens=Screens();
        var t=screens.Single(s=>s.Tablet); var p=screens.Single(s=>s.Primary).Bounds;
        if(t.Primary || t.Bounds.IntersectsWith(p)) throw new InvalidOperationException("请先启用独立扩展桌面。");
        var b=t.Bounds;
        b.Offset((int)Math.Round((point.X-drag.Value.X)/diagramScale),(int)Math.Round((point.Y-drag.Value.Y)/diagramScale));
        // Snap to the closest primary-screen edge, preserving the offset along it.
        int[] distances={Math.Abs(b.Right-p.Left),Math.Abs(b.Left-p.Right),Math.Abs(b.Bottom-p.Top),Math.Abs(b.Top-p.Bottom)};
        int side=Array.IndexOf(distances,distances.Min());
        if(side<2) b.Location=new Point(side==0?p.Left-b.Width:p.Right,Clamp(b.Y,p.Top-b.Height+1,p.Bottom-1));
        else b.Location=new Point(Clamp(b.X,p.Left-b.Width+1,p.Right-1),side==2?p.Top-b.Height:p.Bottom);
        MoveTo(screens,t,b);
    }
    ScreenBridgeLayout() {
        Text="屏桥 · 显示排列"; ClientSize=new Size(554,275);
        FormBorderStyle=FormBorderStyle.FixedDialog; MaximizeBox=false; StartPosition=FormStartPosition.CenterScreen;
        Controls.Add(diagram); Controls.Add(status);
        string[] labels={"移到左侧","移到右侧","移到上方","移到下方","Windows自由排列"};
        string[] dirs={"left","right","above","below"};
        for(int i=0;i<labels.Length;i++) {
            int action=i;
            var button=new Button {Text=labels[i],Left=14+i*97,Top=228,Width=i==4?137:91,Height=32};
            button.Click+=(s,e)=>{try {if(action==4) Process.Start("ms-settings:display"); else Place(dirs[action]);}
                catch(Exception ex){MessageBox.Show(this,ex.Message,Text);} diagram.Invalidate();};
            Controls.Add(button);
        }
        diagram.MouseDown+=(s,e)=>{if(e.Button==MouseButtons.Left && tabletBox.Contains(e.Location)){
            drag=e.Location; cursor=e.Location; diagram.Capture=true;
        }};
        diagram.MouseMove+=(s,e)=>{cursor=e.Location; diagram.Cursor=drag.HasValue||tabletBox.Contains(e.Location)?Cursors.Hand:Cursors.Default;
            if(drag.HasValue) diagram.Invalidate();};
        diagram.MouseUp+=(s,e)=>{if(!drag.HasValue)return;
            try {if(e.Location!=drag.Value)DropTablet(e.Location);}
            catch(Exception ex){MessageBox.Show(this,ex.Message,Text);}
            finally {drag=null;diagram.Capture=false;diagram.Invalidate();}};
        diagram.MouseCaptureChanged+=(s,e)=>{if(!diagram.Capture){drag=null;diagram.Invalidate();}};
        diagram.Paint+=(s,e)=>{
            tabletBox=Rectangle.Empty; var screens=Screens(); if(screens.Count==0)return;
            var main=screens.FirstOrDefault(m=>m.Primary); var tablet=screens.FirstOrDefault(m=>m.Tablet);
            status.Text=tablet==null || main==null ? "请连接平板并启用扩展显示。" :
                tablet.Primary ? "平板当前是主屏。" : "平板位于主屏"+Relation(tablet.Bounds,main.Bounds)+"。拖动平板可调整位置。";
            var union=screens.Select(m=>m.Bounds).Aggregate(Rectangle.Union);
            double scale=Math.Min(490.0/union.Width,145.0/union.Height);
            diagramScale=scale;
            foreach(var m in screens){
                var r=new Rectangle((int)((diagram.Width-union.Width*scale)/2+(m.Bounds.X-union.X)*scale),
                    (int)((diagram.Height-union.Height*scale)/2+(m.Bounds.Y-union.Y)*scale),
                    Math.Max(1,(int)(m.Bounds.Width*scale)-2),Math.Max(1,(int)(m.Bounds.Height*scale)-2));
                if(m.Tablet && !m.Primary){tabletBox=r;if(drag.HasValue)r.Offset(cursor.X-drag.Value.X,cursor.Y-drag.Value.Y);}
                e.Graphics.FillRectangle(m.Tablet?Brushes.Teal:Brushes.SlateGray,r);
                TextRenderer.DrawText(e.Graphics,m.Label,Font,r,Color.White,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter);
            }
        };
        timer.Tick+=(s,e)=>diagram.Invalidate(); timer.Start();
    }
    [STAThread] static int Main(string[] args) {
        SetThreadDpiAwarenessContext(new IntPtr(-4));
        try {
            if(args.Length==2 && args[0]=="--place"){Place(args[1]);return 0;}
            Application.EnableVisualStyles();Application.Run(new ScreenBridgeLayout());return 0;
        } catch(Exception e){if(args.Length==0)MessageBox.Show(e.Message);return 1;}
    }
}
