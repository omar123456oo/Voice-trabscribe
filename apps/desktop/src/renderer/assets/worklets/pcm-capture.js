// AudioWorklet: converts the microphone signal (mono float32) to 16-bit PCM chunks.
// Each message carries { pcm: ArrayBuffer, rms: number, final: boolean }.
// Send the string 'flush' to receive the remaining samples with final = true.
class PcmCapture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.size = Math.max(128, options.processorOptions.chunkSamples | 0);
    this.buf = new Int16Array(this.size);
    this.n = 0;
    this.sumSq = 0;
    this.port.onmessage = (e) => {
      if (e.data === 'flush') this.emit(true);
    };
  }

  emit(final) {
    const pcm = this.buf.slice(0, this.n).buffer;
    const rms = this.n ? Math.sqrt(this.sumSq / this.n) : 0;
    this.port.postMessage({ pcm, rms, final }, [pcm]);
    this.n = 0;
    this.sumSq = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      for (let i = 0; i < ch.length; i++) {
        const s = Math.max(-1, Math.min(1, ch[i]));
        this.sumSq += s * s;
        this.buf[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
        if (this.n === this.size) this.emit(false);
      }
    }
    return true;
  }
}

registerProcessor('pcm-capture', PcmCapture);
