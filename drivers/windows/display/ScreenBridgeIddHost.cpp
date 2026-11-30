#include <windows.h>
#include <swdevice.h>
#include <stdio.h>

struct CreationResult { HANDLE event; HRESULT status; };

static VOID WINAPI CreationCallback(HSWDEVICE, HRESULT status, PVOID context, PCWSTR)
{
    auto* result = static_cast<CreationResult*>(context);
    result->status = status;
    SetEvent(result->event);
}

static constexpr wchar_t ServiceName[] = L"ScreenBridgeDisplay";
static SERVICE_STATUS_HANDLE serviceStatus;
static HANDLE stopEvent;

static int RunDisplay(const wchar_t* mode, HANDLE owner = nullptr)
{
    HANDLE created = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (created == nullptr)
    {
        return 1;
    }

    CreationResult result{created, E_PENDING};
    SW_DEVICE_CREATE_INFO info = {};
    info.cbSize = sizeof(info);
    info.pszInstanceId = L"ScreenBridgeIdd";
    info.pszzHardwareIds = L"ScreenBridgeIdd\0\0";
    info.pszzCompatibleIds = L"ScreenBridgeIdd\0\0";
    info.pszDeviceDescription = L"ScreenBridge Display";
    info.CapabilityFlags = SWDeviceCapabilitiesRemovable |
                           SWDeviceCapabilitiesSilentInstall |
                           SWDeviceCapabilitiesDriverRequired;

    HSWDEVICE device = nullptr;
    HRESULT hr = SwDeviceCreate(L"ScreenBridgeIdd", L"HTREE\\ROOT\\0", &info, 0, nullptr,
                                CreationCallback, &result, &device);
    if (FAILED(hr))
    {
        CloseHandle(created);
        wprintf(L"SwDeviceCreate failed: 0x%08lx\n", hr);
        return 1;
    }

    if (WaitForSingleObject(created, 10000) != WAIT_OBJECT_0 || FAILED(result.status))
    {
        wprintf(L"device creation failed or timed out: 0x%08lx\n", result.status);
        SwDeviceClose(device);
        CloseHandle(created);
        return 1;
    }
    CloseHandle(created);
    wprintf(L"device created\n");

    if (owner)
    {
        HANDLE events[] = { owner, stopEvent };
        WaitForMultipleObjects(2, events, FALSE, INFINITE);
    }
    else if (wcscmp(mode, L"--stdin") == 0)
    {
        // Parent closes the pipe on stop. Process exit also signals EOF.
        (void)getchar();
    }
    else while (GetFileAttributesW(mode) == INVALID_FILE_ATTRIBUTES)
    {
        Sleep(200);
    }
    SwDeviceClose(device);
    wprintf(L"device removed\n");
    return 0;
}

static void ReportStatus(DWORD state, DWORD error = NO_ERROR)
{
    SERVICE_STATUS status = {};
    status.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
    status.dwCurrentState = state;
    status.dwControlsAccepted = state == SERVICE_RUNNING ? SERVICE_ACCEPT_STOP : 0;
    status.dwWin32ExitCode = error;
    SetServiceStatus(serviceStatus, &status);
}

static DWORD WINAPI Control(DWORD control, DWORD, void*, void*)
{
    if (control == SERVICE_CONTROL_STOP) SetEvent(stopEvent);
    return NO_ERROR;
}

static void WINAPI ServiceMain(DWORD argc, LPWSTR* argv)
{
    serviceStatus = RegisterServiceCtrlHandlerExW(ServiceName, Control, nullptr);
    if (!serviceStatus) return;
    wchar_t* end = nullptr;
    DWORD pid = argc == 2 ? wcstoul(argv[1], &end, 10) : 0;
    HANDLE owner = pid && end && !*end ? OpenProcess(SYNCHRONIZE, FALSE, pid) : nullptr;
    stopEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (!owner || !stopEvent)
    {
        if (owner) CloseHandle(owner);
        if (stopEvent) CloseHandle(stopEvent);
        ReportStatus(SERVICE_STOPPED, ERROR_INVALID_PARAMETER);
        return;
    }
    ReportStatus(SERVICE_RUNNING);
    int result = RunDisplay(nullptr, owner);
    ReportStatus(SERVICE_STOP_PENDING);
    CloseHandle(owner);
    ReportStatus(SERVICE_STOPPED, result ? ERROR_GEN_FAILURE : NO_ERROR);
    // The control handler may still be returning. The process owns stopEvent until exit.
}

static int RunClient()
{
    SC_HANDLE scm = OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
    if (!scm) return 1;
    SC_HANDLE service = OpenServiceW(scm, ServiceName, SERVICE_START);
    DWORD error = service ? NO_ERROR : GetLastError();
    CloseServiceHandle(scm);
    if (!service)
        return error == ERROR_SERVICE_DOES_NOT_EXIST ? RunDisplay(L"--stdin") : 1;
    wchar_t pid[16];
    swprintf_s(pid, L"%lu", GetCurrentProcessId());
    const wchar_t* args[] = { pid };
    for (int attempt = 0; attempt < 30; ++attempt)
    {
        if (StartServiceW(service, 1, args)) { error = NO_ERROR; break; }
        error = GetLastError();
        if (error != ERROR_SERVICE_ALREADY_RUNNING && error != ERROR_SERVICE_CANNOT_ACCEPT_CTRL) break;
        Sleep(100);
    }
    CloseServiceHandle(service);
    if (error) { fwprintf(stderr, L"StartService failed: %lu\n", error); return 1; }
    // EOF also arrives if the standard-user helper crashes or is closed.
    (void)getchar();
    return 0;
}

int wmain(int argc, wchar_t** argv)
{
    if (argc != 2) return 2;
    if (!wcscmp(argv[1], L"--service"))
    {
        SERVICE_TABLE_ENTRYW table[] = {{const_cast<LPWSTR>(ServiceName), ServiceMain}, {nullptr, nullptr}};
        return StartServiceCtrlDispatcherW(table) ? 0 : 1;
    }
    if (!wcscmp(argv[1], L"--client")) return RunClient();
    return RunDisplay(argv[1]);
}
