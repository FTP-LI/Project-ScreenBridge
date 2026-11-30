#include "frame_bridge.h"
#include <new>

// Each reader belongs to a single encoding worker. Pixel storage stays valid
// until the next read or close, so the worker can copy it into its encoder.
namespace {
struct Reader {
    std::unique_ptr<screenbridge::FrameBridge> bridge;
    screenbridge::FrameView frame;
};
}
extern "C" {
__declspec(dllexport) void* OpenFrameReader(const wchar_t* name) noexcept {
    try {
        if (!name) return nullptr;
        auto bridge = screenbridge::FrameBridge::Open(name);
        if (!bridge) return nullptr;
        return new Reader{std::move(bridge), {}};
    } catch (...) { return nullptr; }
}

__declspec(dllexport) int ReadFrame(void* handle, uint32_t waitMs, uint32_t* width,
    uint32_t* height, uint32_t* stride, uint32_t* bytes, const uint8_t** pixels) noexcept {
    auto* reader = static_cast<Reader*>(handle);
    if (!reader || !width || !height || !stride || !bytes || !pixels) return -1;
    try {
        const auto previous = reader->frame.sequence;
        if (!reader->bridge->Latest(reader->frame, previous)) {
            if (!waitMs) return 0;
            // The event is shared and auto-reset. Another reader can consume
            // the notification while the newer frame remains in the mapping.
            reader->bridge->Wait(waitMs);
            if (!reader->bridge->Latest(reader->frame, previous)) return 0;
        }
        const auto& frame = reader->frame;
        *width = frame.width;
        *height = frame.height;
        *stride = frame.stride;
        *bytes = frame.bytes;
        *pixels = frame.payload.data();
        return 1;
    } catch (...) { return -1; }
}

__declspec(dllexport) void CloseFrameReader(void* handle) noexcept { delete static_cast<Reader*>(handle); }
}
