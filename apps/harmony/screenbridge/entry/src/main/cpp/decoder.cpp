#include <zlib.h>
#include <napi/native_api.h>
#include <native_window/external_window.h>
#include <hilog/log.h>
#include <multimedia/player_framework/native_avcapability.h>
#include <multimedia/player_framework/native_avcodec_videodecoder.h>
#include <multimedia/player_framework/native_avbuffer.h>
#include <multimedia/player_framework/native_avformat.h>
#include <atomic>
#include <array>
#include <algorithm>
#include <charconv>
#include <chrono>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>

namespace {
constexpr size_t MaxBytes = 2 * 1024 * 1024;
struct Decoder {
    OH_AVCodec* codec = nullptr;
    OHNativeWindow* surface = nullptr;
    std::mutex lock;
    std::deque<std::pair<uint32_t, OH_AVBuffer*>> inputs;
    std::atomic<int32_t> error{0};

    using Clock = std::chrono::steady_clock;
    // Source PTS is in microseconds and has a session-local epoch. Schedule
    // consecutive 60 Hz pictures on the tablet clock, allowing a small margin
    // for decode jitter. Start a new schedule after idle periods or stalls.
    int64_t originPts = -1;
    int64_t originTargetNs = 0;
    int64_t lastSlot = 0;
    int64_t meanLeadNs = 0;
    int64_t presentationTime(int64_t pts, int64_t nowNs) {
        constexpr int64_t periodNs = 16666667;
        constexpr int64_t marginNs = 17000000;
        std::lock_guard<std::mutex> guard(lock);
        if (originPts >= 0 && pts >= originPts && pts - originPts < 3600000000LL) {
            // Quantize against a single source epoch, so a late decode does not
            // permanently shift every subsequent frame by a display period.
            const auto sourceNs = (pts - originPts) * 1000;
            const auto slot = std::max(lastSlot + 1, (sourceNs + periodNs / 2) / periodNs);
            const auto target = originTargetNs + slot * periodNs;
            if (target >= nowNs - periodNs && target <= nowNs + 3 * periodNs) {
                lastSlot = slot;
                const auto leadNs = target - nowNs;
                meanLeadNs += (leadNs - meanLeadNs) / 32;
                // Bring the playout clock back towards one frame of headroom
                // slowly enough to avoid inserting a whole refresh on a late packet.
                originTargetNs += std::clamp<int64_t>((marginNs - meanLeadNs) / 32, -100000, 100000);
                return target;
            }
        }
        originPts = pts;
        originTargetNs = nowNs + marginNs;
        lastSlot = 0;
        meanLeadNs = marginNs;
        return originTargetNs;
    }
    Clock::time_point firstInput;
    bool inputSeen = false;
    uint64_t surfaceFrames = 0;
    double firstOutputMs = -1;
    struct Pending {
        int64_t pts = -1;
        Clock::time_point submitted;
    };
    std::array<Pending, 64> pending{};
    size_t nextPending = 0;
    // Exclusive lower / inclusive upper millisecond buckets, with a final overflow bucket.
    std::array<uint64_t, 502> latencyBins{};
    uint64_t timedFrames = 0;
    int64_t maxUs = 0;

    void Close() {
        if (codec) {
            OH_VideoDecoder_Destroy(codec);
            codec = nullptr;
            if (timedFrames) {
                uint64_t sum = 0;
                size_t p50 = 0, p95 = 0;
                for (size_t i = 0; i < latencyBins.size(); ++i) {
                    sum += latencyBins[i];
                    if (sum * 2 < timedFrames) p50 = i + 1;
                    if (sum * 100 < timedFrames * 95) p95 = i + 1;
                }
                OH_LOG_Print(LOG_APP, LOG_INFO, 0, "ScreenBridge",
                    "decoder timing matched=%{public}llu rendered=%{public}llu p50_bin=%{public}u p95_bin=%{public}u max_us=%{public}lld",
                    static_cast<unsigned long long>(timedFrames), static_cast<unsigned long long>(surfaceFrames),
                    static_cast<unsigned>(p50), static_cast<unsigned>(p95), static_cast<long long>(maxUs));
            }
        }
        if (surface) {
            OH_NativeWindow_DestroyNativeWindow(surface);
            surface = nullptr;
        }
    }
    ~Decoder() { Close(); }
};

void OnInput(OH_AVCodec*, uint32_t index, OH_AVBuffer* buffer, void* context) {
    auto* decoder = static_cast<Decoder*>(context);
    std::lock_guard<std::mutex> guard(decoder->lock);
    decoder->inputs.emplace_back(index, buffer);
}
void OnOutput(OH_AVCodec* codec, uint32_t index, OH_AVBuffer* buffer, void* context) {
    OH_AVCodecBufferAttr attr{};
    const bool hasPts = buffer && OH_AVBuffer_GetBufferAttr(buffer, &attr) == AV_ERR_OK && attr.pts >= 0;
    auto* d = static_cast<Decoder*>(context);
    const auto ready = Decoder::Clock::now().time_since_epoch();
    const auto readyNs = std::chrono::duration_cast<std::chrono::nanoseconds>(ready).count();
    auto result = OH_VideoDecoder_RenderOutputBufferAtTime(codec, index,
        d->presentationTime(hasPts ? attr.pts : -1, readyNs));
    if (result != AV_ERR_OK) {
        d->error = result;
        return;
    }
    const auto now = Decoder::Clock::now();
    std::lock_guard<std::mutex> guard(d->lock);
    if (d->surfaceFrames == 0 && d->inputSeen)
        d->firstOutputMs = std::chrono::duration<double, std::milli>(now - d->firstInput).count();
    ++d->surfaceFrames;
    if (hasPts) {
        for (auto& sample : d->pending) {
            if (sample.pts != attr.pts) continue;
            const auto us = std::chrono::duration_cast<std::chrono::microseconds>(now - sample.submitted).count();
            ++d->latencyBins[std::min<size_t>((us + 999) / 1000, d->latencyBins.size() - 1)];
            d->maxUs = std::max<int64_t>(d->maxUs, us);
            ++d->timedFrames;
            sample.pts = -1;
            break;
        }
    }
}
void OnError(OH_AVCodec*, int32_t code, void* context) {
    static_cast<Decoder*>(context)->error = code;
}
void OnFormat(OH_AVCodec*, OH_AVFormat*, void*) {}

napi_value Fail(napi_env env, const char* message) {
    napi_throw_error(env, nullptr, message);
    return nullptr;
}

napi_value Close(napi_env env, napi_callback_info info) {
    napi_value self;
    void* ptr = nullptr;
    napi_get_cb_info(env, info, nullptr, nullptr, &self, nullptr);
    if (napi_unwrap(env, self, &ptr) != napi_ok || !ptr) return Fail(env, "Invalid decoder");
    static_cast<Decoder*>(ptr)->Close();
    return nullptr;
}

napi_value Stats(napi_env env, napi_callback_info info) {
    napi_value self, object, frames, elapsed;
    void* ptr = nullptr;
    napi_get_cb_info(env, info, nullptr, nullptr, &self, nullptr);
    if (napi_unwrap(env, self, &ptr) != napi_ok || !ptr) return Fail(env, "Invalid decoder");
    auto* d = static_cast<Decoder*>(ptr);
    uint64_t count;
    double latency;
    {
        std::lock_guard<std::mutex> guard(d->lock);
        count = d->surfaceFrames;
        latency = d->firstOutputMs;
    }
    napi_create_object(env, &object);
    napi_create_double(env, static_cast<double>(count), &frames);
    napi_create_double(env, latency, &elapsed);
    napi_set_named_property(env, object, "surfaceFrames", frames);
    napi_set_named_property(env, object, "firstOutputMs", elapsed);
    return object;
}

napi_value Submit(napi_env env, napi_callback_info info) {
    size_t argc = 3, length = 0;
    napi_value args[3], self, result;
    void* ptr = nullptr;
    void* bytes = nullptr;
    napi_typedarray_type type;
    int64_t pts;
    bool key;
    napi_get_cb_info(env, info, &argc, args, &self, nullptr);
    if (argc != 3 || napi_unwrap(env, self, &ptr) != napi_ok || !ptr ||
        napi_get_typedarray_info(env, args[0], &type, &length, &bytes, nullptr, nullptr) != napi_ok ||
        type != napi_uint8_array || !bytes || length == 0 || length > MaxBytes ||
        napi_get_value_int64(env, args[1], &pts) != napi_ok || pts < 0 ||
        napi_get_value_bool(env, args[2], &key) != napi_ok) return Fail(env, "Invalid video access unit");
    auto* d = static_cast<Decoder*>(ptr);
    if (!d->codec || d->error.load()) return Fail(env, "Video decoder unavailable");
    std::pair<uint32_t, OH_AVBuffer*> slot;
    {
        std::lock_guard<std::mutex> guard(d->lock);
        if (d->inputs.empty()) {
            napi_get_boolean(env, false, &result);
            return result;
        }
        slot = d->inputs.front();
        d->inputs.pop_front();
    }
    auto* addr = OH_AVBuffer_GetAddr(slot.second);
    if (!addr || OH_AVBuffer_GetCapacity(slot.second) < static_cast<int32_t>(length))
        return Fail(env, "Decoder input too small");
    std::memcpy(addr, bytes, length);
    OH_AVCodecBufferAttr attr{};
    attr.pts = pts;
    attr.size = static_cast<int32_t>(length);
    attr.flags = key ? AVCODEC_BUFFER_FLAGS_SYNC_FRAME : AVCODEC_BUFFER_FLAGS_NONE;
    if (OH_AVBuffer_SetBufferAttr(slot.second, &attr) != AV_ERR_OK)
        return Fail(env, "Cannot set video buffer attributes");
    {
        std::lock_guard<std::mutex> guard(d->lock);
        const auto now = Decoder::Clock::now();
        d->pending[d->nextPending] = {pts, now};
        d->nextPending = (d->nextPending + 1) % d->pending.size();
        if (!d->inputSeen) {
            d->firstInput = now;
            d->inputSeen = true;
        }
    }
    if (OH_VideoDecoder_PushInputBuffer(d->codec, slot.first) != AV_ERR_OK)
        return Fail(env, "Decoder rejected access unit");
    napi_get_boolean(env, true, &result);
    return result;
}

napi_value Open(napi_env env, napi_callback_info info) {
    size_t argc = 3, length = 0;
    napi_value args[3], object;
    int32_t width = 0, height = 0;
    char text[24]{};
    uint64_t id = 0;
    napi_get_cb_info(env, info, &argc, args, nullptr, nullptr);
    if (argc != 3 || napi_get_value_int32(env, args[1], &width) != napi_ok ||
        napi_get_value_int32(env, args[2], &height) != napi_ok || width <= 0 || width > 2800 ||
        height <= 0 || height > 1840 || napi_get_value_string_utf8(env, args[0], text, sizeof(text), &length) != napi_ok)
        return Fail(env, "Missing display surface");
    auto parsed = std::from_chars(text, text + length, id);
    if (parsed.ec != std::errc{} || parsed.ptr != text + length || !id)
        return Fail(env, "Invalid display surface");
    auto d = std::make_unique<Decoder>();
    if (OH_NativeWindow_CreateNativeWindowFromSurfaceId(id, &d->surface) != 0)
        return Fail(env, "Cannot open display surface");
    d->codec = OH_VideoDecoder_CreateByMime("video/avc");
    if (!d->codec) return Fail(env, "H.264 decoder unavailable");
    auto* hardware = OH_AVCodec_GetCapabilityByCategory("video/avc", false, HARDWARE);
    const bool lowLatency = hardware && OH_AVCapability_IsFeatureSupported(hardware, VIDEO_LOW_LATENCY);
    OH_LOG_Print(LOG_APP, LOG_INFO, 0, "ScreenBridge", "Hardware AVC low latency supported: %{public}d", lowLatency);
    OH_AVCodecCallback callbacks{OnError, OnFormat, OnInput, OnOutput};
    std::unique_ptr<OH_AVFormat, decltype(&OH_AVFormat_Destroy)> format(
        OH_AVFormat_CreateVideoFormat("video/avc", width, height), OH_AVFormat_Destroy);
    if (!format || !OH_AVFormat_SetIntValue(format.get(), OH_MD_KEY_MAX_INPUT_SIZE, MaxBytes) ||
        (lowLatency && !OH_AVFormat_SetIntValue(format.get(), OH_MD_KEY_VIDEO_ENABLE_LOW_LATENCY, 1)) ||
        OH_VideoDecoder_RegisterCallback(d->codec, callbacks, d.get()) != AV_ERR_OK ||
        OH_VideoDecoder_Configure(d->codec, format.get()) != AV_ERR_OK ||
        OH_VideoDecoder_SetSurface(d->codec, d->surface) != AV_ERR_OK ||
        OH_VideoDecoder_Prepare(d->codec) != AV_ERR_OK || OH_VideoDecoder_Start(d->codec) != AV_ERR_OK)
        return Fail(env, "Cannot start H.264 surface decoder");

    OH_NativeWindow_NativeWindowSetScalingModeV2(d->surface, OH_SCALING_MODE_SCALE_TO_WINDOW_V2);

    napi_property_descriptor methods[] = {
        {"submit", nullptr, Submit, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"stats", nullptr, Stats, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"close", nullptr, Close, nullptr, nullptr, nullptr, napi_default, nullptr}
    };
    if (napi_create_object(env, &object) != napi_ok ||
        napi_define_properties(env, object, sizeof(methods) / sizeof(methods[0]), methods) != napi_ok ||
        napi_wrap(env, object, d.get(), [](napi_env, void* ptr, void*) { delete static_cast<Decoder*>(ptr); },
                  nullptr, nullptr) != napi_ok) return Fail(env, "Cannot create decoder handle");
    d.release();
    return object;
}

napi_value PacketChecksum(napi_env env, napi_callback_info info) {
    napi_value arg, backing, result;
    size_t argc = 1, length = 0, offset = 0;
    napi_typedarray_type type;
    void* data = nullptr;
    if (napi_get_cb_info(env, info, &argc, &arg, nullptr, nullptr) != napi_ok || argc != 1 ||
        napi_get_typedarray_info(env, arg, &type, &length, &data, &backing, &offset) != napi_ok ||
        type != napi_uint8_array || length > 65536) return Fail(env, "Invalid USB payload");
    const auto value = crc32(0, static_cast<const Bytef*>(data), static_cast<uInt>(length));
    napi_create_uint32(env, static_cast<uint32_t>(value), &result);
    return result;
}

napi_value Init(napi_env env, napi_value exports) {
    napi_property_descriptor methods[] = {
        {"open", nullptr, Open, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"packetChecksum", nullptr, PacketChecksum, nullptr, nullptr, nullptr, napi_default, nullptr}
    };
    napi_define_properties(env, exports, 2, methods);
    return exports;
}
napi_module module{1, 0, nullptr, Init, "screenbridge_decoder", nullptr, {0}};
}

extern "C" __attribute__((constructor)) void RegisterDecoder() { napi_module_register(&module); }
