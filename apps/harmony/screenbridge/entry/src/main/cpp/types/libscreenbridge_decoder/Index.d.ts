export interface DecoderStats {
  surfaceFrames: number;
  firstOutputMs: number;
}
export interface DecoderHandle {
  submit(bytes: Uint8Array, timestampUs: number, keyframe: boolean): boolean;
  stats(): DecoderStats;
  close(): void;
}
export const open: (surfaceId: string, width: number, height: number) => DecoderHandle;

export const packetChecksum: (bytes: Uint8Array) => number;
