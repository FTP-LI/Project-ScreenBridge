"""Exercise real NVENC geometry changes without restarting the sender transport."""
from pathlib import Path
import sys
import threading
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"apps/windows/streaming"))
import av
from display_stream import send_display

class Sink:
    def __init__(self):
        self.decoded = []
        self.indices = []
        self.stops = []
    def send_capability(self, width, height, fps):
        assert fps == 60
        self.decoder = av.CodecContext.create("h264","r")
        self.geometry = width,height
    def send_access_unit(self, index, timestamp_us, keyframe, payload):
        self.indices.append(index)
        for frame in self.decoder.decode(av.Packet(payload)):
            assert (frame.width,frame.height) == self.geometry
            self.decoded.append(self.geometry)
    def send_stop(self, index):
        self.stops.append(index)

def frames():
    for i,(w,h) in enumerate([(1400,920),(2100,1380),(2800,1840),(1920,1080)]):
        yield (w,h),(i*16667,w*4,bytes([32,64,96,255])*(w*h))

if __name__=="__main__":
    sink=Sink()
    with patch("display_stream.bridge_frames", return_value=frames()):
        send_display(sink,None,threading.Event())
    assert sink.indices==[0,1,2,3] and sink.stops==[4]
    assert sink.decoded==[(1400,920),(2100,1380),(2800,1840),(1920,1080)]
    print(sink.decoded)
