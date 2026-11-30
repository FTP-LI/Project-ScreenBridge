import argparse
import ctypes as ct
import subprocess
import uuid
from pathlib import Path

def validate(dll_path, publisher_path):
    uint = ct.c_uint32
    pointer = ct.POINTER
    dll = ct.CDLL(str(dll_path.resolve()))
    dll.OpenFrameReader.argtypes = [ct.c_wchar_p]
    dll.OpenFrameReader.restype = ct.c_void_p
    dll.CloseFrameReader.argtypes = [ct.c_void_p]
    dll.ReadFrame.argtypes = [ct.c_void_p, uint, pointer(uint), pointer(uint),
                              pointer(uint), pointer(uint), pointer(ct.c_void_p)]
    name = 'Local\\ScreenBridge.NotifyTest.' + uuid.uuid4().hex
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    kernel.OpenEventW.argtypes = [uint, ct.c_int, ct.c_wchar_p]
    kernel.OpenEventW.restype = ct.c_void_p
    kernel.WaitForSingleObject.argtypes = [ct.c_void_p, uint]
    kernel.CloseHandle.argtypes = [ct.c_void_p]
    with subprocess.Popen([str(publisher_path.resolve()),name], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        def publish(level):
            proc.stdin.write(f'{level}\n')
            proc.stdin.flush()
            assert proc.stdout.readline().strip() == 'published'
        publish(30)
        handle = dll.OpenFrameReader(name)
        event = kernel.OpenEventW(0x100000, False, name + '.event')
        try:
            assert handle and event
            width, height, stride, size = (uint() for _ in range(4))
            pixels = ct.c_void_p()
            def read():
                return dll.ReadFrame(handle, 0, ct.byref(width), ct.byref(height), ct.byref(stride),
                                     ct.byref(size), ct.byref(pixels))
            for level in (30, 200):
                if level == 200:
                    publish(level)
                assert kernel.WaitForSingleObject(event, 0) == 0
                assert read() == 1, 'published frame missed after another observer consumed the event'
                assert (width.value, height.value) == (1920, 1080)
                assert ct.c_ubyte.from_address(pixels.value).value == level
                assert read() == 0, 'same frame delivered twice'
        finally:
            if event: kernel.CloseHandle(event)
            if handle: dll.CloseFrameReader(handle)
            proc.stdin.close()

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Verify frame availability after a consumed shared notification.')
    parser.add_argument('dll', type=Path)
    parser.add_argument('publisher', type=Path)
    args = parser.parse_args()
    validate(args.dll, args.publisher)
    print('Both published frames read once after consuming both notifications.')
