export const MAX_PAYLOAD: number = 65536;
// MRO-W00 rejects larger accessory reads (32 KiB and 65552 bytes return EINVAL).
export const USB_READ_BYTES: number = 16384;

export const CONTROL_MAGIC: string = 'SBC1';
export const CONTROL_VERSION: number = 1;

export interface ControlMessage {
  kind: string;
  version: number;
  paired: boolean;
  accept: boolean;
}

const CONTROL_KINDS: Array<string> = ['capability', 'ready', 'stop'];

export function encodeControl(kind: string, version: number, paired: boolean, accept: boolean): Uint8Array {
  const kindIndex: number = CONTROL_KINDS.indexOf(kind);
  if (kindIndex < 0 || !Number.isInteger(version) || version < 0 || version > 0xFFFF) {
    throw new Error('invalid SBC1 control message');
  }
  const bytes: Uint8Array = new Uint8Array(8);
  bytes[0] = 83;
  bytes[1] = 66;
  bytes[2] = 67;
  bytes[3] = 49;
  bytes[4] = kindIndex + 1;
  bytes[5] = version & 0xFF;
  bytes[6] = (version >>> 8) & 0xFF;
  bytes[7] = (paired ? 1 : 0) | (accept ? 2 : 0);
  return bytes;
}

export function decodeControl(payload: Uint8Array): ControlMessage {
  if (payload.length !== 8 || payload[0] !== 83 || payload[1] !== 66 ||
      payload[2] !== 67 || payload[3] !== 49 || payload[4] < 1 || payload[4] > 3 ||
      payload[7] > 3) {
    throw new Error('invalid SBC1 control message');
  }
  return {
    kind: CONTROL_KINDS[payload[4] - 1],
    version: payload[5] | (payload[6] << 8),
    paired: (payload[7] & 1) !== 0,
    accept: (payload[7] & 2) !== 0
  };
}

function makeCrcTable(): Uint32Array {
  const table = new Uint32Array(256);
  for (let index = 0; index < table.length; index++) {
    let value = index;
    for (let bit = 0; bit < 8; bit++) {
      value = (value >>> 1) ^ ((value & 1) !== 0 ? 0xEDB88320 : 0);
    }
    table[index] = value;
  }
  return table;
}

const crcTable = makeCrcTable();

export function crc32(bytes: Uint8Array): number {
  let crc = 0xFFFFFFFF;
  for (let i = 0; i < bytes.length; i++) {
    crc = (crc >>> 8) ^ crcTable[(crc ^ bytes[i]) & 0xFF];
  }
  return (crc ^ 0xFFFFFFFF) >>> 0;
}

export function encodeFrame(sequence: number, payload: Uint8Array): Uint8Array {
  if (!Number.isInteger(sequence) || sequence < 0 || sequence > 0xFFFFFFFF || payload.length > MAX_PAYLOAD) {
    throw new Error('invalid SBP1 frame');
  }
  const frame: Uint8Array = new Uint8Array(16 + payload.length);
  frame[0] = 83;
  frame[1] = 66;
  frame[2] = 80;
  frame[3] = 49;
  const view: DataView = new DataView(frame.buffer);
  view.setUint32(4, sequence >>> 0, true);
  view.setUint32(8, payload.length, true);
  view.setUint32(12, crc32(payload), true);
  frame.set(payload, 16);
  return frame;
}

// Retain incomplete frames across USB reads; reject before allocating from an untrusted length.
export class FrameDecoder {
  private pending: Uint8Array = new Uint8Array(MAX_PAYLOAD + 16 + USB_READ_BYTES);
  private start: number = 0;
  private end: number = 0;
  private check: (bytes: Uint8Array) => number;

  constructor(check: (bytes: Uint8Array) => number = crc32) {
    this.check = check;
  }

  push(chunk: Uint8Array): void {
    if (this.end - this.start + chunk.length > this.pending.length) {
      throw new Error('Receive buffer limit exceeded');
    }
    if (this.end + chunk.length > this.pending.length) {
      this.pending.copyWithin(0, this.start, this.end);
      this.end -= this.start;
      this.start = 0;
    }
    this.pending.set(chunk, this.end);
    this.end += chunk.length;
  }

  take(): ArrayBuffer | undefined {
    if (this.end - this.start < 16) { return undefined; }
    const header = new DataView(this.pending.buffer, this.start, 16);
    if (header.getUint32(0) !== 0x53425031) { throw new Error('Invalid SBP1 magic'); }
    const length = header.getUint32(8, true);
    if (length > MAX_PAYLOAD) { throw new Error('Payload exceeds 65536 bytes'); }
    const next = this.start + 16 + length;
    if (this.end < next) { return undefined; }
    if (this.check(this.pending.subarray(this.start + 16, next)) !== header.getUint32(12, true)) {
      throw new Error('CRC32 mismatch');
    }
    const frame = this.pending.slice(this.start, next);
    this.start = next;
    if (this.start === this.end) { this.start = 0; this.end = 0; }
    return frame.buffer;
  }
}

export interface VideoPicture {
  kind: string;
  accessUnit: number;
  timestampUs: number;
  keyframe: boolean;
  payload: Uint8Array;
}

const VIDEO_HEADER: number = 22;
const MAX_FRAGMENTS: number = 256;

// Reassemble one SBV1 access unit. A newer unit replaces an unfinished one,
// and a delta is kept only after a keyframe has been delivered.
export class VideoAssembler {
  dropped: number = 0;
  discarded: number = 0;
  private readonly maxBytes: number;
  private synced: boolean = false;
  private unit: number = -1;
  private count: number = 0;
  private flags: number = 0;
  private timestamp: number = 0;
  private parts: Array<Uint8Array | undefined> = [];
  private stored: number = 0;

  constructor(maxBytes: number) {
    if (maxBytes < 1) { throw new Error('invalid assembly limit'); }
    this.maxBytes = maxBytes;
  }

  retained(): number {
    return this.stored;
  }

  push(packet: Uint8Array): VideoPicture | undefined {
    if (packet.byteLength < VIDEO_HEADER) { throw new Error('short video packet'); }
    const view: DataView = new DataView(packet.buffer, packet.byteOffset, packet.byteLength);
    if (view.getUint8(0) !== 83 || view.getUint8(1) !== 66 || view.getUint8(2) !== 86 || view.getUint8(3) !== 49) {
      throw new Error('invalid video magic');
    }
    const kind: number = view.getUint8(4);
    const flags: number = view.getUint8(5);
    const accessUnit: number = view.getUint32(6, true);
    const timestampUs: number = view.getUint32(10, true) + view.getUint32(14, true) * 0x100000000;
    const index: number = view.getUint16(18, true);
    const count: number = view.getUint16(20, true);
    if (kind !== 1 && kind !== 2 && kind !== 3) { throw new Error('unknown video message'); }
    if (flags > 1 || count < 1 || count > MAX_FRAGMENTS || index >= count) {
      throw new Error('invalid video packet');
    }
    const payload: Uint8Array = packet.subarray(VIDEO_HEADER);
    if (payload.byteLength > MAX_PAYLOAD - VIDEO_HEADER) { throw new Error('fragment exceeds SBP1 payload'); }
    if (kind !== 2) {
      return {
        kind: kind === 1 ? 'capability' : 'stop',
        accessUnit: accessUnit,
        timestampUs: timestampUs,
        keyframe: false,
        payload: payload
      };
    }
    if (this.unit !== accessUnit) {
      if (this.unit !== -1) {
        this.dropped++;
        this.synced = false;
      }
      this.unit = accessUnit;
      this.count = count;
      this.flags = flags;
      this.timestamp = timestampUs;
      this.parts = new Array<Uint8Array | undefined>(count);
      this.stored = 0;
    }
    if (count !== this.count || flags !== this.flags || timestampUs !== this.timestamp) {
      this.lose();
      throw new Error('fragment metadata mismatch');
    }
    const previous: Uint8Array | undefined = this.parts[index];
    if (previous !== undefined && !sameBytes(previous, payload)) {
      this.lose();
      throw new Error('conflicting fragment');
    }
    if (previous === undefined && this.stored + payload.byteLength > this.maxBytes) {
      this.lose();
      throw new Error('access unit exceeds assembly limit');
    }
    if (previous === undefined) {
      this.parts[index] = payload.slice();
      this.stored += payload.byteLength;
    }
    let filled: number = 0;
    for (let i: number = 0; i < this.count; i++) {
      if (this.parts[i] !== undefined) { filled++; }
    }
    if (filled !== this.count) { return undefined; }
    const assembled: Uint8Array = new Uint8Array(this.stored);
    let offset: number = 0;
    for (let i: number = 0; i < this.count; i++) {
      const part: Uint8Array | undefined = this.parts[i];
      if (part === undefined) { throw new Error('missing fragment'); }
      assembled.set(part, offset);
      offset += part.byteLength;
    }
    const keyframe: boolean = (flags & 1) !== 0;
    const wasSynced: boolean = this.synced;
    this.clear();
    if (!keyframe && !wasSynced) {
      this.discarded++;
      return undefined;
    }
    if (keyframe) { this.synced = true; }
    return {
      kind: 'frame',
      accessUnit: accessUnit,
      timestampUs: timestampUs,
      keyframe: keyframe,
      payload: assembled
    };
  }

  private lose(): void {
    this.synced = false;
    this.clear();
  }

  private clear(): void {
    this.unit = -1;
    this.count = 0;
    this.flags = 0;
    this.timestamp = 0;
    this.parts = [];
    this.stored = 0;
  }
}

export function noteVideo(assembler: VideoAssembler, frame: Uint8Array): boolean {
  if (frame.byteLength < 20) { return false; }
  if (frame[16] !== 83 || frame[17] !== 66 || frame[18] !== 86 || frame[19] !== 49) { return false; }
  const picture: VideoPicture | undefined = assembler.push(frame.subarray(16));
  return picture !== undefined && picture.kind === 'frame' && picture.keyframe;
}

function sameBytes(left: Uint8Array, right: Uint8Array): boolean {
  if (left.byteLength !== right.byteLength) { return false; }
  for (let i: number = 0; i < left.byteLength; i++) {
    if (left[i] !== right[i]) { return false; }
  }
  return true;
}
