"""Read the attached ScreenBridge accessory's negotiated speed from its Windows USB hub."""
import argparse
import ctypes as ct
from ctypes import wintypes as w
import json
from pathlib import Path
import struct
import subprocess
from uuid import UUID


def read_link():
    query = """
    $ErrorActionPreference='Stop'
    $d=@(Get-PnpDevice -PresentOnly | Where-Object InstanceId -match '^USB\\\\VID_18D1&PID_2D0[01]\\\\')
    if($d.Count -ne 1){throw 'Expected one ScreenBridge accessory'}
    $parent=(Get-PnpDeviceProperty -InstanceId $d[0].InstanceId -KeyName DEVPKEY_Device_Parent).Data
    $port=(Get-PnpDeviceProperty -InstanceId $d[0].InstanceId -KeyName DEVPKEY_Device_Address).Data
    ConvertTo-Json -Compress @{parent=$parent;port=$port}
    """
    device = json.loads(subprocess.check_output(["powershell", "-NoProfile", "-Command", query]))
    hub_class = ct.create_string_buffer(UUID("f18a0e88-c30c-11d0-8815-00a0c906bed8").bytes_le)
    cfg = ct.WinDLL("cfgmgr32")
    size = w.ULONG()
    if cfg.CM_Get_Device_Interface_List_SizeW(ct.byref(size), hub_class, device["parent"], 0):
        raise RuntimeError("Could not enumerate parent hub interfaces")
    paths = ct.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_Interface_ListW(hub_class, device["parent"], paths, size, 0) or not paths.value:
        raise RuntimeError("Missing parent USB hub interface")
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = w.HANDLE
    handle = kernel.CreateFileW(paths.value, 0, 3, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())

    def inspect(function, request, length):
        buf = ct.create_string_buffer(request, length)
        returned = w.DWORD()
        if not kernel.DeviceIoControl(w.HANDLE(handle), (0x22 << 16) | (function << 2),
                                      buf, length, buf, length, ct.byref(returned), None):
            raise ct.WinError(ct.get_last_error())
        return buf.raw[:returned.value]

    try:
        port = device["port"]
        ex = inspect(274, struct.pack("<I", port), 4096)
        if len(ex) < 35 or struct.unpack_from("<HH", ex, 12) not in ((0x18d1, 0x2d00), (0x18d1, 0x2d01)):
            raise RuntimeError("Hub descriptor does not match the active accessory")
        if struct.unpack_from("<I", ex, 31)[0] != 1:
            raise RuntimeError("Hub port is not connected")
        v2 = inspect(279, struct.pack("<4I", port, 16, 4, 0), 16)
        _, _, protocols, flags = struct.unpack("<4I", v2)
        return dict(hub_port=port, speed_code=ex[23], superspeed_active=bool(flags & 1),
                    superspeedplus_active=bool(flags & 4), port_protocol_mask=protocols)
    finally:
        kernel.CloseHandle(w.HANDLE(handle))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps(read_link(), indent=2)
    print(result)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
