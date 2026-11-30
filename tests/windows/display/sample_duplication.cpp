// Record desktop update timestamps on the selected extended output, without copying pixels.
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <wrl/client.h>
#include <cstdio>
using Microsoft::WRL::ComPtr;

static HRESULT sample(IDXGIAdapter* adapter, IDXGIOutput* output, FILE* log, bool verifyMarker) {
    ComPtr<ID3D11Device> device;
    HRESULT hr = D3D11CreateDevice(adapter, D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0, nullptr, 0,
                                   D3D11_SDK_VERSION, &device, nullptr, nullptr);
    if (FAILED(hr)) return hr;
    ComPtr<IDXGIOutput1> ext;
    hr = output->QueryInterface(IID_PPV_ARGS(&ext));
    if (FAILED(hr)) return hr;
    ComPtr<IDXGIOutputDuplication> dup;
    hr = ext->DuplicateOutput(device.Get(), &dup);
    if (FAILED(hr)) return hr;
    ComPtr<ID3D11DeviceContext> context;
    device->GetImmediateContext(&context);
    ComPtr<ID3D11Texture2D> staging;
    LARGE_INTEGER freq{};
    QueryPerformanceFrequency(&freq);
    std::fprintf(log, "%lld\n", freq.QuadPart);
    const auto end = GetTickCount64() + 47000;
    while (GetTickCount64() < end) {
        ComPtr<IDXGIResource> surface;
        DXGI_OUTDUPL_FRAME_INFO info{};
        hr = dup->AcquireNextFrame(200, &info, &surface);
        if (hr == DXGI_ERROR_WAIT_TIMEOUT) continue;
        if (FAILED(hr)) return hr;
        if (info.LastPresentTime.QuadPart) {
            int markerX = -1;
            if (verifyMarker) {
                ComPtr<ID3D11Texture2D> texture;
                hr = surface.As(&texture);
                if (FAILED(hr)) return hr;
                D3D11_TEXTURE2D_DESC d{};
                texture->GetDesc(&d);
                if (d.Format != DXGI_FORMAT_B8G8R8A8_UNORM) return E_UNEXPECTED;
                if (!staging) {
                    d.Usage = D3D11_USAGE_STAGING;
                    d.BindFlags = d.MiscFlags = 0;
                    d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                    hr = device->CreateTexture2D(&d, nullptr, &staging);
                    if (FAILED(hr)) return hr;
                }
                context->CopyResource(staging.Get(), texture.Get());
                D3D11_MAPPED_SUBRESOURCE mapped{};
                hr = context->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped);
                if (FAILED(hr)) return hr;
                const auto row = static_cast<const BYTE*>(mapped.pData) + (d.Height / 2) * mapped.RowPitch;
                for (UINT x = 0; x < d.Width; ++x) {
                    const auto pixel = row + x * 4;
                    if (pixel[0] > 210 && pixel[1] > 190 && pixel[2] > 135 && pixel[2] < 180) {
                        markerX = static_cast<int>(x);
                        break;
                    }
                }
                context->Unmap(staging.Get(), 0);
            }
            std::fprintf(log, "%lld %u", info.LastPresentTime.QuadPart, info.AccumulatedFrames);
            if (verifyMarker) std::fprintf(log, " %d", markerX);
            std::fputc('\n', log);
        }
        surface.Reset();
        hr = dup->ReleaseFrame();
        if (FAILED(hr)) return hr;
    }
    return S_OK;
}

int wmain(int argc, wchar_t** argv) {
    if (argc != 3 && (argc != 4 || wcscmp(argv[3], L"--verify-marker"))) return 2;
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    const auto monitor = MonitorFromPoint({_wtoi(argv[1]), 0}, MONITOR_DEFAULTTONULL);
    MONITORINFO info{sizeof(info)};
    if (!monitor || !GetMonitorInfoW(monitor, &info) || info.dwFlags & MONITORINFOF_PRIMARY) return 2;
    ComPtr<IDXGIFactory1> factory;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) return 1;
    for (UINT i = 0;; ++i) {
        ComPtr<IDXGIAdapter1> adapter;
        if (factory->EnumAdapters1(i, &adapter) != S_OK) return 1;
        for (UINT j = 0;; ++j) {
            ComPtr<IDXGIOutput> output;
            if (adapter->EnumOutputs(j, &output) != S_OK) break;
            DXGI_OUTPUT_DESC desc{};
            if (FAILED(output->GetDesc(&desc)) || desc.Monitor != monitor) continue;
            FILE* log = nullptr;
            if (_wfopen_s(&log, argv[2], L"w") || !log) return 1;
            HRESULT hr = sample(adapter.Get(), output.Get(), log, argc == 4);
            std::fclose(log);
            if (FAILED(hr)) std::fprintf(stderr, "duplication HRESULT=0x%08lx\n", static_cast<unsigned long>(hr));
            return FAILED(hr) ? 1 : 0;
        }
    }
}
