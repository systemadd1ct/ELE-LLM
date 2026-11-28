/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');
const context=vm.createContext({window:{},document:{getElementById:()=>null},console,setInterval:()=>1,clearInterval:()=>{},setTimeout,clearTimeout,performance,AbortController,Response,Float32Array});
vm.runInContext(fs.readFileSync('system/web/static/js/pocket-speech.js','utf8')+'\nglobalThis.Sink=ScheduledSink;globalThis.Speech=SynchronizedSpeech;',context);
const clock={currentTime:0,destination:{},createGain(){return {gain:{},connect(){},disconnect(){}};},createBuffer(ch,len,rate){return {duration:len/rate,getChannelData(){return new Float32Array(len);}};},createBufferSource(){return {connect(){},disconnect(){},start(){},stop(){}};}};
const sink=new context.Sink(clock,()=>{});sink.write(new Float32Array(24000),24000);sink.write(new Float32Array(24000),24000);
clock.currentTime=1.2;sink.tick();assert.ok(sink.played>=11999&&sink.played<=12001);const cursor=sink.played;sink.recover();assert.equal(sink.sent,48000);assert.equal(sink.played,cursor);assert.equal(sink.entries[0].base,cursor);assert.equal(sink.entries[0].length,24000-cursor);
clock.currentTime=10;sink.end();assert.equal(sink.played,48000);assert.equal(sink.done,true);assert.equal(sink.nodes.size,0);sink.stop();
console.log('Playback recovery resumes from the last sample; drains without relying on ended callbacks.');
