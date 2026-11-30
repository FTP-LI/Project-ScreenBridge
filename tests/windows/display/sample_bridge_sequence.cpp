// Sample the existing sequence counter without consuming the encoder's frame event.
#include "../../../apps/windows/streaming/frame_bridge.h"
#include <cstdio>
#include <vector>

struct Sample { LONGLONG tick, sequence; };
int wmain(int argc, wchar_t** argv) {
    if (argc != 2) return 2;
    HANDLE file = OpenFileMappingW(FILE_MAP_READ, FALSE, L"Global\\ScreenBridge.Frame.ScreenBridge.Display");
    if (!file) return 1;
    const auto header = static_cast<const screenbridge::SharedFrameHeader*>(
        MapViewOfFile(file, FILE_MAP_READ, 0, 0, sizeof(screenbridge::SharedFrameHeader)));
    if (!header || header->magic != screenbridge::kFrameBridgeMagic) return 1;
    HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
    if (!timer) return 1;
    LARGE_INTEGER freq, start, now, due;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&start);
    std::vector<Sample> rows;
    rows.reserve(90000);
    due.QuadPart = -5000; // nominal polling interval 0.5 ms
    do {
        if (!SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE) ||
            WaitForSingleObject(timer, 1000) != WAIT_OBJECT_0) return 1;
        const auto sequence = header->sequence;
        QueryPerformanceCounter(&now);
        rows.push_back({now.QuadPart, sequence});
    } while (now.QuadPart-start.QuadPart < 38*freq.QuadPart);
    CloseHandle(timer);
    UnmapViewOfFile(header);
    CloseHandle(file);
    FILE* out = nullptr;
    if (_wfopen_s(&out, argv[1], L"w") || !out) return 1;
    std::fprintf(out, "%lld\n", freq.QuadPart);
    for (const auto& row : rows) std::fprintf(out, "%lld %lld\n", row.tick, row.sequence);
    return fclose(out) == 0 ? 0 : 1;
}
