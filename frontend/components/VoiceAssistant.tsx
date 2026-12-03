"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { voiceApi, voiceStream, type VoiceAction } from "@/lib/api";
import { PcmPlayer } from "@/lib/player";
import { WavRecorder, silentWavUrl } from "@/lib/recorder";
import { IconClose, IconKeyboard, IconMic, IconSend, IconSpeaker } from "./icons";

type Msg = {
  id: number;
  role: "user" | "assistant";
  text: string;
  pending?: boolean;
  error?: boolean;
  audioUrl?: string;
  actions?: VoiceAction[];
  timings?: Record<string, number>;
};

const TOOL_LABEL: Record<string, string> = {
  start_cleaning: "开始清洁",
  stop_cleaning: "停止清洁",
  pause_cleaning: "暂停",
  resume_cleaning: "继续",
  get_device_status: "查询状态",
  list_devices: "查询设备",
  get_cleaning_history: "查询记录",
};
const SUGGESTIONS = ["现在清洁到哪了？", "开始快速清洁", "还要多久才好？", "最近清洁了几次？", "停止清洁"];
const MAX_SECONDS = 60;

let nextId = 1;

function b64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

function fmtTimings(t?: Record<string, number>): string {
  if (!t) return "";
  const s = (ms?: number) => (ms == null ? null : `${(ms / 1000).toFixed(1)}s`);
  return [
    t.asr_ms != null && `识别 ${s(t.asr_ms)}`,
    t.llm_first_ms != null && `首字 ${s(t.llm_first_ms)}`,
    t.llm_ms != null && `思考 ${s(t.llm_ms)}`,
    t.tts_first_ms != null && `出声 ${s(t.tts_first_ms)}`,
  ]
    .filter(Boolean)
    .join(" · ");
}

export default function VoiceAssistant({ deviceId, toast, visible }: { deviceId?: string; toast: (t: string) => void; visible: boolean }) {
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [keyboard, setKeyboard] = useState(false);
  const [input, setInput] = useState("");
  const [rec, setRec] = useState<{ cancel: boolean; level: number; secs: number } | null>(null);
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);

  const recorder = useRef<WavRecorder | null>(null);
  const holding = useRef(false);
  const cancelRef = useRef(false);
  const startY = useRef(0);
  const audio = useRef<HTMLAudioElement | null>(null);
  const player = useRef<PcmPlayer | null>(null);
  const unlocked = useRef(false);
  const listRef = useRef<HTMLDivElement>(null);
  const msgsRef = useRef<Msg[]>([]);
  msgsRef.current = msgs;

  useEffect(() => {
    if (open && enabled === null) voiceApi.status().then((s) => setEnabled(s.enabled)).catch(() => setEnabled(false));
  }, [open, enabled]);

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" });
  }, [msgs]);

  // iOS only allows audio.play() from a user gesture: prime one <audio> element on the first touch and reuse it.
  const unlockAudio = () => {
    if (!player.current) player.current = new PcmPlayer(24000);
    player.current.unlock();
    if (!audio.current) audio.current = new Audio();
    if (unlocked.current) return;
    unlocked.current = true;
    audio.current.src = silentWavUrl();
    audio.current.play().catch(() => {});
  };

  const play = (url?: string) => {
    if (!url) return;
    if (!audio.current) audio.current = new Audio();
    audio.current.src = url;
    audio.current.play().catch(() => toast("点击消息旁的喇叭播放语音"));
  };

  const patch = (id: number, p: Partial<Msg>) => setMsgs((m) => m.map((x) => (x.id === id ? { ...x, ...p } : x)));

  const send = useCallback(
    async (payload: { audio?: Blob; text?: string }) => {
      const history = msgsRef.current.filter((m) => !m.pending && !m.error && m.text).slice(-6).map((m) => ({ role: m.role, content: m.text }));
      const uid = nextId++;
      const aid = nextId++;
      setMsgs((m) => [
        ...m,
        { id: uid, role: "user", text: payload.text ?? "识别中…", pending: !payload.text },
        { id: aid, role: "assistant", text: "思考中…", pending: true },
      ]);
      setBusy(true);
      audio.current?.pause();
      const p = player.current ?? (player.current = new PcmPlayer(24000));
      p.reset();
      let gotAudio = false;
      let streamed = "";
      try {
        // each stage is rendered as soon as the server finishes it; audio starts with the first TTS chunk
        await voiceStream({ ...payload, history, deviceId }, (ev) => {
          if (ev.type === "transcript") patch(uid, { text: ev.text || "（没有听清）", pending: false });
          else if (ev.type === "reply_delta") {
            streamed += ev.text; // LLM tokens, shown as they arrive
            patch(aid, { text: streamed, pending: false });
          } else if (ev.type === "reply") patch(aid, { text: ev.text, pending: false, actions: ev.actions });
          else if (ev.type === "audio") {
            gotAudio = true;
            p.push(b64ToBytes(ev.data));
          } else if (ev.type === "error") {
            patch(uid, { pending: false, text: payload.text ?? "（语音）" });
            patch(aid, { pending: false, error: true, text: ev.message });
          } else if (ev.type === "done") patch(aid, { timings: ev.timings });
        });
        if (gotAudio) patch(aid, { audioUrl: p.toWavUrl() });
      } catch (e) {
        patch(uid, { pending: false, text: payload.text ?? "（语音）" });
        patch(aid, { pending: false, error: true, text: (e as Error).message });
      } finally {
        setBusy(false);
      }
    },
    [deviceId],
  );

  // ---------------- hold to talk ----------------
  const finish = useCallback(async () => {
    if (!holding.current) return;
    holding.current = false;
    const r = recorder.current;
    setRec(null);
    if (!r) return;
    if (cancelRef.current) return r.cancel();
    if (r.seconds < 0.6) {
      r.cancel();
      return toast("说话时间太短");
    }
    const blob = await r.stop();
    if (blob) send({ audio: blob });
    else toast("没有听到声音，请靠近一点再说");
  }, [send, toast]);

  const onDown = async (e: React.PointerEvent<HTMLButtonElement>) => {
    e.preventDefault();
    if (busy) return;
    if (!WavRecorder.supported()) {
      toast(window.isSecureContext ? "当前浏览器不支持录音" : "语音需要 HTTPS 访问，请使用 https:// 地址打开");
      return;
    }
    e.currentTarget.setPointerCapture(e.pointerId);
    unlockAudio();
    startY.current = e.clientY;
    cancelRef.current = false;
    holding.current = true;
    setRec({ cancel: false, level: 0, secs: 0 });
    const r = new WavRecorder();
    recorder.current = r;
    r.onLevel = (level) => setRec((s) => (s ? { ...s, level, secs: r.seconds } : s));
    try {
      await r.start();
      if (!holding.current) r.cancel(); // released while the permission prompt was up
    } catch (err) {
      holding.current = false;
      setRec(null);
      toast(`无法使用麦克风：${(err as Error).name === "NotAllowedError" ? "请允许麦克风权限" : (err as Error).message}`);
    }
  };

  const onMove = (e: React.PointerEvent) => {
    if (!holding.current) return;
    const cancel = startY.current - e.clientY > 70;
    if (cancel !== cancelRef.current) {
      cancelRef.current = cancel;
      setRec((s) => (s ? { ...s, cancel } : s));
    }
  };

  const onCancel = () => {
    cancelRef.current = true;
    finish();
  };

  useEffect(() => {
    if (rec && rec.secs >= MAX_SECONDS) finish();
  }, [rec, finish]);

  const submitText = () => {
    const t = input.trim();
    if (!t || busy) return;
    unlockAudio();
    setInput("");
    send({ text: t });
  };

  if (!visible && !open) return null;

  return (
    <>
      {!open && (
        <button className="voice-fab" aria-label="语音助手" onClick={() => setOpen(true)}>
          <IconMic size={26} />
        </button>
      )}

      {open && (
        <div className="voice-panel">
          <div className="voice-head">
            <div>
              <div className="voice-title">小净</div>
              <div className="voice-sub">语音助手 · 可以问状态或直接让我开始清洁</div>
            </div>
            <button className="icon-btn" onClick={() => setOpen(false)} aria-label="关闭">
              <IconClose />
            </button>
          </div>

          <div className="voice-list" ref={listRef}>
            {enabled === false && <div className="banner danger">语音助手未配置：服务器需要设置 MIMO_API_KEY</div>}
            {msgs.length === 0 && (
              <div className="voice-empty">
                <div className="voice-hello">你好，我是小净</div>
                <div className="voice-hint">按住下方按钮说话，或试试：</div>
                <div className="chips">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      className="chip"
                      disabled={busy || enabled === false}
                      onClick={() => {
                        unlockAudio();
                        send({ text: s });
                      }}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map((m) => (
              <div key={m.id} className={`bubble-row ${m.role}`}>
                <div className={`bubble ${m.pending ? "pending" : ""} ${m.error ? "error" : ""}`}>
                  {m.text}
                  {m.actions && m.actions.length > 0 && (
                    <div className="actions">
                      {m.actions.map((a, i) => {
                        const failed = a.is_error || (a.result && typeof a.result === "object" && a.result.ok === false);
                        return (
                          <span key={i} className={`action ${failed ? "failed" : ""}`}>
                            {failed ? "✕" : "✓"} {TOOL_LABEL[a.tool] ?? a.tool}
                          </span>
                        );
                      })}
                    </div>
                  )}
                  {m.timings && <div className="timings">{fmtTimings(m.timings)}</div>}
                </div>
                {m.audioUrl && (
                  <button className="replay" onClick={() => play(m.audioUrl)} aria-label="播放">
                    <IconSpeaker size={18} />
                  </button>
                )}
              </div>
            ))}
          </div>

          <div className="voice-bar">
            <button className="icon-btn" onClick={() => setKeyboard((k) => !k)} aria-label={keyboard ? "语音输入" : "键盘输入"}>
              {keyboard ? <IconMic /> : <IconKeyboard />}
            </button>
            {keyboard ? (
              <form
                className="voice-input"
                onSubmit={(e) => {
                  e.preventDefault();
                  submitText();
                }}
              >
                <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="输入文字…" enterKeyHint="send" />
                <button type="submit" className="icon-btn send" disabled={!input.trim() || busy} aria-label="发送">
                  <IconSend />
                </button>
              </form>
            ) : (
              <button
                className={`hold ${rec ? "active" : ""}`}
                disabled={enabled === false}
                onPointerDown={onDown}
                onPointerMove={onMove}
                onPointerUp={finish}
                onPointerCancel={onCancel}
                onContextMenu={(e) => e.preventDefault()}
              >
                {busy ? "小净正在回复…" : rec ? "松开 发送" : "按住 说话"}
              </button>
            )}
          </div>
        </div>
      )}

      {rec && (
        <div className="rec-overlay">
          <div className={`rec-card ${rec.cancel ? "cancel" : ""}`}>
            <div className="rec-bars">
              {[0.5, 0.8, 1, 0.8, 0.5, 0.7, 0.4].map((k, i) => (
                <span key={i} style={{ transform: `scaleY(${0.15 + Math.min(1, rec.level * k * (0.7 + ((i * 37) % 10) / 20))})` }} />
              ))}
            </div>
            <div className="rec-text">{rec.cancel ? "松开手指，取消发送" : rec.secs > MAX_SECONDS - 10 ? `还可以说 ${Math.ceil(MAX_SECONDS - rec.secs)} 秒` : "松开发送，上滑取消"}</div>
          </div>
        </div>
      )}
    </>
  );
}
