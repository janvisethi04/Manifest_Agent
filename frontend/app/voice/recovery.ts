const maxRetries = 5;
const stableConnectionMs = 30000;

export class VoiceRecovery {
  private attempts = 0;
  private retryTimer: number | null = null;
  private responseTimer: number | null = null;
  private connectedAt: number | null = null;

  reset() {
    this.attempts = 0;
    this.connectedAt = null;
    this.cancel();
  }

  connected() {
    this.connectedAt = performance.now();
  }

  cancel() {
    if (this.retryTimer !== null) window.clearTimeout(this.retryTimer);
    this.retryTimer = null;
    this.responseReceived();
  }

  reconnect(reopen: () => void) {
    if (this.retryTimer !== null) return true;
    if (this.connectedAt !== null && performance.now() - this.connectedAt >= stableConnectionMs) {
      this.attempts = 0;
    }
    this.connectedAt = null;
    if (this.attempts >= maxRetries) return false;
    const delay = 1000 * 2 ** this.attempts++ + Math.random() * 500;
    this.retryTimer = window.setTimeout(() => {
      this.retryTimer = null;
      reopen();
    }, delay);
    return true;
  }

  expectReply(onMissing: () => void) {
    this.responseReceived();
    this.responseTimer = window.setTimeout(() => {
      this.responseTimer = null;
      onMissing();
    }, 20000);
  }

  responseReceived() {
    if (this.responseTimer !== null) window.clearTimeout(this.responseTimer);
    this.responseTimer = null;
  }
}
