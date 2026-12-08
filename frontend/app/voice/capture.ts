import { captureWorkletSource } from "../../generated/capture-worklet";

type CaptureFrame = { buffer: ArrayBuffer; rms: number };
type Lease = {
  stream: MediaStream;
  lifetime: AbortController;
  context?: AudioContext;
  node?: AudioWorkletNode;
};

export class VoiceCapture {
  private lease: Lease | null = null;

  constructor(
    private acquire: (constraints: MediaStreamConstraints, signal: AbortSignal) => Promise<MediaStream>,
    private release: (stream: MediaStream) => void,
  ) {}

  async open(Audio: typeof AudioContext, signal: AbortSignal, receive: (frame: CaptureFrame) => void,
             revoked: () => void) {
    if (this.lease) throw new Error("The voice capture is already open.");
    const stream = await this.acquire({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    }, signal);
    const lease: Lease = { stream, lifetime: new AbortController() };
    this.lease = lease;
    try {
      signal.throwIfAborted();
      for (const track of stream.getAudioTracks()) {
        track.addEventListener("ended", () => {
          if (this.lease !== lease) return;
          this.close();
          revoked();
        }, { signal: lease.lifetime.signal });
      }
      const context = new Audio({ sampleRate: 16000 });
      lease.context = context;
      if (context.state === "suspended") await context.resume();
      signal.throwIfAborted();
      if (this.lease !== lease) return;
      const url = URL.createObjectURL(new Blob([captureWorkletSource], { type: "application/javascript" }));
      try {
        await context.audioWorklet.addModule(url);
      } finally {
        URL.revokeObjectURL(url);
      }
      signal.throwIfAborted();
      if (this.lease !== lease) return;
      const node = new AudioWorkletNode(context, "pcm-processor");
      lease.node = node;
      node.port.onmessage = ({ data }: MessageEvent<CaptureFrame>) => {
        if (this.lease === lease) receive(data);
      };
      const highPass = context.createBiquadFilter();
      highPass.type = "highpass";
      highPass.frequency.value = 80;
      highPass.Q.value = 0.7;
      context.createMediaStreamSource(stream).connect(highPass).connect(node).connect(context.destination);
    } catch (error) {
      if (this.lease === lease) this.close();
      else if (!signal.aborted) return; // Permission revocation has already switched to listen mode.
      throw error;
    }
  }

  close() {
    const lease = this.lease;
    this.lease = null;
    if (!lease) return;
    lease.lifetime.abort();
    this.release(lease.stream);
    if (lease.node) {
      lease.node.port.onmessage = null;
      lease.node.disconnect();
      lease.node.port.close();
    }
    if (lease.context && lease.context.state !== "closed") void lease.context.close().catch(() => {});
  }
}
