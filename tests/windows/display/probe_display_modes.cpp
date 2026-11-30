#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdio>
#include <cwchar>
#include <string>
#include <set>

// Inspect only a non-primary ScreenBridge extended display. Clone mode must
// first be changed to Extend by the caller before requesting a desktop mode.
int wmain(int argc, wchar_t** argv) {
    const bool apply = argc == 3 && std::wstring(argv[1]) == L"--set";
    if (!(argc == 1 || apply)) {
        std::fwprintf(stderr, L"Usage: probe_display_modes [--set WIDTHxHEIGHT@HZ]\n");
        return 2;
    }
    std::wstring target;
    for (DWORD i = 0;; ++i) {
        DISPLAY_DEVICEW device{};
        device.cb = sizeof(device);
        if (!EnumDisplayDevicesW(nullptr, i, &device, 0)) break;
        if (!(device.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP) ||
            (device.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE) ||
            std::wstring(device.DeviceString) != L"ScreenBridge Display") continue;
        if (!target.empty()) {
            std::fwprintf(stderr, L"Multiple active ScreenBridge displays\n");
            return 1;
        }
        target = device.DeviceName;
    }
    DEVMODEW current{};
    current.dmSize = sizeof(current);
    if (target.empty() || !EnumDisplaySettingsW(target.c_str(), ENUM_CURRENT_SETTINGS, &current)) {
        std::fwprintf(stderr, L"No independent active ScreenBridge extended display found\n");
        return 1;
    }
    auto label = [](const DEVMODEW& mode) {
        return std::to_wstring(mode.dmPelsWidth) + L"x" + std::to_wstring(mode.dmPelsHeight)
             + L"@" + std::to_wstring(mode.dmDisplayFrequency);
    };
    std::wprintf(L"current %ls position %ld %ld\n", label(current).c_str(),
                 current.dmPosition.x, current.dmPosition.y);
    std::set<std::wstring> checked;
    for (DWORD i = 0;; ++i) {
        DEVMODEW mode{};
        mode.dmSize = sizeof(mode);
        if (!EnumDisplaySettingsW(target.c_str(), i, &mode)) break;
        if (mode.dmBitsPerPel != current.dmBitsPerPel) continue;
        auto key = label(mode);
        mode.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY;
        if (ChangeDisplaySettingsExW(target.c_str(), &mode, nullptr, CDS_TEST, nullptr) != DISP_CHANGE_SUCCESSFUL) continue;
        if (apply && key == argv[2]) {
            if (ChangeDisplaySettingsExW(target.c_str(), &mode, nullptr, 0, nullptr) != DISP_CHANGE_SUCCESSFUL) return 1;
            DEVMODEW actual{};
            actual.dmSize = sizeof(actual);
            // Windows may move the origin to keep a left/upper screen touching its neighbour.
            if (!EnumDisplaySettingsW(target.c_str(), ENUM_CURRENT_SETTINGS, &actual) || label(actual) != key) return 1;
            std::wprintf(L"position %ld %ld\n", actual.dmPosition.x, actual.dmPosition.y);
            std::wprintf(L"verified %ls\n", key.c_str());
            return 0;
        }
        if (checked.insert(key).second) {
            std::wprintf(L"available %ls\n", key.c_str());
        }
    }
    if (apply) std::fwprintf(stderr, L"Requested mode unavailable\n");
    return apply || checked.empty() ? 1 : 0;
}
