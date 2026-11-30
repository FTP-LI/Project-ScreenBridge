#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <wrl/client.h>
#include <new>
#include <cwchar>
using Microsoft::WRL::ComPtr;

struct DuplicationReader {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<IDXGIOutputDuplication> duplication;
    ComPtr<ID3D11Texture2D> staging;
    bool mapped = false;
    void unmap() {
        if (mapped) context->Unmap(staging.Get(), 0);
        mapped = false;
    }
    ~DuplicationReader() { unmap(); }
};

static bool isScreenBridge(const wchar_t* name) {
    for (DWORD i = 0;; ++i) {
        DISPLAY_DEVICEW d{};
        d.cb = sizeof(d);
        if (!EnumDisplayDevicesW(nullptr, i, &d, 0)) return false;
        if (wcscmp(d.DeviceName, name) == 0)
            return (d.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP) &&
                   !(d.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE) &&
                   wcscmp(d.DeviceString, L"ScreenBridge Display") == 0;
    }
}

extern "C" __declspec(dllexport) void* OpenFrameReader(const wchar_t* name) {
    if (!name || wcscmp(name, L"ScreenBridge.Display")) return nullptr;
    ComPtr<IDXGIFactory1> factory;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) return nullptr;
    for (UINT i = 0;; ++i) {
        ComPtr<IDXGIAdapter1> adapter;
        if (factory->EnumAdapters1(i, &adapter) != S_OK) return nullptr;
        for (UINT j = 0;; ++j) {
            ComPtr<IDXGIOutput> output;
            if (adapter->EnumOutputs(j, &output) != S_OK) break;
            DXGI_OUTPUT_DESC desc{};
            if (FAILED(output->GetDesc(&desc)) || !isScreenBridge(desc.DeviceName) ||
                desc.Rotation != DXGI_MODE_ROTATION_IDENTITY) continue;
            ComPtr<IDXGIOutput1> ext;
            if (FAILED(output.As(&ext))) return nullptr;
            auto* r = new(std::nothrow) DuplicationReader;
            if (!r) return nullptr;
            if (SUCCEEDED(D3D11CreateDevice(adapter.Get(), D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0, nullptr, 0,
                D3D11_SDK_VERSION, &r->device, nullptr, &r->context)) &&
                SUCCEEDED(ext->DuplicateOutput(r->device.Get(), &r->duplication))) return r;
            delete r;
            return nullptr;
        }
    }
}

extern "C" __declspec(dllexport) int ReadFrame(void* handle, UINT timeout, UINT* width, UINT* height,
        UINT* stride, UINT* bytes, const BYTE** pixels) {
    auto* r = static_cast<DuplicationReader*>(handle);
    if (!r || !width || !height || !stride || !bytes || !pixels) return -1;
    r->unmap();
    ComPtr<IDXGIResource> surface;
    DXGI_OUTDUPL_FRAME_INFO info{};
    HRESULT hr = r->duplication->AcquireNextFrame(timeout, &info, &surface);
    if (hr == DXGI_ERROR_WAIT_TIMEOUT) return 0;
    if (hr == DXGI_ERROR_ACCESS_LOST) return -2;
    if (FAILED(hr)) return -1;
    struct Release {
        IDXGIOutputDuplication* dup;
        ~Release() { dup->ReleaseFrame(); }
    } release{r->duplication.Get()};
    // The IDD reader supplies the composed desktop when DXGI exposes a separate cursor plane.
    if (info.LastMouseUpdateTime.QuadPart && info.PointerPosition.Visible) return -3;
    if (!info.LastPresentTime.QuadPart) return 0;
    ComPtr<ID3D11Texture2D> texture;
    if (FAILED(surface.As(&texture))) return -1;
    D3D11_TEXTURE2D_DESC d{};
    texture->GetDesc(&d);
    if (d.Format != DXGI_FORMAT_B8G8R8A8_UNORM || d.Width > 2800 || d.Height > 1840) return -1;
    if (r->staging) {
        D3D11_TEXTURE2D_DESC previous{};
        r->staging->GetDesc(&previous);
        if (previous.Width != d.Width || previous.Height != d.Height)
            r->staging.Reset();
    }
    if (!r->staging) {
        d.Usage = D3D11_USAGE_STAGING;
        d.BindFlags = d.MiscFlags = 0;
        d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        if (FAILED(r->device->CreateTexture2D(&d, nullptr, &r->staging))) return -1;
    }
    r->context->CopyResource(r->staging.Get(), texture.Get());
    D3D11_MAPPED_SUBRESOURCE map{};
    if (FAILED(r->context->Map(r->staging.Get(), 0, D3D11_MAP_READ, 0, &map))) return -1;
    r->mapped = true;
    *stride = map.RowPitch;
    *width = d.Width;
    *height = d.Height;
    *bytes = map.RowPitch * d.Height;
    *pixels = static_cast<const BYTE*>(map.pData);
    return 1;
}

extern "C" __declspec(dllexport) void CloseFrameReader(void* handle) {
    delete static_cast<DuplicationReader*>(handle);
}
