import { playbackWorkletSource } from "./playback-worklet";

export type PlaybackEvent = {
  playing?: boolean;
  rms?: number;
  drained?: number;
  firstAudibleFrame?: number;
  quiet?: boolean;
  cutFrame?: number | null;
};

export class VoicePlayback {
  private context: AudioContext | null = null;
  private node: AudioWorkletNode | null = null;

  get ready() { return this.node !== null; }

  outputTime(frame: number) {
    const context = this.context;
    const output = context?.getOutputTimestamp?.();
    if (!context || !output?.performanceTime || output.contextTime === undefined) return null;
    return output.performanceTime + (frame / context.sampleRate - output.contextTime) * 1000;
  }

  async open(context: AudioContext, signal: AbortSignal, measurePlayback: boolean,
             receive: (event: PlaybackEvent) => void) {
    this.close();
    this.context = context;
    try {
      if (context.state === "suspended") await context.resume();
      signal.throwIfAborted();
      const url = URL.createObjectURL(new Blob([playbackWorkletSource], { type: "application/javascript" }));
      try {
        await context.audioWorklet.addModule(url);
      } finally {
        URL.revokeObjectURL(url);
      }
      signal.throwIfAborted();
      if (this.context !== context) throw new DOMException("Playback startup was superseded", "AbortError");
      const node = new AudioWorkletNode(context, "pcm-player", { processorOptions: { measurePlayback } });
      this.node = node;
      node.port.onmessage = ({ data }: MessageEvent<PlaybackEvent>) => {
        if (this.node === node) receive(data);
      };
      node.connect(context.destination);
    } catch (error) {
      if (this.context === context) this.close();
      throw error;
    }
  }

  enqueue(bytes: ArrayBuffer) {
    const node = this.node;
    const context = this.context;
    if (!node || !context || bytes.byteLength < 2) return;
    if (context.state === "suspended") void context.resume().catch(() => {});
    const pcm = new Int16Array(bytes, 0, Math.floor(bytes.byteLength / 2));
    const samples = Float32Array.from(pcm, value => value / 32768);
    node.port.postMessage({ samples }, [samples.buffer]);
  }

  clear(measureBargeIn: boolean) {
    this.node?.port.postMessage({ type: "clear", measureBargeIn });
  }

  flush(revision: number) {
    this.node?.port.postMessage({ type: "flush", revision });
  }

  close() {
    const node = this.node;
    const context = this.context;
    this.node = null;
    this.context = null;
    if (node) {
      node.port.onmessage = null;
      node.disconnect();
      node.port.close();
    }
    if (context && context.state !== "closed") void context.close().catch(() => {});
  }
}
