#include "../../../apps/windows/streaming/frame_bridge.h"

#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

static void expect(bool condition, const char* message)
{
    if (!condition)
    {
        std::fputs(message, stderr);
        std::fputc('\n', stderr);
        std::exit(1);
    }
}

int main()
{
    const std::wstring name = L"Local\\ScreenBridge.g3-test-" + std::to_wstring(GetCurrentProcessId());
    auto producer = screenbridge::FrameBridge::Create(name, 4096);
    expect(producer != nullptr, "producer bridge should create");
    auto consumer = screenbridge::FrameBridge::Open(name);
    expect(consumer != nullptr, "consumer bridge should open");

    screenbridge::FrameView view;
    expect(!consumer->Latest(view), "empty bridge should have no frame");

    // Inspect the shared wire value independently of the consumer's CRC implementation.
    const uint8_t golden[] = {'1','2','3','4','5','6','7','8','9'};
    expect(producer->Publish(9, 1, 9, golden, sizeof(golden)), "publish IEEE CRC vector");
    HANDLE mapping = OpenFileMappingW(FILE_MAP_READ, FALSE, (name + L".mapping").c_str());
    expect(mapping != nullptr, "open checksum header");
    const auto* header = static_cast<const screenbridge::SharedFrameHeader*>(
        MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, sizeof(screenbridge::SharedFrameHeader)));
    expect(header && header->crc32 == 0xCBF43926u, "CRC must match IEEE 123456789 vector");
    std::vector<uint8_t> sample(4097);
    for (size_t i = 0; i < sample.size(); ++i)
        sample[i] = static_cast<uint8_t>((i * 37) ^ (i >> 3));
    uint32_t reference = 0xffffffffu;
    for (uint32_t n = 1; n <= 4096; ++n)
    {
        reference ^= sample[n];
        for (unsigned bit = 0; bit < 8; ++bit)
            reference = (reference >> 1) ^ ((0u - (reference & 1u)) & 0xedb88320u);
        if (n <= 129 || n == 4096)
        {
            expect(producer->Publish(n, 1, n, sample.data() + 1, n), "publish unaligned CRC sample");
            expect(header->crc32 == ~reference, "wire CRC must match bitwise IEEE reference");
        }
    }
    UnmapViewOfFile(header);
    CloseHandle(mapping);

    const uint8_t first[] = {1, 2, 3, 4};
    expect(producer->Publish(2, 2, 2, first, sizeof(first)), "first frame should publish");
    expect(consumer->Wait(1000), "consumer should observe the frame event");
    expect(consumer->Latest(view), "consumer should read first frame");
    expect(view.width == 2 && view.height == 2 && view.stride == 2 && view.bytes == 4, "first frame metadata");
    expect(view.payload == std::vector<uint8_t>({1, 2, 3, 4}), "first frame payload");

    const uint8_t second[] = {9, 8, 7, 6, 5, 4};
    expect(producer->Publish(3, 2, 3, second, sizeof(second)), "second frame should replace first");
    expect(consumer->Latest(view), "consumer should read latest frame");
    expect(view.sequence > 0 && view.payload == std::vector<uint8_t>({9, 8, 7, 6, 5, 4}), "latest payload");

    const auto validSequence = view.sequence;
    const auto validPayload = view.payload;
    producer->CorruptChecksumForTest();
    expect(!consumer->Latest(view), "CRC corruption must reject the frame");
    expect(view.sequence == validSequence && view.payload == validPayload, "rejected frame must preserve last valid output");

    expect(!producer->Publish(0, 1, 1, second, 1), "zero width rejected");
    expect(!producer->Publish(3, 2, 3, second, 5), "short payload rejected");
    expect(!producer->Publish(9, 9, 9, second, sizeof(second)), "capacity rejected");

    const uint8_t padded[] = {1,2,3,4,99,99,5,6,7,8,99,99};
    expect(producer->Publish(1, 2, 4, padded, 8, 6), "padded GPU rows publish");
    expect(consumer->Latest(view) && view.payload == std::vector<uint8_t>({1,2,3,4,5,6,7,8}),
           "BGRA rows exclude padding");
    expect(producer->Publish(1, 2, 4, padded, 8, 6, true), "RGBA conversion publishes");
    expect(consumer->Latest(view) && view.payload == std::vector<uint8_t>({3,2,1,4,7,6,5,8}),
           "RGBA rows convert to BGRA before checksum");
    expect(!producer->Publish(1, 2, 4, padded, 8, 3), "short source pitch rejected");

    producer->Close();
    producer->Close();
    consumer->Close();
    consumer->Close();
    return 0;
}
