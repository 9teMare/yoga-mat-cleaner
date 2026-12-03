"use client";

/**
 * Hold-to-talk recorder producing 16 kHz mono 16-bit WAV (the format MiMo ASR accepts) entirely in the browser,
 * so the server doesn't need ffmpeg. Works on iOS Safari and Android Chrome. Requires a secure context (HTTPS).
 */
export class WavRecorder {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: ScriptProcessorNode | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private chunks: Float32Array[] = [];
  private startedAt = 0;
  onLevel?: (level: number) => void; // 0..1, for the UI meter

  static supported(): boolean {
    return typeof window !== "undefined" && window.isSecureContext && !!navigator.mediaDevices?.getUserMedia;
  }

  async start(): Promise<void> {
    this.chunks = [];
    try {
      // let iOS pick a capture-capable audio session (we switch to "playback" for TTS afterwards)
      const nav = navigator as Navigator & { audioSession?: { type: string } };
      if (nav.audioSession) nav.audioSession.type = "auto";
    } catch {}
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    this.ctx = new Ctx();
    await this.ctx.resume();
    this.source = this.ctx.createMediaStreamSource(this.stream);
    this.node = this.ctx.createScriptProcessor(4096, 1, 1);
    this.node.onaudioprocess = (e) => {
      const data = e.inputBuffer.getChannelData(0);
      this.chunks.push(new Float32Array(data));
      if (this.onLevel) {
        let sum = 0;
        for (let i = 0; i < data.length; i += 4) sum += data[i] * data[i];
        this.onLevel(Math.min(1, Math.sqrt(sum / (data.length / 4)) * 6));
      }
    };
    this.source.connect(this.node);
    this.node.connect(this.ctx.destination);
    this.startedAt = performance.now();
  }

  get seconds(): number {
    return this.startedAt ? (performance.now() - this.startedAt) / 1000 : 0;
  }

  /** Stop and return a WAV blob (or null if nothing was captured). */
  async stop(): Promise<Blob | null> {
    const rate = this.ctx?.sampleRate ?? 48000;
    this.release();
    if (!this.chunks.length) return null;
    const total = this.chunks.reduce((n, c) => n + c.length, 0);
    const pcm = new Float32Array(total);
    let off = 0;
    for (const c of this.chunks) {
      pcm.set(c, off);
      off += c.length;
    }
    this.chunks = [];
    const trimmed = trimSilence(downsample(pcm, rate, 16000), 16000);
    return trimmed ? encodeWav(trimmed, 16000) : null;
  }

  cancel(): void {
    this.release();
    this.chunks = [];
  }

  private release() {
    try {
      this.node?.disconnect();
      this.source?.disconnect();
    } catch {}
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close().catch(() => {});
    this.node = null;
    this.source = null;
    this.stream = null;
    this.ctx = null;
    this.startedAt = 0;
  }
}

/**
 * Cut leading/trailing silence (keeps 250 ms margin). Smaller upload + fewer seconds for ASR to process (and bill).
 * Returns null when nothing louder than the noise floor was captured.
 */
function trimSilence(x: Float32Array, rate: number): Float32Array | null {
  const frame = Math.round(rate * 0.02); // 20 ms
  const n = Math.floor(x.length / frame);
  if (n < 5) return x;
  const rms = new Float32Array(n);
  for (let f = 0; f < n; f++) {
    let sum = 0;
    for (let i = f * frame; i < (f + 1) * frame; i++) sum += x[i] * x[i];
    rms[f] = Math.sqrt(sum / frame);
  }
  const sorted = Array.from(rms).sort((a, b) => a - b);
  const floor = sorted[Math.floor(n * 0.1)];
  const thr = Math.max(0.006, floor * 3);
  let first = -1;
  let last = -1;
  for (let f = 0; f < n; f++) {
    if (rms[f] > thr) {
      if (first < 0) first = f;
      last = f;
    }
  }
  if (first < 0) return null;
  const margin = Math.round(0.25 / 0.02);
  const start = Math.max(0, first - margin) * frame;
  const end = Math.min(n, last + 1 + margin) * frame;
  return x.subarray(start, end);
}

function downsample(input: Float32Array, from: number, to: number): Float32Array {
  if (from === to) return input;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += input[j];
    out[i] = sum / Math.max(1, end - start); // box filter = cheap anti-aliasing
  }
  return out;
}

export function encodeWav(samples: Float32Array, rate: number): Blob {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const w = (o: number, s: string) => [...s].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
  w(0, "RIFF");
  v.setUint32(4, 36 + samples.length * 2, true);
  w(8, "WAVE");
  w(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  w(36, "data");
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

/** A 0.1 s silent WAV used to "unlock" audio playback on iOS during the user's touch. */
export function silentWavUrl(): string {
  return URL.createObjectURL(encodeWav(new Float32Array(1600), 16000));
}
