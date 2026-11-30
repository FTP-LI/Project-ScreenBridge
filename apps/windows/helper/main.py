"""Dependency-injected helper runtime.

This is the orchestration seam for the future native helper. It subscribes to
PnP before enumerating present devices, forwards presence into HostSession,
and keeps pairing persistence outside the device/transport implementations.
It opens the configured WinUSB interface for AOA control and SBC1 control
frames; it never installs drivers itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import os
import sys
import threading
from pathlib import Path

_HELPER_DIR = str(Path(__file__).resolve().parent)
if _HELPER_DIR not in sys.path:
    sys.path.insert(0, _HELPER_DIR)

from control_message import ControlError, decode_control, encode_control
from device_watch import DeviceWatch
from host_session import HostSession
from pairing import PairingStore
from pnp_source import list_targets, resolve_present_instance, subscribe_targets
from session_machine import ACCESSORY_IDS, SessionMachine
from winusb_transport import WinUsbTransport, enumerate_interface_paths

_PROTOCOL_DIR = str(Path(__file__).resolve().parents[3] / "prototypes" / "usb" / "host")
if _PROTOCOL_DIR not in sys.path:
    sys.path.insert(0, _PROTOCOL_DIR)
from protocol import FrameReader, encode_frame, write_all


class HelperRuntime:
    def __init__(
        self,
        pairing_store: PairingStore,
        subscribe: Callable,
        enumerate_present: Callable[[], Iterable[object]],
        session,
        handshake: Callable[[object], None] | None = None,
        control_opener: Callable[[], object] | None = None,
        stream_session: Callable | None = None,
        device_opener: Callable | None = None,
    ) -> None:
        self.pairing_store = pairing_store
        self.session = session
        self._handshake = handshake
        self._enumerate_present = enumerate_present
        self._control_opener = device_opener
        if self._control_opener is None and control_opener is not None:
            self._control_opener = lambda device: control_opener()
        self._stream_session = stream_session
        self._video_lock = threading.Lock()
        self._video_stop = None
        self._control_lock = threading.Lock()
        self._control_transport = None
        self._control_thread = None
        self._control_key = None
        self._control_cancel = None
        self._started = False
        self._watch = DeviceWatch(
            subscribe,
            enumerate_present,
            on_event=self._on_presence,
        )
        self.session.machine.paired_keys = set(pairing_store.keys())

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        try:
            self._watch.start()
        except Exception:
            self.stop()
            raise

    def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        self._watch.stop()
        self._stop_control()
        self.session.stop("background")

    def pair(self, key: str) -> None:
        self.pairing_store.add(key)
        self.session.machine.paired_keys.add(key)

    def forget(self, key: str) -> None:
        self.pairing_store.forget(key)
        self.session.machine.paired_keys.discard(key)

    def _on_presence(self, kind: str, device: object) -> None:
        before = len(self.session.machine.actions)
        if kind == "remove":
            self._stop_control(device.key)
            self.session.handle(kind, device)
            return
        self.session.handle(kind, device)
        if kind == "arrive" and self._should_read_control(device):
            self._start_control(device)
        new_actions = self.session.machine.actions[before:]
        if kind == "arrive" and self._handshake is not None and "handshake" in new_actions:
            try:
                self._handshake(device)
            except Exception:
                self.session.machine.actions.append("handshake_error")
                self.session.stop("stop")

    def _should_read_control(self, device: object) -> bool:
        return (
            self._control_opener is not None
            and self._started
            and (getattr(device, "vendor_id", 0), getattr(device, "product_id", 0)) in ACCESSORY_IDS
            and bool(getattr(device, "interface_present", False))
            and self.session.machine.phase == "waiting_tablet"
            and self.session.machine.device_key == device.key
        )

    def _start_control(self, device) -> None:
        with self._control_lock:
            thread = self._control_thread
            if thread is not None and thread.is_alive():
                return
            cancel = threading.Event()
            thread = threading.Thread(target=self._control_loop, args=(device, cancel), name="screenbridge-control", daemon=True)
            self._control_cancel = cancel
            self._control_key = device.key
            self._control_thread = thread
            thread.start()

    def _stream_video(self, transport, stopped, control_worker):
        def keyframe_sent():
            with self._control_lock:
                if self._control_thread is control_worker and not stopped.is_set():
                    self.session.machine.note_keyframe()

        try:
            # A previous display host must finish releasing the IDD before reuse.
            with self._video_lock:
                if not stopped.is_set():
                    self._stream_session(transport, stopped, keyframe_sent)
            if not stopped.is_set():
                raise RuntimeError("video worker exited during an active session")
        except Exception as exc:
            with self._control_lock:
                if self._control_thread is not control_worker or stopped.is_set():
                    return
                self.session.machine.actions.append("video_error:" + type(exc).__name__)
            transport.close()  # Wake the control reader and unwind this session.

    def _control_loop(self, device, cancel) -> None:
        worker = threading.current_thread()
        delay = 0.25
        try:
            while not cancel.is_set() and self._control_connection(device):
                if cancel.wait(delay):
                    return
                # The app can close its accessory file without a Windows PnP event.
                # Reopen only the same paired accessory while it is still present.
                present = next((item for item in self._enumerate_present() if item.key == device.key), None)
                with self._control_lock:
                    if self._control_thread is not worker or not self._started or present is None:
                        return
                    self.session.handle("arrive", present)
                    if not self._should_read_control(present):
                        return
                device = present
                delay = min(8, delay * 2)
        finally:
            with self._control_lock:
                if self._control_thread is worker:
                    self._control_thread = None
                    self._control_key = None
                    self._control_cancel = None

    def _control_connection(self, device):
        worker = threading.current_thread()
        machine = self.session.machine
        video_worker = None
        video_stop = threading.Event()
        transport = None
        try:
            transport = self._control_opener(device)
            with self._control_lock:
                if self._control_thread is not worker or not self._started:
                    return
                self._control_transport = transport
            reader = FrameReader(transport.read)
            while True:
                try:
                    _, payload = reader.read_frame(5000)
                except TimeoutError:
                    with self._control_lock:
                        if self._control_thread is not worker or not self._started:
                            return
                    if reader.buffer:
                        raise
                    continue
                with self._control_lock:
                    if self._control_thread is not worker or not self._started:
                        return
                    try:
                        message = decode_control(payload)
                    except ControlError:
                        self.session.rejected_frames += 1
                        continue
                    if message["kind"] == "capability" and message["version"] == 2 and message["paired"] and message["accept"]:
                        if machine.phase == "waiting_tablet":
                            transport.separate_cursor = True
                        continue
                    if (machine.phase == "running" and message["kind"] == "ready"
                            and message["version"] == 1 and message["paired"] and message["accept"]):
                        # A quiet desktop can trigger the tablet's reconnect probe.
                        continue
                    if message["kind"] == "stop" and hasattr(transport, "separate_cursor"):
                        transport.separate_cursor = False
                    previous = machine.phase
                    machine.control(**message)
                    if previous == "waiting_tablet" and machine.phase == "running" and self._stream_session:
                        video_stop = threading.Event()
                        self._video_stop = video_stop
                        video_worker = threading.Thread(
                            target=self._stream_video, args=(transport, video_stop, worker),
                            name="screenbridge-video", daemon=True)
                        video_worker.start()
                    if message["kind"] == "stop":
                        video_stop.set()
                if message["kind"] == "stop" and video_worker is not None:
                    video_worker.join(6)
                    if video_worker.is_alive():
                        raise TimeoutError("video worker did not stop")
                    video_worker = None
                if message["kind"] == "stop" and not message["accept"]:
                    # Wake a tablet blocked in an accessory read after the last video frame.
                    reply = encode_frame(0, encode_control("stop", 1, True, False))
                    write_all(transport.write, reply, 1000)
                with self._control_lock:
                    if self._control_thread is not worker or not self._started:
                        return
                    if message["kind"] == "stop":
                        # The USB device is still attached. Listen for ready again.
                        self.session.handle("arrive", device)
                        if machine.phase != "waiting_tablet":
                            return
        except Exception:
            with self._control_lock:
                if self._control_thread is worker and self._started:
                    machine.actions.append("control_error")
                    machine.stop("read_hang")
                    return True
        finally:
            video_stop.set()
            if transport is not None:
                transport.close()
            if video_worker is not None:
                video_worker.join(6)
            with self._control_lock:
                if self._control_thread is worker:
                    self._control_transport = None
                    self._video_stop = None

    def _stop_control(self, key=None) -> None:
        with self._control_lock:
            if key is not None and self._control_key != key:
                return
            self._control_key = None
            if self._control_cancel is not None:
                self._control_cancel.set()
                self._control_cancel = None
            transport = self._control_transport
            thread = self._control_thread
            if self._video_stop is not None:
                self._video_stop.set()
                self._video_stop = None
            self._control_transport = None
            self._control_thread = None
        if transport is not None:
            transport.close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(1)


def create_aoa_handshake(libusb_path: str | None = None) -> Callable[[object], int]:
    """Build the development AOA callback used before the native C++ port."""
    from aoa_handshake import choose_one, start_accessory

    if libusb_path is None:
        libusb_path = os.environ.get("SCREENBRIDGE_LIBUSB")
    if libusb_path is None and os.name == "nt":
        program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        deveco_usb = program_files / "Huawei/DevEco Studio/sdk/default/openharmony/toolchains/libusb_shared.dll"
        if deveco_usb.is_file():
            libusb_path = str(deveco_usb)

    def handshake(target):
        # Normal-mode devices are bound to the ScreenBridge WinUSB interface.
        # Use WinUsb_ControlTransfer for AOA so the helper does not depend on
        # a libusb filter or on a debug/HDC driver binding.
        if (getattr(target, "vendor_id", 0), getattr(target, "product_id", 0)) == (0x12D1, 0x107E):
            paths = enumerate_interface_paths(resolve_present_instance(target))
            transport = WinUsbTransport.open_first(paths)

            class WinUsbControlDevice:
                def ctrl_transfer(self, direction, request, value, index, data, timeout):
                    return transport.control_transfer(direction, request, value, index, data, timeout)

            try:
                return start_accessory(WinUsbControlDevice(), 5000)
            finally:
                transport.close()

        import usb.backend.libusb1
        import usb.core

        backend = usb.backend.libusb1.get_backend(
            find_library=(lambda _name: libusb_path) if libusb_path else None,
        )
        if backend is None:
            raise RuntimeError("libusb backend unavailable")
        vendor_id = getattr(target, "vendor_id", 0x12D1)
        product_id = getattr(target, "product_id", 0x5000)
        candidates = usb.core.find(
            find_all=True,
            backend=backend,
            idVendor=vendor_id,
            idProduct=product_id,
        )
        device = choose_one(candidates)
        return start_accessory(device, 5000)

    return handshake


def create_runtime(*, pairing_store=None, handshake=None, transport_opener=None, components_dir=None):
    """Create the default Python helper runtime for local U4 validation."""
    store = pairing_store or PairingStore()
    machine = SessionMachine(store.keys())
    def open_device(device):
        instance = resolve_present_instance(device)
        return WinUsbTransport.open_first(enumerate_interface_paths(instance))

    # HostSession's standalone exchange hook is unused by the duplex runtime.
    def control_handle_required():
        raise RuntimeError("running sessions use the paired device control handle")
    session = HostSession(machine, transport_opener or control_handle_required)
    if handshake is None:
        handshake = create_aoa_handshake()
    stream_session = None
    if components_dir is not None:
        from video_session import create_video_session
        stream_session = create_video_session(components_dir)
    return HelperRuntime(
        store, subscribe_targets, list_targets, session, handshake, control_opener=transport_opener, stream_session=stream_session,
        device_opener=None if transport_opener else open_device
    )

def acquire_listener_slot():
    """Keep one foreground or background listener in this Windows login session."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    ctypes.set_last_error(0)
    handle = create(None, False, r"Local\ScreenBridge.Helper.Listener")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(handle)
        return None
    # Windows releases this handle at process exit, including an abnormal exit.
    return handle


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run the ScreenBridge development helper")
    parser.add_argument("--components-dir", type=Path, required=True,
                        help="directory containing the IDD host and frame-reader DLL")
    parser.add_argument("--pair", action="store_true",
                        help="pair the connected reference tablet once before starting the helper")
    parser.add_argument("--pair-if-needed", action="store_true",
                        help="complete first-time pairing if needed, then exit")
    args = parser.parse_args()
    store = PairingStore()
    if args.pair_if_needed and store.keys():
        parser.exit(0)
    listener_slot = acquire_listener_slot()
    if listener_slot is None:
        if args.pair or args.pair_if_needed:
            parser.exit(1, "请先退出已运行的屏桥助手，再开始首次配对。\n")
        parser.exit(0)
    runtime = create_runtime(pairing_store=store, components_dir=args.components_dir)
    if args.pair or args.pair_if_needed:
        from pair_setup import pair_connected_tablet
        try:
            key = pair_connected_tablet(list_targets, create_aoa_handshake(), input)
            runtime.pair(key)
            if args.pair_if_needed:
                parser.exit(0)
        except (RuntimeError, OSError, EOFError, ValueError) as exc:
            parser.exit(1, f"{exc}\n")

    try:
        runtime.start()
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        runtime.stop()
