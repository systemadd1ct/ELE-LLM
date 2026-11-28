/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
let Processor;const context=vm.createContext({sampleRate:48000,AudioWorkletProcessor:class{constructor(){this.port={postMessage:()=>{}}}},registerProcessor:(name,ctor)=>{Processor=ctor;}});
vm.runInContext(fs.readFileSync('system/web/static/js/pocket-pcm-worklet.js','utf8'),context);
const player=new Processor(),block=new Float32Array(4800).fill(.1),out=new Float32Array(128);let last;
player.port.postMessage=m=>{last=m;};
const feed=()=>player.port.onmessage({data:{type:'pcm',samples:block.slice().buffer,rate:24000}});
// Simulate ten minutes of 24 kHz input rendered at 48 kHz, without wall-clock audio.
for(let i=0;i<5;i++)feed();let produced=5*4800,max=0;
const frames=600*48000/128;
for(let i=0;i<frames;i++){
 if(player.buffered<24000){feed();produced+=4800;}
 player.process([],[[out]]);max=Math.max(max,player.buffered);
}
assert.equal(player.underruns,0);assert.ok(max<=28800);assert.ok(player.played>=600*24000-64);assert.ok(player.blocks.length<8);
player.port.onmessage({data:{type:'end'}});while(player.buffered){player.process([],[[out]]);}player.process([],[[out]]);assert.equal(player.played,produced);assert.ok(last.drained);
// An underrun pauses instead of skipping samples and raises the restart threshold.
const stall=new Processor();for(let i=0;i<4;i++)stall.port.onmessage({data:{type:'pcm',samples:block.slice().buffer,rate:24000}});
for(let i=0;i<400;i++)stall.process([],[[out]]);assert.equal(stall.underruns,1);assert.ok(stall.threshold>.7);
for(let i=0;i<6;i++)stall.port.onmessage({data:{type:'pcm',samples:block.slice().buffer,rate:24000}});stall.process([],[[out]]);assert.ok(stall.playing);
console.log('10-minute simulated PCM continuity, bounded buffering, drain and rebuffer passed');
