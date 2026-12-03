"use client";

import { encodeWav } from "./recorder";

/**
 * Plays streamed PCM16LE mono chunks gaplessly with Web Audio as they arrive, and keeps a copy for replay.
 * Call unlock() inside a user gesture (iOS won't start an AudioContext otherwise).
 */
export class PcmPlayer {
  private ctx: AudioContext | null = null;
  private nextTime = 0;
  private carry: Uint8Array | null = null; // odd byte left over between chunks
  private parts: Float32Array[] = [];
  private sources: AudioBufferSourceNode[] = [];
  constructor(private rate = 24000) {}

  unlock(): void {
    const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!this.ctx) this.ctx = new Ctx();
    this.ctx.resume().catch(() => {});
  }

  /** Start a new utterance (stops anything still playing). */
  reset(): void {
    // Recording is over by now: iOS 17+ "playback" session lets Web Audio play even with the silent switch on.
    // (Not set during recording — "playback" has no microphone input.)
    setAudioSession("playback");
    this.ctx?.resume().catch(() => {});
    this.sources.forEach((s) => {
      try {
        s.stop();
      } catch {}
    });
    this.sources = [];
    this.parts = [];
    this.carry = null;
    this.nextTime = 0;
  }

  push(bytes: Uint8Array): void {
    if (this.carry) {
      const merged = new Uint8Array(this.carry.length + bytes.length);
      merged.set(this.carry);
      merged.set(bytes, this.carry.length);
      bytes = merged;
      this.carry = null;
    }
    if (bytes.length % 2) {
      this.carry = bytes.slice(-1);
      bytes = bytes.slice(0, -1);
    }
    const n = bytes.length / 2;
    if (!n) return;
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const f = new Float32Array(n);
    for (let i = 0; i < n; i++) f[i] = view.getInt16(i * 2, true) / 32768;
    this.parts.push(f);

    const ctx = this.ctx;
    if (!ctx) return;
    const buf = ctx.createBuffer(1, n, this.rate);
    buf.copyToChannel(f, 0);
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.connect(ctx.destination);
    // small lead on the first chunk so following chunks queue up without gaps
    const start = Math.max(this.nextTime, ctx.currentTime + (this.nextTime ? 0.01 : 0.08));
    src.start(start);
    this.nextTime = start + buf.duration;
    this.sources.push(src);
    src.onended = () => (this.sources = this.sources.filter((s) => s !== src));
  }

  /** Whole utterance as a WAV object URL, for the replay button. */
  toWavUrl(): string | undefined {
    if (!this.parts.length) return undefined;
    const total = this.parts.reduce((a, p) => a + p.length, 0);
    const all = new Float32Array(total);
    let off = 0;
    for (const p of this.parts) {
      all.set(p, off);
      off += p.length;
    }
    return URL.createObjectURL(encodeWav(all, this.rate));
  }
}

export function setAudioSession(type: "auto" | "playback" | "play-and-record"): void {
  try {
    const nav = navigator as Navigator & { audioSession?: { type: string } };
    if (nav.audioSession) nav.audioSession.type = type;
  } catch {}
}
