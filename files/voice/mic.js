/* Runs on the audio thread of the page: hands over the microphone sound as 16-bit samples, 60 ms at a time. The context runs at 16 kHz. */
class Mic extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Int16Array(960); this.n = 0; }
  process(inputs) {
    const ch = inputs[0][0];
    if (ch) for (const x of ch) {
      this.buf[this.n++] = Math.max(-1, Math.min(1, x)) * 32767;
      if (this.n === this.buf.length) { this.port.postMessage(this.buf.slice()); this.n = 0; }
    }
    return true;
  }
}
registerProcessor('mic', Mic);
