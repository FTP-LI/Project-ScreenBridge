// Decode the ScreenBridge driver's EventWriteString payloads from a Windows ETL.
#include <windows.h>
#include <evntrace.h>
#include <evntcons.h>
#include <cstdio>
#include <cstring>
#include <string>

static unsigned frames, malformed;
static void WINAPI onRecord(EVENT_RECORD* record) {
    constexpr GUID provider = {0xc8cbd4e5,0x2b4a,0x4c76,{0xab,0xe1,0x21,0xa0,0xed,0x69,0x34,0x61}};
    if (!IsEqualGUID(record->EventHeader.ProviderId, provider) ||
        !(record->EventHeader.Flags & EVENT_HEADER_FLAG_STRING_ONLY)) return;
    size_t bytes = record->UserDataLength;
    if (!bytes || bytes % sizeof(wchar_t)) { ++malformed; return; }
    std::wstring message(bytes / sizeof(wchar_t), L'\0');
    std::memcpy(message.data(), record->UserData, bytes);
    if (message.back() != L'\0') { ++malformed; return; }
    unsigned number;
    unsigned long long display, acquired, submitted, mapped, ended;
    if (swscanf_s(message.c_str(), L"frame %u %llu %llu %llu %llu %llu",
                  &number, &display, &acquired, &submitted, &mapped, &ended) != 6) {
        ++malformed; return;
    }
    std::printf("%lu %lu %u %llu %llu %llu %llu %llu\n", record->EventHeader.ProcessId,
                record->EventHeader.ThreadId, number, display, acquired, submitted, mapped, ended);
    ++frames;
}

int wmain(int argc, wchar_t** argv) {
    if (argc != 2) return 2;
    EVENT_TRACE_LOGFILEW log{};
    log.LogFileName = argv[1];
    log.ProcessTraceMode = PROCESS_TRACE_MODE_EVENT_RECORD;
    log.EventRecordCallback = onRecord;
    auto trace = OpenTraceW(&log);
    if (trace == INVALID_PROCESSTRACE_HANDLE) {
        std::fprintf(stderr, "OpenTrace failed: %lu\n", GetLastError());
        return 1;
    }
    std::printf("%lld\n", log.LogfileHeader.PerfFreq.QuadPart);
    ULONG result = ProcessTrace(&trace, 1, nullptr, nullptr);
    CloseTrace(trace);
    if (result || !frames || malformed || log.LogfileHeader.EventsLost || log.LogfileHeader.BuffersLost) {
        std::fprintf(stderr, "ProcessTrace=%lu frames=%u malformed=%u lostEvents=%lu lostBuffers=%lu\n",
                     result, frames, malformed, log.LogfileHeader.EventsLost, log.LogfileHeader.BuffersLost);
        return 1;
    }
    return 0;
}
