export const captureWorkletSource = `
        class PcmProcessor extends AudioWorkletProcessor {
          constructor() {
            super();
            this._buf = new Int16Array(1024);
            this._idx = 0;
            this._sumSq = 0;
            this._ratio = sampleRate / 16000;
            this._acc = 0;
            this._accCount = 0;
            this._phase = 0;
          }
          _pushSample(s) {
            const clamped = Math.max(-1, Math.min(1, s));
            this._buf[this._idx++] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7FFF;
            this._sumSq += clamped * clamped;
            if (this._idx >= this._buf.length) {
              const out = this._buf;
              const rms = Math.sqrt(this._sumSq / out.length);
              this.port.postMessage({ buffer: out.buffer, rms }, [out.buffer]);
              this._buf = new Int16Array(1024);
              this._idx = 0;
              this._sumSq = 0;
            }
          }
          process(inputs) {
            const input = inputs[0];
            if (input && input[0]) {
              const float32 = input[0];
              if (Math.abs(this._ratio - 1) < 0.01) {
                for (let i = 0; i < float32.length; i++) {
                  this._pushSample(float32[i]);
                }
              } else {
                // Box-averaging downsampler preserves consonant clarity at 44.1kHz/48kHz
                for (let i = 0; i < float32.length; i++) {
                  this._acc += float32[i];
                  this._accCount++;
                  this._phase += 1;
                  if (this._phase >= this._ratio) {
                    this._pushSample(this._acc / this._accCount);
                    this._acc = 0;
                    this._accCount = 0;
                    this._phase -= this._ratio;
                  }
                }
              }
            }
            return true;
          }
        }
        registerProcessor("pcm-processor", PcmProcessor);
      `;
