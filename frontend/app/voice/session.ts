import { VoiceCapture } from "./capture";
import { VoicePlayback } from "./playback";
import { VoiceRecovery } from "./recovery";

type TranscriptRole = "user" | "hero" | "system";
type TranscriptMessage = { id: number; role: TranscriptRole; text: string };
type Subscriber = () => void;

const emptyMessages: TranscriptMessage[] = [];

class TranscriptStore {
  private messages: TranscriptMessage[] = emptyMessages;
  private listeners = new Set<Subscriber>();
  private nextId = 0;
  follow = true;

  getSnapshot = () => this.messages;
  getServerSnapshot = () => emptyMessages;
  subscribe = (listener: Subscriber) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private publish(messages: TranscriptMessage[], follow: boolean) {
    this.messages = messages;
    this.follow = follow;
    this.listeners.forEach(listener => listener());
  }

  append(role: TranscriptRole, text: string, merge: boolean, follow: boolean) {
    const last = this.messages.at(-1);
    const messages = merge && last?.role === role
      ? [...this.messages.slice(0, -1), { ...last, text: last.text + text }]
      : [...this.messages, { id: this.nextId++, role, text }];
    this.publish(messages, follow);
  }

  replaceLastUser(text: string, follow: boolean) {
    const index = this.messages.findLastIndex(message => message.role === "user");
    if (index >= 0) this.publish(this.messages.map((message, position) =>
      position === index ? { ...message, text } : message), follow);
  }

  reset(turns: Array<{ role: "user" | "hero"; text: string }> = []) {
    this.publish(turns.map(turn => ({ ...turn, id: this.nextId++ })), true);
  }
}

class VoiceSessionResources {
  private socket: WebSocket | null = null;
  private microphone: MediaStream | null = null;
  private acquiringMicrophone = false;
  readonly transcript = new TranscriptStore();
  readonly playback = new VoicePlayback();
  readonly recovery = new VoiceRecovery();
  readonly callCapture = new VoiceCapture(
    (constraints, signal) => this.capture(constraints, signal),
    stream => this.release(stream),
  );

  openSocket(endpoint: string) {
    if (this.socket && this.socket.readyState < WebSocket.CLOSING) {
      throw new Error("A voice socket is already connecting or open.");
    }
    const socket = new WebSocket(endpoint);
    const deadline = window.setTimeout(() => {
      if (socket.readyState === WebSocket.CONNECTING) socket.close();
    }, 12000);
    socket.addEventListener("open", () => window.clearTimeout(deadline), { once: true });
    socket.addEventListener("close", () => {
      window.clearTimeout(deadline);
      if (this.socket === socket) this.socket = null;
    }, { once: true });
    this.socket = socket;
    return socket;
  }

  async capture(constraints: MediaStreamConstraints, signal?: AbortSignal) {
    if (this.microphone?.getTracks().every(track => track.readyState === "ended")) {
      this.microphone = null;
    }
    if (this.acquiringMicrophone || this.microphone) throw new Error("A microphone capture is already active.");
    this.acquiringMicrophone = true;
    try {
      signal?.throwIfAborted();
      const stream = await navigator.mediaDevices.getUserMedia(constraints);
      if (signal?.aborted) {
        this.release(stream);
        signal.throwIfAborted();
      }
      this.microphone = stream;
      return stream;
    } finally {
      this.acquiringMicrophone = false;
    }
  }

  release(stream?: MediaStream | null) {
    if (!stream) return;
    stream.getTracks().forEach(track => track.stop());
    if (this.microphone === stream) this.microphone = null;
  }

  async recordNote(signal?: AbortSignal) {
    const stream = await this.capture({ audio: { channelCount: 1 }, video: false }, signal);
    try {
      const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"]
        .find(type => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, { ...(mimeType ? { mimeType } : {}), audioBitsPerSecond: 64000 });
      const chunks: Blob[] = [];
      let stopping = false;
      let discard = false;
      const finished = new Promise<Blob | null>(resolve => {
        recorder.addEventListener("dataavailable", event => {
          if (event.data.size) chunks.push(event.data);
        });
        recorder.addEventListener("error", () => {
          stopping = true;
          discard = true;
          this.release(stream);
          resolve(null);
        }, { once: true });
        recorder.addEventListener("stop", () => {
          this.release(stream);
          resolve(discard || chunks.length === 0 ? null : new Blob(chunks, { type: recorder.mimeType || mimeType || "" }));
        }, { once: true });
      });
      recorder.start();
      return {
        finished,
        stop(cancel = false) {
          if (stopping) return;
          stopping = true;
          discard = cancel;
          if (recorder.state !== "inactive") recorder.stop();
        },
      };
    } catch (error) {
      this.release(stream);
      throw error;
    }
  }
}

declare global {
  interface Window {
    manifestVoiceSession?: VoiceSessionResources;
  }
}

export const voiceSession = new VoiceSessionResources();
