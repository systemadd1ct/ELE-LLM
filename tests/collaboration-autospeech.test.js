/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
const assert=require('node:assert/strict');
const vm=require('node:vm');const fs=require('node:fs');
const calls=[];
const speech={owner:'collaboration',fallback:false,active:false,voice:null,attach(output,onDrained){this.output=output;this.onDrained=onDrained;},receive(text,done){calls.push([this.voice,text,done]);},begin(owner,voice){this.owner=owner;this.voice=voice;this.fallback=false;}};
const context=vm.createContext({window:{},document:{addEventListener(){}},localStorage:{getItem:()=>JSON.stringify({mode:'manual',voices:{a:'alba',b:'jane'}})},speech,console:{log(){}},requestAnimationFrame:()=>1,setInterval:()=>1,clearInterval(){}});
vm.runInContext(fs.readFileSync('system/web/static/js/collaboration.js','utf8')+`
 globalThis.check={autoSpeakCollaboration,collabAudio};`,context);
const {autoSpeakCollaboration: speak,collabAudio: settings}=context.check;
(async()=>{
assert.equal(settings.mode,'ordered');
const a={streamText:'  First sentence.',content:'  First sentence.',spoken:0};
speak(a,{model:'a'},false);a.streamText+=' More text.';a.content=a.streamText;speak(a,{model:'a'},false);a.content=a.content.trim();a.complete=true;speak(a,{model:'a'},true);
const b={streamText:'Second participant.',content:'Second participant.',spoken:0,complete:true};speak(b,{model:'b'},true);
assert.deepEqual(calls,[['alba','  First sentence.',false],['alba',' More text.',false],['alba','',true]]);
speech.onDrained();await Promise.resolve();assert.deepEqual(calls.at(-1),['jane','Second participant.',true]);speech.onDrained();await Promise.resolve();
assert.equal(fs.readFileSync('system/web/static/js/collaboration.js','utf8').includes('Play response'),false);
settings.mode='lead';speak({streamText:'Not lead',content:'Not lead',spoken:0,complete:true},{model:'a'},true);assert.equal(calls.length,4);
settings.mode='final';speak({streamText:'Final answer',content:'Final answer',spoken:0},{model:'b',phase:'synthesis'},false);assert.equal(calls.length,5);
console.log('Automatic streaming, separate sessions, no duplicate final speech, and saved manual-mode migration passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
