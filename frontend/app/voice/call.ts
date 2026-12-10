import { heroControls } from "./controls";
import { orbMotion } from "./orb";
import type { PlaybackEvent } from "./playback";
import { voiceSession } from "./session";

type Mode = "voice" | "listen" | "text";
export type Turn = { role: "user" | "hero"; text: string };
type Dependencies = {
  getVoice: () => string;
  follow: () => boolean;
  measure: () => boolean;
  completed: (callId: string | null, turns: Turn[]) => void;
};
type Input = { kind: string; at: number; firstFrameAt?: number };

export class HeroCall {
  private socket: WebSocket | null = null;
  private startup: AbortController | null = null;
  private id: string | null = null;
  private attempt = 0;
  private ready = false;
  private connected = false;
  private mode: Mode = "voice";
  private muted = false;
  private greeting = false;
  private reconnecting = false;
  private awaitingReply = false;
  private receivedReply = false;
  private generating = false;
  private audible = false;
  private buffered = false;
  private revision = 0;
  private receipt: { revision: number; id: string } | null = null;
  private deadline = 0;
  private deadlineTimer: number | undefined;
  private wrapTimer: number | undefined;
  private input: Input | null = null;
  private bargeAt: number | null = null;
  private interruptAt: number | undefined;
  private turns: Turn[] = [];
  private mergeRole: Turn["role"] | null = null;
  private draft = "";
  private finished = false;

  constructor(private readonly options: Dependencies) {}

  get active() { return this.socket !== null || this.startup !== null; }

  toggle(fallback: Mode) {
    if (this.active) this.stop(true);
    else if (!this.finished) void this.start(this.ready ? this.mode : fallback);
  }

  reset() {
    this.stop(false);
    this.id = null;
    this.ready = false;
    this.finished = false;
    this.turns = [];
    this.draft = "";
    this.mergeRole = null;
    voiceSession.transcript.reset();
    heroControls.reset();
  }

  restore(turns: Turn[], completed: boolean) {
    this.turns = turns;
    this.finished = completed;
    voiceSession.transcript.reset(turns);
    if (completed) heroControls.update({ completed: true, status: "Session Complete", callText: "Session complete",
      callDisabled: true, draftDisabled: true, sendDisabled: true });
  }

  async start(mode: Mode, context?: AudioContext) {
    if (this.active || this.finished) {
      if (context) void context.close().catch(() => {});
      return;
    }
    this.mode = mode;
    voiceSession.recovery.reset();
    if (!this.id || !this.ready) {
      this.id = crypto.randomUUID();
      this.attempt = 0;
      this.deadline = 0;
      this.awaitingReply = false;
      this.turns = [];
    }
    heroControls.update({ status: "Connecting…", callDisabled: true, sendDisabled: true });
    if (mode === "text") {
      this.connect();
      return;
    }
    const startup = new AbortController();
    this.startup = startup;
    try {
      const Audio = window.AudioContext ?? (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Audio) throw new Error("AudioContext unavailable");
      await voiceSession.playback.open(context ?? new Audio({ sampleRate: 24000 }), startup.signal,
        this.options.measure(), event => this.playback(event));
      if (mode === "voice") {
        await voiceSession.callCapture.open(Audio, startup.signal, ({ buffer, rms }) => {
          if (!this.connected || this.muted || !this.socket || this.socket.readyState !== WebSocket.OPEN ||
              this.socket.bufferedAmount > 64000) return;
          if (!this.audible && rms >= 0.012) this.status(rms * 4);
          if (this.options.measure() && rms >= 0.012) {
            const at = performance.now();
            this.input = { kind: "last_voiced_mic_block", at };
            if (this.audible) this.bargeAt ??= at;
          }
          this.socket.send(buffer);
        }, () => {
          this.mode = "listen";
          this.muted = true;
          this.send({ type: "audio_stream_end" });
          heroControls.update({ muteDisabled: true, muteText: "Mute" });
          this.note("Microphone disconnected. You can continue typing.");
          this.status();
        });
      }
      startup.signal.throwIfAborted();
    } catch {
      if (startup.signal.aborted) return;
      if (mode === "listen") {
        this.note("Audio playback is unavailable. You can continue in chat.");
        this.connect();
        return;
      }
      this.stop(false);
      this.note("Microphone unavailable. You can still type a message to start a chat.");
      heroControls.update({ status: "Mic Error" });
      return;
    } finally {
      if (this.startup === startup) this.startup = null;
    }
    this.connect();
  }

  mute() {
    if (this.mode !== "voice") return;
    this.muted = !this.muted;
    if (this.muted) this.send({ type: "audio_stream_end" });
    heroControls.update({ muteText: this.muted ? "Unmute" : "Mute" });
    this.status();
  }

  submit(text: string) {
    if (!text || this.finished) return;
    this.draft = text;
    if (this.connected) this.sendDraft();
    else if (!this.active) void this.start("text");
  }

  private sendDraft() {
    if (!this.draft || this.socket?.readyState !== WebSocket.OPEN) return;
    const text = this.draft;
    this.draft = "";
    this.clearPlayback();
    this.mergeRole = null;
    this.append("user", text);
    this.mergeRole = null;
    this.awaitingReply = true;
    this.receivedReply = false;
    this.input = { kind: "text_submit", at: performance.now() };
    heroControls.update({ sendDisabled: false, quickPrompts: false });
    this.send({ type: "text", text });
    this.expect();
  }

  private connect() {
    const url = new URL("/ws/voice", location.href);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    const socket = voiceSession.openSocket(url.href);
    this.socket = socket;
    socket.binaryType = "arraybuffer";
    socket.onopen = () => this.send({
      type: "config", voice: this.options.getVoice(), call_id: this.id, attempt: ++this.attempt,
      ...(this.ready ? { resume: true, awaiting_reply: this.awaitingReply } : {}),
    });
    socket.onmessage = ({ data }) => {
      if (this.socket !== socket) return;
      if (data instanceof ArrayBuffer) {
        if (!data.byteLength) return;
        voiceSession.recovery.responseReceived();
        if (this.input) this.input.firstFrameAt ??= performance.now();
        this.receivedReply = this.generating = true;
        this.buffered = voiceSession.playback.ready;
        this.revision++;
        voiceSession.playback.enqueue(data);
      } else if (typeof data === "string") {
        let message: unknown;
        try { message = JSON.parse(data); } catch { return; }
        if (message && typeof message === "object") this.message(message as Record<string, unknown>);
      }
    };
    socket.onclose = () => {
      if (this.socket !== socket) return;
      this.connected = false;
      voiceSession.recovery.responseReceived();
      this.clearPlayback();
      this.greeting = this.receivedReply = false;
      this.mergeRole = null;
      if (voiceSession.recovery.reconnect(() => {
        if (this.socket === socket) this.connect();
      })) {
        this.reconnecting = true;
        heroControls.update({ draftDisabled: true, sendDisabled: true });
        this.status();
      } else {
        this.stop(false);
        this.note("Connection closed. Resume the session or send a message to reconnect.");
      }
    };
  }

  private message(msg: Record<string, unknown>) {
    switch (msg.type) {
      case "ready":
        this.connected = this.ready = true;
        this.greeting = !msg.resumed;
        this.reconnecting = false;
        voiceSession.recovery.connected();
        heroControls.update({ callDisabled: false, callText: "End session", canEnd: true, live: true,
          muteDisabled: this.mode !== "voice", draftDisabled: false, sendDisabled: Boolean(this.draft && this.greeting),
          voiceDisabled: true, quickPrompts: !this.draft && this.turns.length <= 1 });
        if (!msg.server_timed) this.legacyClock();
        if (this.greeting || this.awaitingReply) this.expect();
        if (!this.greeting) this.sendDraft();
        this.status();
        break;
      case "transcript":
        if (typeof msg.text !== "string" || (msg.role !== "hero" && msg.role !== "user")) return;
        if (msg.role === "hero") {
          voiceSession.recovery.responseReceived();
          this.generating = true;
          this.receivedReply ||= Boolean(msg.text.trim());
        } else if (!msg.translated) {
          this.awaitingReply = true;
          this.receivedReply = false;
        }
        this.append(msg.role, msg.text);
        break;
      case "replace_user_transcript": {
        if (typeof msg.text !== "string") return;
        const user = this.turns.findLast(turn => turn.role === "user");
        if (user) user.text = msg.text;
        voiceSession.transcript.replaceLastUser(msg.text, this.options.follow());
        break;
      }
      case "turn_complete":
        if (this.receivedReply || this.buffered) this.awaitingReply = false;
        this.receivedReply = this.generating = this.greeting = false;
        this.mergeRole = null;
        if (this.buffered) {
          if (typeof msg.playback_turn_id === "string") this.receipt = { revision: this.revision, id: msg.playback_turn_id };
          voiceSession.playback.flush(this.revision);
        }
        this.status();
        this.sendDraft();
        break;
      case "interrupted":
        this.receivedReply = false;
        this.mergeRole = null;
        this.interruptAt = performance.now();
        this.clearPlayback(true);
        break;
      case "voice_idle":
      case "voice_reconnecting":
        this.greeting = false;
        this.reconnecting = msg.type === "voice_reconnecting";
        this.mergeRole = null;
        this.clearPlayback();
        break;
      case "voice_resumed":
        this.reconnecting = false;
        this.status();
        break;
      case "call_expired":
        if (msg.completed) { this.id = null; this.ready = false; }
        this.stop(!msg.completed);
        break;
      case "ping":
        this.send({ type: "pong" });
        break;
      case "error":
        this.stop(false);
        this.note("Error: " + (typeof msg.message === "string" ? msg.message : "Voice is temporarily unavailable."));
        break;
    }
  }

  private append(role: Turn["role"], text: string) {
    const merge = role === this.mergeRole && this.turns.at(-1)?.role === role;
    if (merge) this.turns[this.turns.length - 1].text += text;
    else this.turns.push({ role, text });
    this.mergeRole = role;
    voiceSession.transcript.append(role, text, merge, this.options.follow());
  }

  private note(text: string) {
    this.mergeRole = null;
    voiceSession.transcript.append("system", text, false, this.options.follow());
  }

  private send(value: object) {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(value));
  }

  private expect() {
    voiceSession.recovery.expectReply(() => {
      this.stop(false);
      this.note("HERO hasn't replied yet. Resume the session to try again.");
    });
  }

  private legacyClock() {
    this.deadline ||= performance.now() + 540000;
    const remaining = this.deadline - performance.now();
    window.clearTimeout(this.wrapTimer);
    window.clearTimeout(this.deadlineTimer);
    this.wrapTimer = window.setTimeout(() => this.send({ type: "wrap_up" }), Math.max(0, remaining - 35000));
    this.deadlineTimer = window.setTimeout(() => this.stop(true), Math.max(0, remaining));
  }

  private playback(event: PlaybackEvent) {
    if (event.firstAudibleFrame !== undefined) {
      if (this.input) this.metric("first_audible_response", event.firstAudibleFrame, this.input);
      this.input = null;
      this.audible = true;
      return;
    }
    if (event.quiet) {
      if (event.cutFrame != null && this.bargeAt !== null) {
        this.metric("audible_barge_in", event.cutFrame,
          { kind: "mic_activity", at: this.bargeAt, firstFrameAt: this.interruptAt });
      }
      this.bargeAt = null;
      this.interruptAt = undefined;
      this.audible = false;
      return;
    }
    if (event.drained === this.revision) {
      this.buffered = false;
      if (this.receipt?.revision === event.drained) {
        this.send({ type: "playback_drained", turn_id: this.receipt.id });
        this.receipt = null;
      }
    }
    this.audible = Boolean(event.playing);
    this.status(this.audible ? (event.rms ?? 0) * 3.2 : 0);
  }

  private metric(metric: string, frame: number, input: Input) {
    const output = voiceSession.playback.outputTime(frame);
    if (output === null || output < input.at) return;
    window.dispatchEvent(new CustomEvent("manifest:voice-metric", { detail: {
      metric, duration_ms: Math.round(output - input.at), input: input.kind, clock: "audio_output_timestamp",
      ...(input.firstFrameAt === undefined ? {} : {
        input_to_reference_ms: Math.round(input.firstFrameAt - input.at),
        reference_to_output_ms: Math.round(output - input.firstFrameAt),
        reference: metric === "audible_barge_in" ? "server_interruption" : "first_audio_frame_received",
      }),
    } }));
  }

  private clearPlayback(measureBargeIn = false) {
    this.audible = this.generating = this.buffered = false;
    this.revision++;
    this.receipt = null;
    voiceSession.playback.clear(measureBargeIn);
    this.status();
  }

  private status(level = 0) {
    orbMotion.render(this.audible, level);
    const status = this.audible ? "Hero is Speaking"
      : this.reconnecting ? "Reconnecting Hero…"
      : this.greeting ? "Hero is greeting…"
      : this.generating || this.buffered ? (this.mode === "text" ? "Hero is replying…" : "Hero is Speaking")
      : this.connected ? (this.mode !== "voice" ? "Chat is live" : this.muted ? "Mic Muted" : "Listening")
      : "Ready to set an intention";
    heroControls.update({ status });
  }

  stop(finish: boolean) {
    const id = this.id;
    this.startup?.abort();
    this.startup = null;
    voiceSession.recovery.cancel();
    window.clearTimeout(this.wrapTimer);
    window.clearTimeout(this.deadlineTimer);
    if (finish) this.send({ type: "end" });
    const socket = this.socket;
    this.socket = null;
    socket?.close();
    this.connected = this.muted = this.reconnecting = this.greeting = false;
    this.clearPlayback();
    voiceSession.playback.close();
    voiceSession.callCapture.close();
    if (finish) {
      this.id = null;
      this.ready = false;
      this.finished = this.turns.length >= 2;
    }
    heroControls.update({ live: false, canEnd: false, callDisabled: this.finished, completed: this.finished,
      callText: this.finished ? "Session complete" : this.id && this.ready ? "Resume session" : "Start voice session",
      muteDisabled: true, muteText: "Mute", draftDisabled: this.finished, sendDisabled: this.finished,
      quickPrompts: false, voiceDisabled: Boolean(this.id && this.ready),
      ...(this.finished ? { status: "Session Complete" } : {}),
    });
    if (finish && this.finished) this.options.completed(id, this.turns);
  }
}
