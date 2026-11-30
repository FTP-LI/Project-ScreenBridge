// A moving marker paced by DXGI Present(1) on the selected extended desktop.
#include <windows.h>
#include <d3d11_1.h>
#include <dxgi1_2.h>
#include <wrl/client.h>
#include <cstdio>
#include <vector>
#include <string>
using Microsoft::WRL::ComPtr;

static long long nowNs() {
    LARGE_INTEGER tick, freq;
    QueryPerformanceCounter(&tick);
    QueryPerformanceFrequency(&freq);
    return tick.QuadPart / freq.QuadPart * 1000000000LL +
           tick.QuadPart % freq.QuadPart * 1000000000LL / freq.QuadPart;
}

int wmain(int argc, wchar_t** argv) {
    if (argc < 5 || argc > 8 || (argc >= 6 && wcscmp(argv[5], L"--output-vblank"))) return 2;
    const int phaseMs = argc >= 7 ? _wtoi(argv[6]) : 0;
    const int seconds = argc == 8 ? _wtoi(argv[7]) : 40;
    if (seconds < 10 || seconds > 3610) return 2;
    if (phaseMs < 0 || phaseMs > 12) return 2;
    HANDLE phaseTimer = phaseMs ? CreateWaitableTimerExW(nullptr, nullptr,
        CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS) : nullptr;
    if (phaseMs && !phaseTimer) return 1;
    const int left = _wtoi(argv[2]), width = _wtoi(argv[3]), height = _wtoi(argv[4]);
    if (width < 128 || height < 128) return 2;
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    HWND window = CreateWindowExW(WS_EX_TOPMOST | WS_EX_NOACTIVATE, L"STATIC", L"ScreenBridge cadence",
                                  WS_POPUP, left, 0, width, height, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!window) return 1;
    ShowWindow(window, SW_SHOWNOACTIVATE);
    RECT bounds{};
    if (!GetWindowRect(window, &bounds) || bounds.left != left || bounds.right != left + width ||
        bounds.top != 0 || bounds.bottom != height) return 1;
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    if (FAILED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, nullptr, 0,
                                 D3D11_SDK_VERSION, &device, nullptr, &context))) return 1;
    ComPtr<ID3D11DeviceContext1> painter;
    ComPtr<IDXGIDevice1> dxgi;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<IDXGIFactory2> factory;
    if (FAILED(context.As(&painter)) || FAILED(device.As(&dxgi)) ||
        FAILED(dxgi->GetAdapter(&adapter)) || FAILED(adapter->GetParent(IID_PPV_ARGS(&factory))) ||
        FAILED(dxgi->SetMaximumFrameLatency(1))) return 1;
    ComPtr<IDXGIOutput> pacingOutput;
    if (argc >= 6) {
        const auto monitor = MonitorFromWindow(window, MONITOR_DEFAULTTONULL);
        for (UINT i = 0; !pacingOutput; ++i) {
            ComPtr<IDXGIAdapter1> candidate;
            if (factory->EnumAdapters1(i, &candidate) != S_OK) break;
            for (UINT j = 0; ; ++j) {
                ComPtr<IDXGIOutput> output;
                if (candidate->EnumOutputs(j, &output) != S_OK) break;
                DXGI_OUTPUT_DESC info{};
                if (SUCCEEDED(output->GetDesc(&info)) && info.Monitor == monitor) {
                    DXGI_ADAPTER_DESC source{}, owner{};
                    if (FAILED(adapter->GetDesc(&source)) || FAILED(candidate->GetDesc(&owner))) return 1;
                    FILE* topology = nullptr;
                    const auto path = std::wstring(argv[1]) + L".adapters";
                    if (_wfopen_s(&topology, path.c_str(), L"wt, ccs=UTF-8")) return 1;
                    std::fwprintf(topology, L"%ls\n%08lx:%08lx\n%ls\n%08lx:%08lx\n",
                                  source.Description, static_cast<unsigned long>(source.AdapterLuid.HighPart),
                                  source.AdapterLuid.LowPart, owner.Description,
                                  static_cast<unsigned long>(owner.AdapterLuid.HighPart), owner.AdapterLuid.LowPart);
                    if (std::fclose(topology)) return 1;
                    pacingOutput = output;
                    break;
                }
            }
        }
        if (!pacingOutput) return 1;
    }
    DXGI_SWAP_CHAIN_DESC1 desc{};
    desc.Width = width;
    desc.Height = height;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2;
    desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    ComPtr<IDXGISwapChain1> swap;
    ComPtr<ID3D11Texture2D> surface;
    ComPtr<ID3D11RenderTargetView> target;
    if (FAILED(factory->CreateSwapChainForHwnd(device.Get(), window, &desc, nullptr, nullptr, &swap)) ||
        FAILED(swap->GetBuffer(0, IID_PPV_ARGS(&surface))) ||
        FAILED(device->CreateRenderTargetView(surface.Get(), nullptr, &target))) return 1;
    const float bg[] = {.05f,.12f,.19f,1.f}, fg[] = {.62f,.83f,.91f,1.f};
    struct Observation {
        long long stamp;
        HRESULT result;
        DXGI_FRAME_STATISTICS stats;
    };
    std::vector<Observation> times;
    const auto start = nowNs();
    while (nowNs() - start < seconds * 1000000000LL) {
        MSG msg;
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        context->ClearRenderTargetView(target.Get(), bg);
        LONG x = static_cast<LONG>((times.size()*11) % (width-96));
        RECT bar{x,height/4,x+96,3*height/4};
        painter->ClearView(target.Get(), fg, &bar, 1);
        if (pacingOutput && FAILED(pacingOutput->WaitForVBlank())) return 1;
        if (phaseTimer) {
            LARGE_INTEGER delay{};
            delay.QuadPart = -10000LL * phaseMs;
            if (!SetWaitableTimer(phaseTimer, &delay, 0, nullptr, nullptr, FALSE) ||
                WaitForSingleObject(phaseTimer, INFINITE) != WAIT_OBJECT_0) return 1;
        }
        if (swap->Present(pacingOutput ? 0 : 1, 0) != S_OK) return 1;
        Observation row{};
        row.stamp = nowNs();
        row.result = swap->GetFrameStatistics(&row.stats);
        times.push_back(row);
    }
    FILE* output = nullptr;
    if (_wfopen_s(&output, argv[1], L"w") || !output) return 1;
    std::fputc('[', output);
    for (size_t i = 0; i < times.size(); ++i) {
        const auto& row = times[i];
        std::fprintf(output, "%s[%zu,%lld,%ld,%u,%u]", i ? "," : "", i, row.stamp, row.result,
                     row.stats.PresentCount, row.stats.PresentRefreshCount);
    }
    std::fputs("]", output);
    return std::fclose(output) == 0 ? 0 : 1;
}
