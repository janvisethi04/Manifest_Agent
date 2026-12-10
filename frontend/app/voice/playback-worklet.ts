export const playbackWorkletSource = `
        class PcmPlayer extends AudioWorkletProcessor {
          constructor(options) {
            super();
            this._cap = 24000 * 30; // 30s ring buffer at 24kHz
            this._ring = new Float32Array(this._cap);
            this._r = 0;
            this._w = 0;
            this._count = 0;
            this._prebuffering = true;
            this._minPrebuffer = 2400; // 100ms lead-in
            this._prebufWait = 0;
            this._wasPlaying = false;
            this._emptyBlocks = 0;
            this._drainRevision = null;
            this._ratio = 24000 / sampleRate;
            this._phase = 0;
            this._measure = Boolean(options.processorOptions?.measurePlayback);
            this._lastAudibleFrame = null;

            this.port.onmessage = (e) => {
              if (e.data && e.data.type === "flush") {
                this._prebuffering = false;
                this._drainRevision = e.data.revision;
                return;
              }
              if (e.data && e.data.type === "clear") {
                if (this._measure && this._lastAudibleFrame !== null) {
                  this.port.postMessage({ quiet: true, cutFrame: e.data.measureBargeIn ? this._lastAudibleFrame : null });
                  this._lastAudibleFrame = null;
                }
                this._r = 0;
                this._w = 0;
                this._count = 0;
                this._prebuffering = true;
                this._prebufWait = 0;
                this._emptyBlocks = 0;
                this._drainRevision = null;
                this._phase = 0;
                if (this._wasPlaying) {
                  this._wasPlaying = false;
                  this.port.postMessage({ playing: false, rms: 0 });
                }
                return;
              }
              if (e.data && e.data.samples) {
                const arr = e.data.samples;
                for (let i = 0; i < arr.length; i++) {
                  if (this._count < this._cap) {
                    this._ring[this._w] = arr[i];
                    this._w = (this._w + 1) % this._cap;
                    this._count++;
                  }
                }
              }
            };
          }

          process(inputs, outputs) {
            const out = outputs[0] && outputs[0][0];
            if (!out) return true;

            if (this._prebuffering && this._count > 0) {
              this._prebufWait++;
              // Start playing once 100ms is buffered OR after ~120ms wait so tail chunks never deadlock
              if (this._count >= this._minPrebuffer || this._prebufWait >= 22) {
                this._prebuffering = false;
                this._prebufWait = 0;
              } else {
                out.fill(0);
                return true;
              }
            }

            if (this._count === 0) {
              if (this._measure && this._lastAudibleFrame !== null) {
                this.port.postMessage({ quiet: true });
                this._lastAudibleFrame = null;
              }
              out.fill(0);
              this._prebufWait = 0;
              if (this._wasPlaying) {
                this._emptyBlocks++;
                // Wait ~106ms of empty buffer before flipping UI back to "Listening"
                if (this._emptyBlocks >= 20) {
                  this._wasPlaying = false;
                  this._prebuffering = true;
                  this._emptyBlocks = 0;
                  this.port.postMessage({ playing: false, rms: 0 });
                }
              } else {
                this._prebuffering = true;
              }
              if (!this._wasPlaying && this._drainRevision !== null) {
                this.port.postMessage({ playing: false, rms: 0, drained: this._drainRevision });
                this._drainRevision = null;
              }
              return true;
            }
            this._emptyBlocks = 0;
            this._prebufWait = 0;

            let sumSq = 0;
            for (let i = 0; i < out.length; i++) {
              if (this._count > 0) {
                const s = this._ring[this._r];
                out[i] = s;
                sumSq += s * s;
                if (this._measure && Math.abs(s) >= 0.001) {
                  if (this._lastAudibleFrame === null) {
                    this.port.postMessage({ firstAudibleFrame: currentFrame + i });
                  }
                  this._lastAudibleFrame = currentFrame + i + 1;
                }
                if (Math.abs(this._ratio - 1) < 0.01) {
                  this._r = (this._r + 1) % this._cap;
                  this._count--;
                } else {
                  this._phase += this._ratio;
                  while (this._phase >= 1 && this._count > 0) {
                    this._r = (this._r + 1) % this._cap;
                    this._count--;
                    this._phase -= 1;
                  }
                }
              } else {
                out[i] = 0;
              }
            }

            const rms = Math.sqrt(sumSq / out.length);
            if (!this._wasPlaying) {
              this._wasPlaying = true;
            }
            this.port.postMessage({ playing: true, rms });
            return true;
          }
        }
        registerProcessor("pcm-player", PcmPlayer);
      `;
