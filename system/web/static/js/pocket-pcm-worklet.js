/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
/* Continuous mono PCM sink. Audio rendering stays off the browser UI thread. */
class ELEPCMProcessor extends AudioWorkletProcessor {
    constructor() {
        super();
        this.blocks = []; this.offset = 0; this.buffered = 0;
        this.played = 0; this.phase = 0; this.rate = 24000;
        this.threshold = .7; this.playing = false; this.eof = false;
        this.underruns = 0; this.ticks = 0; this.drained = false;
        this.port.onmessage = ({data}) => {
            if (data.type === 'pcm') {
                const samples = new Float32Array(data.samples);
                if (!samples.length) return;
                this.rate = data.rate;
                this.blocks.push(samples); this.buffered += samples.length;
                this.drained = false; this.eof = false;
            } else if (data.type === 'end') { this.eof = true; this.drained = false; }
            else if (data.type === 'open') { this.eof = false; this.drained = false; }
        };
    }
    peekNext() {
        const block = this.blocks[0];
        return this.offset + 1 < block.length ? block[this.offset+1] : (this.blocks[1]?.[0] ?? block[this.offset]);
    }
    consume(count) {
        let remaining = Math.min(count, this.buffered);
        this.played += remaining; this.buffered -= remaining;
        while (remaining > 0 && this.blocks.length) {
            const n = Math.min(remaining, this.blocks[0].length - this.offset);
            this.offset += n; remaining -= n;
            if (this.offset === this.blocks[0].length) { this.blocks.shift(); this.offset = 0; }
        }
    }
    process(inputs, outputs) {
        const out = outputs[0]?.[0]; if (!out) return true;
        const step = this.rate / sampleRate;
        if (!this.playing && this.buffered && (this.eof || this.buffered >= this.threshold * this.rate)) this.playing = true;
        for (let i=0; i<out.length; i++) {
            if (!this.playing || !this.buffered) {
                out[i] = 0;
                if (this.playing && !this.buffered) {
                    this.playing = false; this.phase = 0;
                    if (!this.eof) { this.underruns++; this.threshold = Math.min(2, this.threshold + .25); }
                }
                continue;
            }
            const a = this.blocks[0][this.offset], b = this.peekNext();
            out[i] = a + (b-a)*this.phase;
            this.phase += step;
            const advance = Math.floor(this.phase);
            if (advance) { this.consume(advance); this.phase -= advance; }
        }
        const drained = this.eof && !this.buffered;
        if (++this.ticks >= 24 || (drained && !this.drained)) {
            this.ticks = 0;
            this.port.postMessage({played:this.played,buffered:this.buffered,playing:this.playing,
                underruns:this.underruns,threshold:this.threshold,drained});
        }
        this.drained = drained;
        return true;
    }
}
registerProcessor('ele-pcm-player', ELEPCMProcessor);
