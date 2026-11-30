"""Exercise WinUSB request lifetimes with deliberately delayed OS completions."""
import ctypes
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows/helper"))
from winusb_transport import (_CtypesWinUsbBackend, ERROR_IO_PENDING, ERROR_OPERATION_ABORTED,
                             TransportClosed, WAIT_OBJECT_0, WAIT_TIMEOUT)


@unittest.skipUnless(sys.platform == "win32", "uses Windows thread-local last error")
class NativeRequestTests(unittest.TestCase):
    def test_query_pipe_uses_windows_sdk_layout(self):
        from winusb_transport import _WINUSB_PIPE_INFORMATION as Pipe
        self.assertEqual(ctypes.sizeof(Pipe), 12)
        self.assertEqual((Pipe.PipeId.offset, Pipe.MaximumPacketSize.offset, Pipe.Interval.offset), (4, 6, 8))

    def setUp(self):
        self.backend = _CtypesWinUsbBackend.__new__(_CtypesWinUsbBackend)
        self.kernel = self.backend._kernel32 = Mock()
        self.usb = self.backend._winusb = Mock()
        self.kernel.CreateEventW.side_effect = [100, 101, 102]
        self.session = dict(file=1, interface=2, in_pipe=129, out_pipe=2,
                            closed=False, active=0, lock=threading.Lock())

        def pending(*args):
            ctypes.set_last_error(ERROR_IO_PENDING)
            return False

        self.usb.WinUsb_ReadPipe.side_effect = pending
        self.usb.WinUsb_WritePipe.side_effect = pending
        self.usb.WinUsb_ControlTransfer.side_effect = pending

    def test_duplex_close_holds_file_and_interface_until_both_completions(self):
        submitted = threading.Barrier(3)
        complete = threading.Event()

        def wait(event, timeout):
            submitted.wait(3)
            if not complete.wait(3):
                raise AssertionError("completion not released")
            return WAIT_OBJECT_0

        def cancelled(*args):
            ctypes.set_last_error(ERROR_OPERATION_ABORTED)
            return False

        self.kernel.WaitForSingleObject.side_effect = wait
        self.kernel.GetOverlappedResult.side_effect = cancelled
        with ThreadPoolExecutor(2) as pool:
            read = pool.submit(self.backend.read, self.session, 129, 64, 5000)
            write = pool.submit(self.backend.write, self.session, 2, b"video", 5000)
            try:
                submitted.wait(3)
                self.backend.close(self.session)
                self.backend.close(self.session)
                self.kernel.CancelIoEx.assert_called_once_with(1, None)
                self.assertEqual(self.usb.WinUsb_AbortPipe.call_count, 2)
                self.usb.WinUsb_Free.assert_not_called()
                with self.assertRaises(TransportClosed):
                    self.backend.read(self.session, 129, 64, 5000)
                self.assertEqual(self.usb.WinUsb_ReadPipe.call_count, 1)
            finally:
                complete.set()
            for future in (read, write):
                with self.assertRaises(TransportClosed):
                    future.result(timeout=3)
        self.usb.WinUsb_Free.assert_called_once_with(2)
        self.assertEqual(self.kernel.CloseHandle.call_args_list[-1].args, (1,))

    def test_control_timeout_drains_specific_request_before_event_release(self):
        draining = threading.Event()
        complete = threading.Event()
        self.kernel.WaitForSingleObject.return_value = WAIT_TIMEOUT

        def drain(handle, request, transferred, wait):
            self.assertTrue(wait)
            self.assertEqual(self.kernel.CancelIoEx.call_args.args, (handle, request))
            draining.set()
            self.assertTrue(complete.wait(3))
            ctypes.set_last_error(ERROR_OPERATION_ABORTED)
            return False

        self.kernel.GetOverlappedResult.side_effect = drain
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.backend.control, self.session, 192, 51, 0, 0, 2, 20)
            try:
                self.assertTrue(draining.wait(3))
                self.backend.close(self.session)
                self.usb.WinUsb_Free.assert_not_called()
                self.kernel.CloseHandle.assert_not_called()
            finally:
                complete.set()
            with self.assertRaises(TimeoutError):
                future.result(timeout=3)
        self.usb.WinUsb_Free.assert_called_once_with(2)
        self.assertEqual([call.args[0] for call in self.kernel.CloseHandle.call_args_list], [100, 1])

    def test_read_returns_bytes_if_completion_wins_timeout_race(self):
        def pending(interface, pipe, buffer, length, transferred, request):
            ctypes.memmove(buffer, b"stop", 4)
            ctypes.set_last_error(ERROR_IO_PENDING)
            return False

        def completed(handle, request, transferred, wait):
            self.assertTrue(wait)
            ctypes.cast(transferred, ctypes.POINTER(ctypes.c_ulong))[0] = 4
            return True

        self.usb.WinUsb_ReadPipe.side_effect = pending
        self.kernel.WaitForSingleObject.return_value = WAIT_TIMEOUT
        self.kernel.GetOverlappedResult.side_effect = completed
        self.assertEqual(self.backend.read(self.session, 129, 64, 5), b"stop")
        self.backend.close(self.session)
        self.usb.WinUsb_Free.assert_called_once_with(2)
