/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
const assert=require('node:assert/strict');
const vm=require('node:vm'),fs=require('node:fs');
let nextFrame=0;const frames=new Map();const timers=new Map();let nextTimer=0;
const acks=[];
const context=vm.createContext({window:{socket:{connected:true,emit(name,data){if(name==='collaboration_turn_presented')acks.push(data.message_id);}}},document:{addEventListener(){},getElementById(){return null;}},localStorage:{getItem(){return JSON.stringify({voices:{a:'alba',b:'jane',c:'silent',d:'mary'}});}},console:{log(){}},requestAnimationFrame(fn){frames.set(++nextFrame,fn);return nextFrame;},cancelAnimationFrame(id){frames.delete(id);},setInterval(fn){timers.set(++nextTimer,fn);return nextTimer;},clearInterval(id){timers.delete(id);},setTimeout,clearTimeout,performance,Float32Array,eleFollowChat(_node,fn){fn();},eleMarkdown(s){return '<p>'+s+'</p>';},showToast(){}});
vm.runInContext(fs.readFileSync('system/web/static/js/pocket-speech.js','utf8')+'\n'+fs.readFileSync('system/web/static/js/collaboration.js','utf8')+`
 currentCollaborationId='test';collaborationActive=true;
 globalThis.api={speech,effects,collabThoughts,collabSpeechQueue,handleThoughtChunk,stopCollaborationAudio,monitorCollabSpeech,releaseCollabText,get current(){return collabSpeaking;}};`,context);
const {speech,effects,collabThoughts,handleThoughtChunk:chunk}=context.api;
const played=[];
const clock={state:'running',currentTime:0,destination:{},createGain(){return {gain:{},connect(){},disconnect(){}};},createBuffer(ch,len,rate){return {duration:len/rate,getChannelData(){return new Float32Array(len);}};},createBufferSource(){return {connect(){},disconnect(){},start(){},stop(){}};}};
effects.ctx=clock;
speech.fetchSegment=async(item)=>{played.push([item.voice,item.raw]);return {samples:new Float32Array(24000),rate:24000,networkMs:100};};
function flush(){for(const [id,fn] of [...frames]){frames.delete(id);fn();}}
async function settle(){for(let i=0;i<30;i++)await Promise.resolve();flush();}
async function tick(time){clock.currentTime=time;for(const fn of [...timers.values()])fn();await settle();}
function add(id,model){const element={isConnected:true,style:{},classList:{add(){}},textContent:'',innerHTML:''};const status={textContent:'',classList:{add(){},remove(){}}},reason={},actions={querySelector(){return reason;}};const record={element,status,div:{querySelector(sel){return sel==='.loading'?status:actions;}},data:{agent_id:id,model,message_id:id,collaboration_id:'test'},content:'',streamText:'',visible:'',spoken:0,complete:false,frame:0,sync:null};collabThoughts.set(id,record);return record;}
function event(id,model,data){chunk({collaboration_id:'test',message_id:id,agent_id:id,model,...data});flush();}
(async()=>{
let a=add('one','a'),b=add('two','b'),d=add('three','d');
event('one','a',{chunk:'Alpha beta gamma delta.',done:false});event('one','a',{content:'Alpha beta gamma delta.',done:true});
event('two','b',{chunk:'One two three four.',done:false});event('two','b',{content:'One two three four.',done:true});
event('three','d',{chunk:'Third participant speaks.',done:false});event('three','d',{content:'Third participant speaks.',done:true});
await settle();assert.deepEqual(acks,[]);assert.equal(a.element.textContent,'');assert.equal(b.status.textContent,'Waiting to speak');assert.equal(d.status.textContent,'Waiting to speak');assert.deepEqual(played.map(x=>x[0]),['alba']);
await tick(1.2);assert.equal(a.element.textContent.trim(),'Alpha beta');assert.equal(b.element.textContent,'');
await tick(1.2);assert.equal(a.element.textContent.trim(),'Alpha beta');
await tick(2);assert.deepEqual(acks,['one']);assert.equal(a.element.innerHTML,'<p>Alpha beta gamma delta.</p>');assert.deepEqual(played.map(x=>x[0]),['alba','jane']);
await tick(3.2);assert.equal(b.element.textContent.trim(),'One two');assert.equal(d.element.textContent,'');
await tick(4);assert.deepEqual(acks,['one','two']);assert.equal(b.element.innerHTML,'<p>One two three four.</p>');assert.deepEqual(played.map(x=>x[0]),['alba','jane','mary']);
await tick(6);assert.deepEqual(acks,['one','two','three']);assert.equal(d.element.innerHTML,'<p>Third participant speaks.</p>');assert.equal(context.api.current,null);assert.equal(context.api.collabSpeechQueue.length,0);
let c=add('silent','c');event('silent','c',{chunk:'Silent model',done:false});assert.equal(c.element.textContent,'Silent model');event('silent','c',{content:'Silent model',done:true});assert.equal(c.element.innerHTML,'<p>Silent model</p>');
// A completed first turn fails synthesis while a second is already queued.
const originalFetch=speech.fetchSegment;
speech.fetchSegment=async(item)=>{if(item.voice==='alba')throw Error('Injected synthesis failure');return originalFetch(item);};
let failed=add('failed','a'),next=add('next','b');event('failed','a',{content:'Failed audio but text must survive.',done:true});event('next','b',{content:'Next model still speaks.',done:true});await settle();assert.equal(failed.element.innerHTML,'<p>Failed audio but text must survive.</p>');assert.equal(context.api.current,next);assert.equal(played.at(-1)[0],'jane');
await tick(8);assert.equal(next.element.innerHTML,'<p>Next model still speaks.</p>');speech.fetchSegment=originalFetch;
// External ownership change must release every waiting response.
let interrupted=add('interrupted','a'),waiting=add('waiting','b');event('interrupted','a',{content:'Audio owner changes.',done:true});event('waiting','b',{content:'Waiting text cannot disappear.',done:true});await settle();speech.begin('assistant','alba');context.api.monitorCollabSpeech();await settle();assert.equal(interrupted.element.innerHTML,'<p>Audio owner changes.</p>');assert.equal(waiting.element.innerHTML,'<p>Waiting text cannot disappear.</p>');assert.equal(context.api.current,null);assert.equal(speech.owner,'assistant');
let e=add('five','a'),f=add('six','b');event('five','a',{chunk:'Pending words to be spoken.',done:false});event('five','a',{content:'Pending words to be spoken.',done:true});event('six','b',{content:'Another participant response.',done:true});await settle();context.api.stopCollaborationAudio();await settle();assert.equal(e.element.innerHTML,'<p>Pending words to be spoken.</p>');assert.equal(f.element.innerHTML,'<p>Another participant response.</p>');assert.equal(context.api.collabSpeechQueue.length,0);
// Thinking-only packets must not schedule audio or acknowledge a turn.
let thinking=add('reasoning','a');const before=played.length;
event('reasoning','a',{reasoning:true,done:false});assert.equal(thinking.status.textContent,'Reasoning…');assert.equal(played.length,before);assert.ok(!acks.includes('reasoning'));
event('reasoning','a',{retrying:true,done:false});assert.equal(thinking.status.textContent,'Retrying response…');
event('reasoning','a',{content:'',reason:'Model returned reasoning but no spoken answer',done:true});await settle();assert.equal(thinking.status.textContent,'No spoken answer');assert.ok(acks.includes('reasoning'));assert.equal(played.length,before);
console.log('Actual speech pump + scheduled sink: three voices, separate clocks, queue drain, muted and stop release passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
