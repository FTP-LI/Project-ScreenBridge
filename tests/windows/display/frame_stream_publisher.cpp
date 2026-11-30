#include "frame_bridge.h"

#include <cstdio>
#include <vector>

// stdin controls each publication so latest-frame semantics do not make the
// regression dependent on GPU initialization time or process scheduling.
int wmain(int argc, wchar_t** argv) {
    if (argc != 2 || std::wstring(argv[1]).rfind(L"Local\\", 0) != 0) return 2;
    constexpr uint32_t width = 1920, height = 1080, stride = width * 4;
    std::vector<uint8_t> pixels(stride * height);
    auto bridge = screenbridge::FrameBridge::Create(argv[1], static_cast<uint32_t>(pixels.size()));
    if (!bridge) return 1;
    for (int level; std::scanf("%d", &level) == 1;) {
        if (level < 0 || level > 255) return 2;
        std::fill(pixels.begin(), pixels.end(), static_cast<uint8_t>(level));
        if (!bridge->Publish(width, height, stride, pixels.data(), static_cast<uint32_t>(pixels.size()))) return 1;
        std::puts("published");
        std::fflush(stdout);
    }
    return 0;
}
