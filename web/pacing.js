// Spread short requests out instead of sending a burst after every short word.
export class RequestPacer {
  constructor({ now = () => Date.now(), sleep = ms => new Promise(resolve => setTimeout(resolve, ms)) } = {}) {
    this.now = now; this.sleep = sleep;
    this.next = { audio: 0, text: 0 };
  }
  async wait(kind, onWait = () => {}) {
    let remaining = this.next[kind] - this.now();
    if (remaining > 0) onWait();
    while (remaining > 0) {
      await this.sleep(remaining);
      remaining = this.next[kind] - this.now();
    }
    this.next[kind] = this.now() + (kind === 'audio' ? 3200 : 6000);
  }
}
