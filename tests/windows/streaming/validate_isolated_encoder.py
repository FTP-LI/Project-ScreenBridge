"""Check that the packaged interpreter can spawn, stream and release an isolated encoder."""
import argparse
import multiprocessing
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/windows/helper"))
from video_session import _encode_session


def validate(build):
    scope = "Local\\ScreenBridge.EncoderTest." + uuid.uuid4().hex
    context = multiprocessing.get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    cancelled = context.Event()
    with receive, send, subprocess.Popen(
        [str(build / "frame_stream_publisher.exe"), scope],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as publisher:
        worker = context.Process(target=_encode_session,
                                 args=(build / "ScreenBridgeFrameReader.dll", send, cancelled),
                                 kwargs={"name": scope})
        worker.start()
        try:
            send.close()
            for index, luma in enumerate((20, 200)):
                publisher.stdin.write(f"{luma}\n")
                publisher.stdin.flush()
                assert publisher.stdout.readline().strip() == "published"
                assert receive.poll(8), "encoder timed out"
                kind, args = receive.recv()
                if index == 0:
                    assert (kind, args) == ("capability", (1920, 1080, 60))
                    assert receive.poll(8), "first frame timed out"
                    kind, args = receive.recv()
                assert kind == "frame" and args[0] == index and args[3]
            assert "av" not in sys.modules
            cancelled.set()
            worker.join(4)
            assert worker.exitcode == 0 and receive.poll(1)
            assert receive.recv() == ("stop", (2,))
        finally:
            if worker.is_alive():
                worker.terminate()
                worker.join()
            worker.close()
            publisher.stdin.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    validate(parser.parse_args().build.resolve(strict=True))
    print("Two encoded frames received, encoder exited, PyAV absent from parent.")
