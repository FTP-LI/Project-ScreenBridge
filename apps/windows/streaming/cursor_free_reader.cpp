#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <cwchar>
#include <memory>
#include <algorithm>
#include <chrono>
namespace cap=winrt::Windows::Graphics::Capture;
namespace dx=winrt::Windows::Graphics::DirectX;
using Item=cap::GraphicsCaptureItem;
#include "nv12_readback.h"
struct Reader {
    std::unique_ptr<Nv12Converter> converter;
    bool conversionUnavailable = false;
    winrt::com_ptr<ID3D11Device> device;
    winrt::com_ptr<ID3D11DeviceContext> context;
    winrt::com_ptr<ID3D11Texture2D> stage;
    dx::Direct3D11::IDirect3DDevice runtimeDevice{nullptr};
    cap::Direct3D11CaptureFramePool pool{nullptr};
    cap::GraphicsCaptureSession session{nullptr};
    winrt::event_token token{};
    winrt::handle event{CreateEventW(nullptr,FALSE,FALSE,nullptr)};
    winrt::handle pace{CreateWaitableTimerExW(nullptr, nullptr,
        CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS)};
    std::chrono::steady_clock::time_point nextRead{};
    winrt::com_ptr<IDXGIOutput> pacingOutput;
    UINT w=0,h=0;
    bool mapped=false,subscribed=false;
    void unmap(){if(mapped){context->Unmap(stage.get(),0);mapped=false;}}
    ~Reader(){unmap();try{if(subscribed)pool.FrameArrived(token);if(session)session.Close();if(pool)pool.Close();}catch(...){}}
};
static BOOL CALLBACK findScreen(HMONITOR mon,HDC,LPRECT,LPARAM result) {
    MONITORINFOEXW info{};info.cbSize=sizeof(info);
    if(!GetMonitorInfoW(mon,&info) || info.dwFlags&MONITORINFOF_PRIMARY)return TRUE;
    for(DWORD i=0;;++i){
        DISPLAY_DEVICEW d{};d.cb=sizeof(d);
        if(!EnumDisplayDevicesW(nullptr,i,&d,0))break;
        if(wcscmp(d.DeviceName,info.szDevice)==0 && wcscmp(d.DeviceString,L"ScreenBridge Display")==0){
            *reinterpret_cast<HMONITOR*>(result)=mon;return FALSE;
        }
    }
    return TRUE;
}
extern "C" __declspec(dllexport) int ScreenBridgeExtended() {
    HMONITOR monitor = nullptr;
    EnumDisplayMonitors(nullptr, nullptr, findScreen, reinterpret_cast<LPARAM>(&monitor));
    return monitor != nullptr;
}
extern "C" __declspec(dllexport) void* OpenFrameReader(const wchar_t* name){
    if(!name || wcscmp(name,L"ScreenBridge.Display"))return nullptr;
    try{
        HMONITOR mon=nullptr;
        EnumDisplayMonitors(nullptr,nullptr,findScreen,reinterpret_cast<LPARAM>(&mon));
        if(!mon)return nullptr;
        // The encoder owns this dedicated capture thread.
        thread_local struct Apartment { Apartment(){winrt::init_apartment();} ~Apartment(){winrt::uninit_apartment();} } apartment;
        if(!cap::GraphicsCaptureSession::IsSupported())return nullptr;
        auto r=std::make_unique<Reader>();
        winrt::check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,r->device.put(),nullptr,r->context.put()));
        // The primary monitor and virtual output can have different refresh
        // clocks. Sample on the virtual output's own 60 Hz blank when available.
        winrt::com_ptr<IDXGIAdapter> adapter;
        if (SUCCEEDED(r->device.as<IDXGIDevice>()->GetAdapter(adapter.put()))) {
            for (UINT index = 0;; ++index) {
                winrt::com_ptr<IDXGIOutput> output;
                if (adapter->EnumOutputs(index, output.put()) != S_OK) break;
                DXGI_OUTPUT_DESC desc{};
                DEVMODEW mode{};
                mode.dmSize = sizeof(mode);
                if (SUCCEEDED(output->GetDesc(&desc)) && desc.Monitor == mon &&
                    EnumDisplaySettingsW(desc.DeviceName, ENUM_CURRENT_SETTINGS, &mode) &&
                    mode.dmDisplayFrequency == 60) {
                    r->pacingOutput = std::move(output);
                    break;
                }
            }
        }
        winrt::com_ptr<IInspectable> abi;
        winrt::check_hresult(CreateDirect3D11DeviceFromDXGIDevice(r->device.as<IDXGIDevice>().get(),abi.put()));
        r->runtimeDevice=abi.as<dx::Direct3D11::IDirect3DDevice>();
        auto interop=winrt::get_activation_factory<Item,IGraphicsCaptureItemInterop>();
        Item item{nullptr};
        winrt::check_hresult(interop->CreateForMonitor(mon,winrt::guid_of<Item>(),winrt::put_abi(item)));
        auto size=item.Size();
        r->w=size.Width;r->h=size.Height;
        r->pool=cap::Direct3D11CaptureFramePool::CreateFreeThreaded(r->runtimeDevice,dx::DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);
        r->session=r->pool.CreateCaptureSession(item);
        if (auto timing = r->session.try_as<cap::IGraphicsCaptureSession5>()) {
            timing.MinUpdateInterval(std::chrono::milliseconds(4));
        }
        r->session.IsCursorCaptureEnabled(false);
        if(r->session.IsCursorCaptureEnabled())return nullptr;
        auto signal=std::make_shared<winrt::handle>();
        HANDLE copy=nullptr;
        winrt::check_bool(DuplicateHandle(GetCurrentProcess(),r->event.get(),GetCurrentProcess(),&copy,EVENT_MODIFY_STATE,FALSE,0));
        signal->attach(copy);
        r->token=r->pool.FrameArrived([signal](auto const&,auto const&){SetEvent(signal->get());});
        r->subscribed=true;
        r->session.StartCapture();
        return r.release();
    }catch(...){return nullptr;}
}
static int readCapture(void* reader,UINT wait,UINT* w,UINT* h,UINT* stride,UINT* bytes,const BYTE** pixels,bool forEncoder){
    auto r=static_cast<Reader*>(reader);
    if(!r||!w||!h||!stride||!bytes||!pixels)return -1;
    try{
        r->unmap();
        // A rapidly repainted window may generate capture events at the primary
        // display rate. Bound the stream to the negotiated 60 Hz and take the
        // newest frame after waiting, before the GPU readback and encoder.
        using namespace std::chrono;
        auto now = steady_clock::now();
        if (r->pacingOutput && now + milliseconds(1) < r->nextRead) {
            if (FAILED(r->pacingOutput->WaitForVBlank())) r->pacingOutput = nullptr;
            now = steady_clock::now();
        }
        // Keep the timer fallback for outputs that return from blank waits
        // early. Do not wait an extra blank after a slow readback.
        if (r->pace && now < r->nextRead &&
            (!r->pacingOutput || now + milliseconds(3) < r->nextRead)) {
            LARGE_INTEGER delay{};
            delay.QuadPart = -std::max<long long>(1, duration_cast<nanoseconds>(r->nextRead-now).count()/100);
            if (SetWaitableTimer(r->pace.get(), &delay, 0, nullptr, nullptr, FALSE))
                WaitForSingleObject(r->pace.get(), 20);
        }
        auto frame=r->pool.TryGetNextFrame();
        const auto deadline = steady_clock::now() + milliseconds(wait);
        while (!frame) {
            const auto remaining = ceil<milliseconds>(deadline - steady_clock::now()).count();
            if (remaining <= 0 || WaitForSingleObject(r->event.get(), static_cast<DWORD>(remaining)) != WAIT_OBJECT_0)
                return 0;
            // FrameArrived may refer to a frame that the preceding drain already took.
            frame = r->pool.TryGetNextFrame();
        }
        if (auto newer = r->pool.TryGetNextFrame()) frame = std::move(newer);
        now = steady_clock::now();
        r->nextRead = std::max(r->nextRead, now - milliseconds(2)) + microseconds(16667);
        auto size=frame.ContentSize();
        if(size.Width!=int(r->w)||size.Height!=int(r->h))return -2;
        auto surface=frame.Surface().as<Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
        winrt::com_ptr<ID3D11Texture2D> tex;
        winrt::check_hresult(surface->GetInterface(__uuidof(ID3D11Texture2D),tex.put_void()));
        D3D11_TEXTURE2D_DESC d{};tex->GetDesc(&d);
        ID3D11Texture2D* capture = tex.get();
        bool nv12 = false;
        if (forEncoder && !r->conversionUnavailable) {
            try {
                if (!r->converter) {
                    r->converter = std::make_unique<Nv12Converter>();
                    r->converter->create(r->device.get(), r->context.get(), d);
                }
                r->converter->convert(r->context.get(), tex.get());
                capture = r->converter->output.get();
                capture->GetDesc(&d);
                nv12 = true;
            } catch (winrt::hresult_error const&) {
                r->converter.reset();
                r->conversionUnavailable = true;
            }
        }
        if (r->stage) {
            D3D11_TEXTURE2D_DESC previous{};
            r->stage->GetDesc(&previous);
            if (previous.Format != d.Format) r->stage = nullptr;
        }
        if(!r->stage){
            d.Usage=D3D11_USAGE_STAGING;d.BindFlags=d.MiscFlags=0;d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
            winrt::check_hresult(r->device->CreateTexture2D(&d,nullptr,r->stage.put()));
        }
        r->context->CopyResource(r->stage.get(),capture);
        D3D11_MAPPED_SUBRESOURCE map{};
        winrt::check_hresult(r->context->Map(r->stage.get(),0,D3D11_MAP_READ,0,&map));
        r->mapped=true;*w=r->w;*h=r->h;*stride=map.RowPitch;*bytes=map.RowPitch*(nv12 ? r->h+r->h/2 : r->h);*pixels=static_cast<const BYTE*>(map.pData);
        return nv12 ? 2 : 1;
    }catch(...){return -2;}
}
extern "C" __declspec(dllexport) int ReadFrame(void* r,UINT wait,UINT* w,UINT* h,UINT* stride,UINT* bytes,const BYTE** p){
    return readCapture(r,wait,w,h,stride,bytes,p,false);
}
extern "C" __declspec(dllexport) int ReadEncoderFrame(void* r,UINT wait,UINT* w,UINT* h,UINT* stride,UINT* bytes,const BYTE** p){
    return readCapture(r,wait,w,h,stride,bytes,p,true);
}
extern "C" __declspec(dllexport) void CloseFrameReader(void* r){delete static_cast<Reader*>(r);}
struct CursorSample { LONG x,y,width,height; HCURSOR icon; };
extern "C" __declspec(dllexport) int ReadScreenCursor(CursorSample* sample){
    if(!sample)return 0;
    auto old=SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    CURSORINFO c{sizeof(c)};
    MONITORINFOEXW info{};info.cbSize=sizeof(info);
    HMONITOR m=nullptr;
    if(GetCursorInfo(&c) && (c.flags&CURSOR_SHOWING)){
        m=MonitorFromPoint(c.ptScreenPos,MONITOR_DEFAULTTONULL);
        // Device enumeration is expensive on a hybrid GPU. Refresh the identity
        // on monitor transitions and periodically for display reconfiguration.
        thread_local HMONITOR previous = nullptr;
        thread_local bool target = false;
        thread_local ULONGLONG checked = 0;
        const auto now = GetTickCount64();
        if (m != previous || now - checked >= 500) {
            HMONITOR found = nullptr;
            if (m) findScreen(m, nullptr, nullptr, reinterpret_cast<LPARAM>(&found));
            previous = m;
            target = found != nullptr;
            checked = now;
        }
        if (!target) m = nullptr;
    }
    const bool valid=m && GetMonitorInfoW(m,&info);
    if(valid){
        sample->x=c.ptScreenPos.x-info.rcMonitor.left;
        sample->y=c.ptScreenPos.y-info.rcMonitor.top;
        sample->width=info.rcMonitor.right-info.rcMonitor.left;
        sample->height=info.rcMonitor.bottom-info.rcMonitor.top;
        sample->icon=c.hCursor;
    }
    if(old)SetThreadDpiAwarenessContext(old);
    return valid;
}
extern "C" __declspec(dllexport) int CursorBitmap(HCURSOR cursor,BYTE* rgba,UINT* w,UINT* h,UINT* hx,UINT* hy){
    if(!cursor || !rgba || !w || !h || !hx || !hy)return 0;
    ICONINFO icon{};
    if(!GetIconInfo(cursor,&icon))return 0;
    BITMAP bm{};
    bool ok=GetObjectW(icon.hbmColor?icon.hbmColor:icon.hbmMask,sizeof(bm),&bm)!=0;
    const int width=bm.bmWidth, height=icon.hbmColor?bm.bmHeight:bm.bmHeight/2;
    if(icon.hbmColor)DeleteObject(icon.hbmColor);
    if(icon.hbmMask)DeleteObject(icon.hbmMask);
    if(!ok || width<=0 || height<=0 || width>96 || height>96)return 0;
    BITMAPINFO bi{};
    bi.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);
    bi.bmiHeader.biWidth=width;bi.bmiHeader.biHeight=-height;
    bi.bmiHeader.biPlanes=1;bi.bmiHeader.biBitCount=32;bi.bmiHeader.biCompression=BI_RGB;
    HDC dc=CreateCompatibleDC(nullptr);
    if(!dc)return 0;
    void* pixels=nullptr;
    auto dib=CreateDIBSection(dc,&bi,DIB_RGB_COLORS,&pixels,nullptr,0);
    if(!dib){DeleteDC(dc);return 0;}
    auto old=SelectObject(dc,dib);
    const size_t bytes=size_t(width)*height*4;
    memset(pixels,0,bytes);
    ok=DrawIconEx(dc,0,0,cursor,width,height,0,nullptr,DI_NORMAL)!=0;
    GdiFlush();
    memcpy(rgba,pixels,bytes);
    memset(pixels,255,bytes);
    ok=ok && DrawIconEx(dc,0,0,cursor,width,height,0,nullptr,DI_NORMAL)!=0;
    GdiFlush();
    for(size_t i=0;i<bytes;i+=4){
        const BYTE* white=static_cast<BYTE*>(pixels)+i;
        auto* black=rgba+i;
        int alpha=255-std::clamp(int(white[0])-int(black[0]),0,255);
        std::swap(black[0],black[2]);
        black[3]=static_cast<BYTE>(alpha);
    }
    SelectObject(dc,old);DeleteObject(dib);DeleteDC(dc);
    *w=width;*h=height;*hx=icon.xHotspot;*hy=icon.yHotspot;
    return ok;
}


