#include "frame_bridge.h"

#include <sddl.h>

#include <algorithm>
#include <array>
#include <cstring>
#include <limits>
#include <utility>
#if defined(_M_X64)
#include <intrin.h>
#include <wmmintrin.h>
#endif

#pragma comment(lib, "advapi32.lib")

namespace screenbridge
{
    namespace
    {
        constexpr DWORD kCreateFileMappingErrorAlreadyExists = 183;
        constexpr DWORD kPageReadWrite = 0x04;
        constexpr DWORD kMapRead = 0x0004;
        constexpr DWORD kMapWrite = 0x0002;
        constexpr DWORD kEventModifyState = 0x0002;
        constexpr DWORD kSync = 0x00100000;

        bool ValidDimensions(uint32_t width, uint32_t height, uint32_t stride,
                             uint32_t bytes, uint32_t capacity)
        {
            if (width == 0 || height == 0 || stride < width || bytes > capacity)
            {
                return false;
            }
            if (height > std::numeric_limits<uint32_t>::max() / stride)
            {
                return false;
            }
            return bytes == stride * height;
        }
    }

    std::wstring FrameBridge::MappingName(const std::wstring& name)
    {
        if (name.rfind(L"Local\\", 0) == 0 || name.rfind(L"Global\\", 0) == 0)
        {
            return name + L".mapping";
        }
        return L"Global\\ScreenBridge.Frame." + name;
    }

    std::wstring FrameBridge::EventName(const std::wstring& name)
    {
        if (name.rfind(L"Local\\", 0) == 0 || name.rfind(L"Global\\", 0) == 0)
        {
            return name + L".event";
        }
        return L"Global\\ScreenBridge.FrameEvent." + name;
    }

    bool FrameBridge::CreateSecurityAttributes(SECURITY_ATTRIBUTES& attributes, PVOID& descriptor)
    {
        // SYSTEM and administrators get full access; interactive users get
        // read/write access. The descriptor is freed by the caller.
        const wchar_t* sddl = L"D:(A;;GA;;;SY)(A;;GA;;;BA)(A;;GA;;;AU)";
        descriptor = nullptr;
        if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(
                sddl, SDDL_REVISION_1,
                reinterpret_cast<PSECURITY_DESCRIPTOR*>(&descriptor), nullptr))
        {
            return false;
        }
        attributes.nLength = sizeof(attributes);
        attributes.lpSecurityDescriptor = descriptor;
        attributes.bInheritHandle = FALSE;
        return true;
    }

    FrameBridge::FrameBridge(HANDLE mapping, HANDLE event, void* view, uint32_t capacity)
        : mapping_(mapping), event_(event), view_(view), capacity_(capacity)
    {
        InitializeCriticalSection(&lock_);
    }

    FrameBridge::~FrameBridge()
    {
        Close();
        DeleteCriticalSection(&lock_);
    }

    std::unique_ptr<FrameBridge> FrameBridge::Create(const std::wstring& name, uint32_t capacity)
    {
        if (name.empty() || capacity == 0)
        {
            return nullptr;
        }
        SECURITY_ATTRIBUTES attributes{};
        PVOID descriptor = nullptr;
        if (!CreateSecurityAttributes(attributes, descriptor))
        {
            return nullptr;
        }
        const uint64_t total = sizeof(SharedFrameHeader) + capacity;
        if (total > std::numeric_limits<DWORD>::max())
        {
            LocalFree(descriptor);
            return nullptr;
        }
        HANDLE mapping = CreateFileMappingW(
            INVALID_HANDLE_VALUE, &attributes, kPageReadWrite,
            0, static_cast<DWORD>(total), MappingName(name).c_str());
        const DWORD mapping_error = GetLastError();
        HANDLE event = CreateEventW(&attributes, FALSE, FALSE, EventName(name).c_str());
        LocalFree(descriptor);
        if (!mapping || !event || mapping_error == kCreateFileMappingErrorAlreadyExists)
        {
            if (event) CloseHandle(event);
            if (mapping) CloseHandle(mapping);
            return nullptr;
        }
        void* view = MapViewOfFile(mapping, kMapRead | kMapWrite, 0, 0, total);
        if (!view)
        {
            CloseHandle(event);
            CloseHandle(mapping);
            return nullptr;
        }
        auto bridge = std::unique_ptr<FrameBridge>(new FrameBridge(mapping, event, view, capacity));
        auto* header = static_cast<SharedFrameHeader*>(view);
        ZeroMemory(header, sizeof(*header));
        header->magic = kFrameBridgeMagic;
        header->version = kFrameBridgeVersion;
        header->capacity = capacity;
        return bridge;
    }

    std::unique_ptr<FrameBridge> FrameBridge::Open(const std::wstring& name)
    {
        if (name.empty())
        {
            return nullptr;
        }
        HANDLE mapping = OpenFileMappingW(kMapRead, FALSE, MappingName(name).c_str());
        if (!mapping)
        {
            return nullptr;
        }
        HANDLE event = OpenEventW(kSync, FALSE, EventName(name).c_str());
        if (!event)
        {
            CloseHandle(mapping);
            return nullptr;
        }
        void* view = MapViewOfFile(mapping, kMapRead, 0, 0, 0);
        if (!view)
        {
            CloseHandle(event);
            CloseHandle(mapping);
            return nullptr;
        }
        auto* header = static_cast<SharedFrameHeader*>(view);
        if (header->magic != kFrameBridgeMagic || header->version != kFrameBridgeVersion || header->capacity == 0)
        {
            UnmapViewOfFile(view);
            CloseHandle(event);
            CloseHandle(mapping);
            return nullptr;
        }
        return std::unique_ptr<FrameBridge>(new FrameBridge(mapping, event, view, header->capacity));
    }

    // Slicing-by-8 IEEE CRC32. The shared header keeps the original wire checksum.
    static constexpr auto MakeCrcTables()
    {
        std::array<std::array<uint32_t, 256>, 8> tables{};
        for (uint32_t value = 0; value < 256; ++value)
        {
            uint32_t crc = value;
            for (unsigned bit = 0; bit < 8; ++bit)
                crc = (crc >> 1) ^ ((0u - (crc & 1u)) & 0xEDB88320u);
            tables[0][value] = crc;
        }
        for (size_t slice = 1; slice < tables.size(); ++slice)
            for (size_t value = 0; value < 256; ++value)
            {
                const auto previous = tables[slice - 1][value];
                tables[slice][value] = tables[0][previous & 255] ^ (previous >> 8);
            }
        return tables;
    }

    uint32_t FrameBridge::Checksum(const uint8_t* data, uint32_t bytes)
    {
        static constexpr auto table = MakeCrcTables();
        uint32_t crc = 0xFFFFFFFFu;
#if defined(_M_X64)
        static const bool canFold = [] {
            int features[4]{};
            __cpuid(features, 1);
            return (features[2] & (1 << 1)) != 0; // PCLMULQDQ
        }();
        if (canFold && bytes >= 64)
        {
            // Fold each 128-bit block modulo the reflected IEEE polynomial.
            const __m128i factors = _mm_set_epi64x(0xccaa009e, 0x1751997d0);
            __m128i block = _mm_xor_si128(_mm_loadu_si128(reinterpret_cast<const __m128i*>(data)),
                                          _mm_cvtsi32_si128(-1));
            data += 16;
            bytes -= 16;
            if (bytes >= 112)
            {
                // Four independent chains span 512 bits per step. Fold them back
                // in stream order before running the 128-bit tail.
                const __m128i wide = _mm_set_epi64x(0x1c6e41596, 0x154442bd4);
                auto fold = [](__m128i value, __m128i by, __m128i next) {
                    return _mm_xor_si128(next, _mm_xor_si128(_mm_clmulepi64_si128(value, by, 0),
                                                             _mm_clmulepi64_si128(value, by, 0x11)));
                };
                __m128i lanes[4] = {block};
                for (int i = 1; i < 4; ++i)
                    lanes[i] = _mm_loadu_si128(reinterpret_cast<const __m128i*>(data + (i-1)*16));
                data += 48;
                bytes -= 48;
                while (bytes >= 64)
                {
                    for (int i = 0; i < 4; ++i)
                        lanes[i] = fold(lanes[i], wide, _mm_loadu_si128(reinterpret_cast<const __m128i*>(data + i*16)));
                    data += 64;
                    bytes -= 64;
                }
                block = lanes[0];
                for (int i = 1; i < 4; ++i)
                    block = fold(block, factors, lanes[i]);
            }
            while (bytes >= 16)
            {
                const __m128i low = _mm_clmulepi64_si128(block, factors, 0x00);
                const __m128i high = _mm_clmulepi64_si128(block, factors, 0x11);
                block = _mm_xor_si128(_mm_xor_si128(low, high),
                                      _mm_loadu_si128(reinterpret_cast<const __m128i*>(data)));
                data += 16;
                bytes -= 16;
            }
            uint8_t remaining[16];
            _mm_storeu_si128(reinterpret_cast<__m128i*>(remaining), block);
            crc = 0;
            for (const uint8_t value : remaining)
                crc = table[0][(crc ^ value) & 255] ^ (crc >> 8);
        }
#endif
        while (bytes >= 8)
        {
            uint32_t low;
            std::memcpy(&low, data, sizeof(low)); // Windows targets are little endian.
            low ^= crc;
            crc = table[7][low & 255] ^ table[6][(low >> 8) & 255] ^
                  table[5][(low >> 16) & 255] ^ table[4][low >> 24] ^
                  table[3][data[4]] ^ table[2][data[5]] ^ table[1][data[6]] ^ table[0][data[7]];
            bytes -= 8;
            data += 8;
        }
        while (bytes--)
            crc = table[0][(crc ^ *data++) & 255] ^ (crc >> 8);
        return ~crc;
    }

    bool FrameBridge::Publish(uint32_t width, uint32_t height, uint32_t stride,
                              const uint8_t* data, uint32_t bytes, uint32_t sourcePitch, bool swapRedBlue)
    {
        if (data == nullptr || !ValidDimensions(width, height, stride, bytes, capacity_) ||
            (sourcePitch && sourcePitch < stride) || (swapRedBlue && width * uint64_t{4} != stride))
        {
            return false;
        }
        EnterCriticalSection(&lock_);
        if (closed_)
        {
            LeaveCriticalSection(&lock_);
            return false;
        }
        auto* header = static_cast<SharedFrameHeader*>(view_);
        InterlockedIncrement64(&header->sequence);
        uint8_t* payload = reinterpret_cast<uint8_t*>(header + 1);
        if ((!sourcePitch || sourcePitch == stride) && !swapRedBlue)
            std::memcpy(payload, data, bytes);
        else
        {
            if (!sourcePitch) sourcePitch = stride;
            for (uint32_t y = 0; y < height; ++y)
            {
                auto* row = payload + static_cast<size_t>(y) * stride;
                std::memcpy(row, data + static_cast<size_t>(y) * sourcePitch, stride);
                if (swapRedBlue)
                    for (uint32_t x = 0; x < stride; x += 4)
                        std::swap(row[x], row[x + 2]);
            }
        }
        header->width = width;
        header->height = height;
        header->stride = stride;
        header->bytes = bytes;
        header->crc32 = Checksum(payload, bytes);
        MemoryBarrier();
        InterlockedIncrement64(&header->sequence);
        SetEvent(event_);
        LeaveCriticalSection(&lock_);
        return true;
    }

    bool FrameBridge::Latest(FrameView& out, uint64_t previousSequence) const
    {
        EnterCriticalSection(&lock_);
        // Keep the reusable candidate private through validation and release the lock
        // even if a larger display mode requires an allocation that fails.
        const std::unique_ptr<CRITICAL_SECTION, decltype(&LeaveCriticalSection)> guard(&lock_, LeaveCriticalSection);
        if (closed_)
        {
            return false;
        }
        const auto* header = static_cast<const SharedFrameHeader*>(view_);
        const LONG64 first = header->sequence;
        if (first == 0 || static_cast<uint64_t>(first) == previousSequence ||
            (first & 1) != 0 || header->bytes > capacity_)
        {
            return false;
        }
        const uint8_t* payload = reinterpret_cast<const uint8_t*>(header + 1);
        auto& candidate = scratch_;
        candidate.sequence = static_cast<uint64_t>(first);
        candidate.width = header->width;
        candidate.height = header->height;
        candidate.stride = header->stride;
        candidate.bytes = header->bytes;
        if (!ValidDimensions(candidate.width, candidate.height, candidate.stride, candidate.bytes, capacity_))
        {
            return false;
        }
        const uint32_t final_crc = header->crc32;
        candidate.payload.assign(payload, payload + candidate.bytes);
        MemoryBarrier();
        const LONG64 second = header->sequence;
        if (first != second || (second & 1) != 0 || Checksum(candidate.payload.data(), candidate.bytes) != final_crc)
        {
            return false;
        }
        std::swap(out, candidate);
        return true;
    }

    bool FrameBridge::Wait(uint32_t timeout_ms) const
    {
        if (closed_ || !event_)
        {
            return false;
        }
        const DWORD result = WaitForSingleObject(event_, timeout_ms);
        return result == WAIT_OBJECT_0;
    }

#ifdef SCREENBRIDGE_TESTING
    void FrameBridge::CorruptChecksumForTest()
    {
        EnterCriticalSection(&lock_);
        if (!closed_)
        {
            auto* header = static_cast<SharedFrameHeader*>(view_);
            header->crc32 ^= 1u;
        }
        LeaveCriticalSection(&lock_);
    }
#endif

    void FrameBridge::Close()
    {
        EnterCriticalSection(&lock_);
        if (closed_)
        {
            LeaveCriticalSection(&lock_);
            return;
        }
        closed_ = true;
        void* view = view_;
        HANDLE event = event_;
        HANDLE mapping = mapping_;
        view_ = nullptr;
        event_ = nullptr;
        mapping_ = nullptr;
        LeaveCriticalSection(&lock_);
        if (view) UnmapViewOfFile(view);
        if (event) CloseHandle(event);
        if (mapping) CloseHandle(mapping);
    }
}
