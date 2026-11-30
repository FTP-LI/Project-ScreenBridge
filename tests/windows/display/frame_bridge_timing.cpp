#include "frame_bridge.h"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <string>
#include <vector>

int main() {
    constexpr unsigned width = 1920, height = 1080, stride = 4 * width;
    std::vector<uint8_t> pixels(stride * height);
    for (size_t i = 0; i < pixels.size(); ++i) pixels[i] = static_cast<uint8_t>(i * 37);
    auto name = L"Local\\ScreenBridge.Timing." + std::to_wstring(GetCurrentProcessId());
    auto writer = screenbridge::FrameBridge::Create(name, static_cast<uint32_t>(pixels.size()));
    auto reader = screenbridge::FrameBridge::Open(name);
    if (!writer || !reader) return 1;
    screenbridge::FrameView view;
    std::vector<double> elapsed;
    for (unsigned i = 0; i < 35; ++i) {
        pixels[0] = static_cast<uint8_t>(i);
        const auto before = std::chrono::steady_clock::now();
        if (!writer->Publish(width, height, stride, pixels.data(), static_cast<uint32_t>(pixels.size())) ||
            !reader->Latest(view)) return 1;
        const auto after = std::chrono::steady_clock::now();
        if (view.payload != pixels) return 1;
        if (i >= 5) elapsed.push_back(std::chrono::duration<double,std::milli>(after-before).count());
    }
    std::sort(elapsed.begin(), elapsed.end());
    std::printf("1080p BGRA publish+read: n=30 median_ms=%.3f p95_ms=%.3f\n",
                (elapsed[14]+elapsed[15])/2, elapsed[28]);
}
