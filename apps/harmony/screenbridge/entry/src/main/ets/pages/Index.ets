import { AccessoryReconnect } from '../reconnect';
import { open, packetChecksum, DecoderHandle } from 'libscreenbridge_decoder.so';
import { commonEventManager, systemDateTime, usbManager } from '@kit.BasicServicesKit';
import { image } from '@kit.ImageKit';
import { fileIo } from '@kit.CoreFileKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { FrameDecoder, VideoAssembler, VideoPicture, USB_READ_BYTES, decodeControl, encodeControl, encodeFrame } from '../protocol';

@Entry
@Component
struct Index {
  @State status: string = '正在等待电脑建立屏桥';
  @State metrics: string = '';
  @State controlsVisible: boolean = true;
  @State surfaceWidth: number = 1;
  @State surfaceHeight: number = 1;
  @State fillPanel: boolean = true;
  private areaWidth: number = 1;
  private areaHeight: number = 1;
  private videoWidth: number = 1920;
  private videoHeight: number = 1080;

  @State cursorImage: image.PixelMap | undefined = undefined;
  @State cursorVisible: boolean = false;
  @State cursorX: number = 0;
  @State cursorY: number = 0;
  @State cursorWidth: number = 0;
  @State cursorHeight: number = 0;
  private hotspotX: number = 0;
  private hotspotY: number = 0;
  private shapeW: number = 0;
  private shapeH: number = 0;

  private cursorPacket(payload: Uint8Array): void {
    const v = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
    if (payload[4] === 0) { this.cursorVisible = false; return; }
    if (payload.length < 13) { return; }
    const a = v.getUint16(5, true);
    const b = v.getUint16(7, true);
    const c = v.getUint16(9, true);
    const d = v.getUint16(11, true);
    if (payload[4] === 2 && a > 0 && b > 0 && a <= 96 && b <= 96 &&
        c < a && d < b && payload.length === 13 + a * b * 4) {
      this.cursorImage = image.createPixelMapSync(payload.slice(13).buffer as ArrayBuffer, {
        size: { width: a, height: b }, pixelFormat: image.PixelMapFormat.RGBA_8888,
        srcPixelFormat: image.PixelMapFormat.RGBA_8888, alphaType: image.AlphaType.PREMUL
      });
      this.shapeW = a; this.shapeH = b;
      this.hotspotX = c; this.hotspotY = d;
    } else if (payload[4] === 1 && payload.length === 13 && a < c && b < d && this.cursorImage) {
      const sx = this.surfaceWidth / c;
      const sy = this.surfaceHeight / d;
      this.cursorX = (this.areaWidth - this.surfaceWidth) / 2 + (a - this.hotspotX) * sx;
      this.cursorY = (this.areaHeight - this.surfaceHeight) / 2 + (b - this.hotspotY) * sy;
      this.cursorWidth = this.shapeW * sx; this.cursorHeight = this.shapeH * sy;
      this.cursorVisible = true;
    }
  }

  private resizeSurface(): void {
    if (this.fillPanel) {
      this.surfaceWidth = this.areaWidth;
      this.surfaceHeight = this.areaHeight;
      return;
    }
    this.surfaceWidth = Math.min(this.areaWidth, this.areaHeight * this.videoWidth / this.videoHeight);
    this.surfaceHeight = this.surfaceWidth * this.videoHeight / this.videoWidth;
  }

  private frames: number = 0;
  private bytes: number = 0;
  private pictures: number = 0;
  @State busy: boolean = false;
  @State connectionEnabled: boolean = true;
  private pageVisible: boolean = true;
  private reconnect: AccessoryReconnect = new AccessoryReconnect();
  private subscriber: commonEventManager.CommonEventSubscriber | undefined = undefined;
  private candidate: usbManager.USBAccessory | undefined = undefined;
  private readySent: boolean = false;
  private stopping: boolean = false;
  private running: boolean = false;
  private handle: usbManager.USBAccessoryHandle | undefined = undefined;
  private surface: XComponentController = new XComponentController();
  private surfaceId: string = '';
  private display: DecoderHandle | undefined = undefined;
  private sequence: number = 0;

  private sampleTimer: number = -1;
  private sampleTime: number = 0;
  private sampleFrames: number = 0;

  private sampleMetrics(finalSample: boolean): void {
    if (this.display === undefined) { return; }
    const snapshot = this.display.stats();
    const now = systemDateTime.getUptime(systemDateTime.TimeType.ACTIVE);
    const interval = now - this.sampleTime;
    const rate = !finalSample && interval > 0 ?
      `（${((snapshot.surfaceFrames - this.sampleFrames) * 1000 / interval).toFixed(1)}FPS）` : '';
    const first = snapshot.firstOutputMs >= 0 ?
      `，解码首帧提交耗时${snapshot.firstOutputMs.toFixed(1)}ms` : '';
    this.metrics = `解码输入${this.frames}帧（关键帧${this.pictures}，${this.bytes}字节），Surface提交${snapshot.surfaceFrames}帧${rate}${first}`;
    this.sampleTime = now;
    this.sampleFrames = snapshot.surfaceFrames;
  }

  private stop(): void {
    this.cursorVisible = false;
    this.cursorImage = undefined;
    this.controlsVisible = true;
    this.running = false;
    if (this.sampleTimer !== -1) { clearInterval(this.sampleTimer); this.sampleTimer = -1; }
    this.display?.close();
    this.sampleMetrics(true);
    this.display = undefined;
    const handle = this.handle;
    this.handle = undefined;
    if (handle !== undefined) {
      try { usbManager.closeAccessory(handle); }
      catch (e) { this.status = `关闭失败：${(e as BusinessError).code}`; }
    }
  }

  private async requestStop(): Promise<void> {
    if (this.stopping) { return; }
    this.stopping = true;
    this.status = '正在停止';
    const handle = this.handle;
    if (!this.readySent || handle === undefined) {
      this.stop();
      return;
    }
    const timer = setTimeout(() => {
      if (this.handle === handle) { this.stop(); }
    }, 8000);
    try {
      await this.writeFrame(handle, encodeControl('stop', 1, true, false));
    } catch (e) {
      clearTimeout(timer);
      if (this.handle === handle) { this.stop(); }
    }
  }


  private stopWatching(): void {
    const subscriber = this.subscriber;
    this.subscriber = undefined;
    if (subscriber !== undefined) {
      try { commonEventManager.unsubscribe(subscriber); } catch (e) { /* Already unregistered. */ }
    }
    this.candidate = undefined;
    if (this.reconnect.observe(false) === 'stop') { this.requestStop(); }
  }

  aboutToDisappear(): void { this.pageVisible = false; this.stopWatching(); }
  onPageHide(): void { this.pageVisible = false; this.stopWatching(); }
  onPageShow(): void { this.pageVisible = true; this.startWatching(); }

  private async startWatching(): Promise<void> {
    if (!this.pageVisible || !this.connectionEnabled || !this.surfaceId || this.subscriber !== undefined) { return; }
    let pending: commonEventManager.CommonEventSubscriber | undefined = undefined;
    try {
      const sub = commonEventManager.createSubscriberSync({ events: [
        commonEventManager.Support.COMMON_EVENT_USB_ACCESSORY_ATTACHED,
        commonEventManager.Support.COMMON_EVENT_USB_ACCESSORY_DETACHED
      ] });
      pending = sub;
      this.subscriber = sub;
      await commonEventManager.subscribeToEvent(sub, (data: commonEventManager.CommonEventData) => {
        if (this.subscriber !== sub) { return; }
        try {
          this.refreshAccessory();
        } catch (e) {
          this.status = 'USB配件状态读取失败，请重新连接屏桥';
        }
      });
      if (this.subscriber !== sub) {
        commonEventManager.unsubscribe(sub);
        return;
      }
      this.refreshAccessory();
    } catch (e) {
      if (pending !== undefined && pending !== this.subscriber) { return; }
      this.connectionEnabled = false;
      this.stopWatching();
      this.status = '无法监听USB配件，请重新连接屏桥';
    }
  }

  private refreshAccessory(): void {
    const matches = usbManager.getAccessoryList().filter((item: usbManager.USBAccessory) =>
      item.manufacturer === 'ScreenBridge' && item.product === 'USBProbe');
    this.candidate = matches.length === 1 ? matches[0] : undefined;
    console.info('[ScreenBridge] accessory matches=' + matches.length);
    const action = this.reconnect.observe(this.candidate !== undefined);
    if (action === 'stop') { this.stop(); }
    if (action === 'start' && this.candidate !== undefined) { this.connect(this.candidate); }
    if (!this.candidate) {
      this.status = matches.length > 1 ? '发现多个屏桥配件，请只连接一台目标设备' : '等待USB数据线连接';
    }
  }

  private async writeFrame(handle: usbManager.USBAccessoryHandle, payload: Uint8Array): Promise<void> {
    const frame = encodeFrame(this.sequence, payload);
    this.sequence = (this.sequence + 1) >>> 0;
    let offset: number = 0;
    while (offset < frame.length && this.running && this.handle === handle) {
      const end = Math.min(frame.length, offset + 16384);
      const chunk: ArrayBuffer = frame.slice(offset, end).buffer as ArrayBuffer;
      const written = await fileIo.write(handle.accessoryFd, chunk);
      if (written <= 0 || written > end - offset) {
        throw new Error('USB 写入未前进或长度异常');
      }
      offset += written;
    }
  }

  private async connect(accessory: usbManager.USBAccessory): Promise<void> {
    if (this.busy || this.surfaceId.length === 0) { return; }
    this.busy = true;
    this.stopping = false;
    this.readySent = false;
    this.running = true;
    this.sequence = 0;
    this.metrics = '';
    this.frames = 0;
    this.bytes = 0;
    this.pictures = 0;
    try {
      if (!usbManager.hasAccessoryRight(accessory)) {
        console.info('[ScreenBridge] requesting accessory permission');
        this.status = '请允许 USB 配件访问';
        if (!await usbManager.requestAccessoryRight(accessory)) { throw new Error('USB 配件授权被拒绝'); }
      }
      if (!this.running) { return; }
      const handle = usbManager.openAccessory(accessory);
      this.handle = handle;
      this.display = open(this.surfaceId, this.videoWidth, this.videoHeight);
      this.status = '已打开配件，正在通知电脑准备扩展屏';
      // The previous app process may have exited before sending its stop.
      // End that stream before requesting fresh codec configuration and a keyframe.
      await this.writeFrame(handle, encodeControl('stop', 1, true, true));
      await this.writeFrame(handle, encodeControl('capability', 2, true, true));
      await this.writeFrame(handle, encodeControl('ready', 1, true, true));

      if (!this.running) { return; }
      this.readySent = true;
      this.sampleFrames = 0;
      this.sampleTime = systemDateTime.getUptime(systemDateTime.TimeType.ACTIVE);
      let awaitingVideo = true;
      let receivedData = false;
      let sendingReady = false;
      let nextReady = this.sampleTime + 2000;
      this.sampleTimer = setInterval(async () => {
        this.sampleMetrics(false);
        const now = systemDateTime.getUptime(systemDateTime.TimeType.ACTIVE);
        if (receivedData && !awaitingVideo) {
          receivedData = false;
          nextReady = now + 4000;
        }
        if (sendingReady || this.stopping || !this.running || this.handle !== handle || now < nextReady) { return; }
        // WinUSB may reopen without a detach event, including after a helper restart.
        sendingReady = true;
        nextReady = now + (awaitingVideo ? 2000 : 4000);
        try {
          await this.writeFrame(handle, encodeControl('capability', 2, true, true));
          if (this.running && !this.stopping && this.handle === handle) {
            await this.writeFrame(handle, encodeControl('ready', 1, true, true));
          }
        } catch (e) {
          if (this.handle === handle && !this.stopping) { this.stop(); }
        } finally {
          sendingReady = false;
        }
      }, 1000);
      const decoder = new FrameDecoder(packetChecksum);
      const video = new VideoAssembler(2 * 1024 * 1024);
      this.status = '已就绪，等待电脑发送画面';
      const buffer = new ArrayBuffer(USB_READ_BYTES);
      while (this.running) {
        const count = await fileIo.read(handle.accessoryFd, buffer);
        if (!this.running) { break; }
        if (count <= 0) { throw new Error('USB 流已关闭'); }
        receivedData = true;
        decoder.push(new Uint8Array(buffer, 0, count));
        let frame = decoder.take();
        while (frame !== undefined && this.running) {
          const payload = new Uint8Array(frame, 16);
          if (payload.length >= 5 && payload[0] === 83 && payload[1] === 66 &&
              payload[2] === 67 && payload[3] === 85) {
            this.cursorPacket(payload);
          } else if (payload.length === 8 && payload[0] === 83 && payload[1] === 66 &&
              payload[2] === 67 && payload[3] === 49) {
            const control = decodeControl(payload);
            if (control.kind === 'stop' && (control.accept || this.stopping)) {
              this.status = '电脑已停止屏桥会话';
              this.running = false;
              break;
            }
          } else {
            let picture: VideoPicture | undefined = undefined;
            try {
              picture = video.push(payload);
            } catch (pictureError) {
              this.status = '视频包无效，等待下一张关键帧';
            }
            if (picture?.kind === 'capability') {
              awaitingVideo = false;
              if (picture.payload.length !== 5) { throw new Error('无效画面尺寸'); }
              const info = new DataView(picture.payload.buffer, picture.payload.byteOffset, 5);
              const width = info.getUint16(0, true);
              const height = info.getUint16(2, true);
              if (width !== this.videoWidth || height !== this.videoHeight) {
                this.display?.close();
                this.display = open(this.surfaceId, width, height);
                this.videoWidth = width;
                this.videoHeight = height;
                this.resizeSurface();
                this.sampleFrames = 0;
              }
            }
            if (picture?.kind === 'stop') {
              this.running = false;
              this.status = '电脑已停止屏桥会话';
              break;
            }
            if (picture !== undefined && picture.kind === 'frame') {
              const deadline = Date.now() + 1000;
              while (this.running && !this.stopping) {
                if (this.display?.submit(picture.payload, picture.timestampUs, picture.keyframe)) {
                  if (this.frames === 0) { this.controlsVisible = false; }
                  this.frames++;
                  this.bytes += picture.payload.length;
                  if (picture.keyframe) { this.pictures++; }
                  this.status = '正在接收扩展桌面';
                  break;
                }
                if (Date.now() >= deadline) { throw new Error('解码器等待输入缓冲区超时'); }
                await new Promise<void>((resolve: () => void) => setTimeout(resolve, 4));
              }
            }
          }
          frame = decoder.take();
        }
      }
      if (this.status === '已就绪，等待电脑发送画面') { this.status = '已停止'; }
    } catch (e) {
      const error = e as BusinessError;
      if (this.running) { this.status = `通信结束：${error.code ?? ''} ${error.message ?? e}`; }
    } finally {
      this.stop();
      if (this.stopping) { this.status = '已停止'; }
      this.busy = false;
      if (this.reconnect.finish() === 'start' && this.candidate !== undefined) {
        this.connect(this.candidate);
      }
    }
  }

  build() {
    Stack({ alignContent: Alignment.Center }) {
      XComponent({ id: 'desktop', type: XComponentType.SURFACE, controller: this.surface })
        .width(this.surfaceWidth).height(this.surfaceHeight)
        .onLoad(() => {
          this.surfaceId = this.surface.getXComponentSurfaceId();
          this.startWatching();
        })
        .onDestroy(() => {
          this.surfaceId = '';
          this.stopWatching();
        })
      if (this.cursorVisible && this.cursorImage) {
        Image(this.cursorImage).width(this.cursorWidth).height(this.cursorHeight)
          .position({ x: this.cursorX, y: this.cursorY }).hitTestBehavior(HitTestMode.None)
      }
      Row().width('100%').height('100%').onClick(() => {
        if (this.busy) { this.controlsVisible = !this.controlsVisible; }
      })
      if (this.controlsVisible) {
        Column({ space: 12 }) {
          Text(this.status).fontColor(Color.White).fontSize(19)
          if (this.metrics.length > 0) {
            Text(this.metrics).fontColor(Color.White).fontSize(14)
          }
          Row({ space: 16 }) {
            Button('连接屏桥').enabled(!this.busy).onClick(() => {
              this.stopWatching();
              this.connectionEnabled = true;
              this.startWatching();
            })
            Button('停止会话').enabled(this.connectionEnabled).onClick(() => {
              this.connectionEnabled = false;
              this.stopWatching();
              if (!this.busy) { this.status = '已停止'; }
            })
            Button(this.fillPanel ? '切换为等比显示' : '切换为铺满显示').onClick(() => {
              this.fillPanel = !this.fillPanel;
              this.resizeSurface();
              if (this.busy) { this.controlsVisible = false; }
            })
            if (this.busy) {
              Button('隐藏控件').onClick(() => { this.controlsVisible = false; })
            }
          }
        }.padding(18).borderRadius(16).backgroundColor('#DD202020')
      }
    }.width('100%').height('100%').backgroundColor(Color.Black)
    .onAreaChange((_previous: Area, current: Area) => {
      this.areaWidth = Number(current.width);
      this.areaHeight = Number(current.height);
      this.resizeSurface();
    })
  }
}
