/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// One local Pocket model, one browser playback pipeline, independent chat text.
const effects = {
 ctx:null, module:null,
 unlock(fresh=false){
  try {
   const Context=window.AudioContext||window.webkitAudioContext;
   if(this.ctx&&(fresh||this.ctx.state==='closed')){
    const old=this.ctx;this.ctx=null;this.module=null;
    if(old.state!=='closed')old.close?.().catch(()=>{});
   }
   if(!this.ctx&&Context)this.ctx=new Context();
   if(this.ctx){this.ctx.resume().catch(()=>{});}
  }catch{}
 },
 prepare(){
  if(!this.module&&this.ctx?.audioWorklet){
   this.module=this.ctx.audioWorklet.addModule('/static/js/pocket-pcm-worklet.js?v=1').then(()=>true).catch(()=>false);
  }
  return this.module||Promise.resolve(false);
 }
};
const speechSleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function setVoiceStatus(text){
 const owner=typeof speech!=='undefined'?speech.owner:'';
 const el=document.getElementById('speech-status');
 if(el){el.style.display=owner==='assistant'&&text!=='VOICE IDLE'?'flex':'none';const span=el.querySelector('span');if(span)span.textContent=text;}
 const collab=document.getElementById('collab-audio-status');
 if(collab&&owner==='collaboration')collab.textContent=text==='VOICE IDLE'?'Ready':text;
}
class WorkletSink {
 constructor(ctx,notify){
  this.ctx=ctx;this.notify=notify;this.sent=0;this.played=0;this.rate=0;this.done=false;this.underruns=0;
  this.node=new AudioWorkletNode(ctx,'ele-pcm-player',{numberOfInputs:0,numberOfOutputs:1,outputChannelCount:[1]});
  this.gain=ctx.createGain();this.gain.gain.value=.9;this.node.connect(this.gain).connect(ctx.destination);
  this.node.port.onmessage=({data})=>{this.played=data.played;this.underruns=data.underruns;this.done=data.drained;notify(this,data);};
  this.node.onprocessorerror=()=>{this.error='Audio worklet stopped';notify(this,{error:this.error});};
 }
 get buffered(){return this.rate?Math.max(0,this.sent-this.played)/this.rate:0;}
 write(samples,rate){if(this.rate&&this.rate!==rate)throw Error('Pocket sample rate changed');this.rate=rate;this.sent+=samples.length;this.done=false;this.node.port.postMessage({type:'pcm',samples:samples.buffer,rate},[samples.buffer]);}
 open(){this.done=false;this.node.port.postMessage({type:'open'});}
 end(){this.node.port.postMessage({type:'end'});}
 stop(){this.node.port.onmessage=null;this.node.onprocessorerror=null;try{this.node.disconnect();this.gain.disconnect();this.node.port.close();}catch{}}
}
// Fallback for browsers without AudioWorklet. Blocks are batched (~200 ms),
// one shared gain node, bounded scheduling, no gain/source allocation per HTTP frame.
class ScheduledSink {
 constructor(ctx,notify){
  this.ctx=ctx;this.notify=notify;this.sent=0;this.played=0;this.rate=0;this.done=false;this.underruns=0;this.ending=false;
  this.nodes=new Set();this.entries=[];this.head=0;this.gain=ctx.createGain();this.gain.gain.value=.9;this.gain.connect(ctx.destination);
  this.timer=setInterval(()=>this.tick(),100);
 }
 get buffered(){return this.rate?Math.max(0,this.sent-this.played)/this.rate:0;}
 write(samples,rate){
  if(this.rate&&this.rate!==rate)throw Error('Pocket sample rate changed');this.rate=rate;
  const ctx=this.ctx, now=ctx.currentTime, buffer=ctx.createBuffer(1,samples.length,rate);buffer.getChannelData(0).set(samples);
  const source=ctx.createBufferSource();source.buffer=buffer;source.connect(this.gain);
  if(this.head&&this.head<now){if(now-this.head>.08)this.underruns++;this.head=0;}
  const start=this.head||now+Math.min(2,.7+this.underruns*.25), end=start+buffer.duration;
  this.entries.push({start,end,base:this.sent,length:samples.length,samples,source});this.sent+=samples.length;this.head=end;this.done=false;
  this.nodes.add(source);source.onended=()=>{this.nodes.delete(source);try{source.disconnect();}catch{}this.tick();};source.start(start);
 }
 tick(){
  const now=this.ctx.currentTime;
  while(this.entries.length&&now>=this.entries[0].end){const e=this.entries.shift();this.played=e.base+e.length;this.nodes.delete(e.source);e.source.onended=null;try{e.source.disconnect();}catch{}}
  if(this.entries.length){const e=this.entries[0];this.played=e.base+Math.max(0,Math.min(e.length,Math.floor((now-e.start)*this.rate)));}
  this.done=this.ending&&this.played>=this.sent&&!this.nodes.size;
  this.notify(this,{playing:this.entries.some(e=>now>=e.start&&now<e.end),drained:this.done,underruns:this.underruns});
 }
 recover(){
  // Resume from the last reported sample position, not the start of the response.
  const cursor=this.played,pending=this.entries.map(e=>e.samples.subarray(Math.max(0,cursor-e.base))).filter(a=>a.length);
  for(const n of this.nodes){n.onended=null;try{n.stop();n.disconnect();}catch{}}
  this.nodes.clear();this.entries=[];this.head=0;this.sent=cursor;this.done=false;
  for(const samples of pending)this.write(samples,this.rate);
 }
 open(){this.ending=false;this.done=false;}
 end(){this.ending=true;this.tick();}
 stop(){clearInterval(this.timer);for(const n of this.nodes){n.onended=null;try{n.stop();n.disconnect();}catch{}}this.nodes.clear();try{this.gain.disconnect();}catch{}}
}
// Compare active speech RMS (rather than silence or individual peaks).
function pocketSpeechLevel(samples){
 let peak=0,sum=0,count=0;
 for(const x of samples)peak=Math.max(peak,Math.abs(x));
 if(!Number.isFinite(peak)||peak<.001)return null;
 const gate=Math.max(.001,peak*.05);
 for(const x of samples)if(Math.abs(x)>=gate){sum+=x*x;count++;}
 return count?{rms:Math.sqrt(sum/count),peak}:null;
}
function normalizePocketSegment(samples,target){
 const level=pocketSpeechLevel(samples);if(!level||!target)return;
 // Keep headroom and bound amplification of unusually quiet/noisy segments.
 const gain=Math.min(target/level.rms,.98/level.peak,4);
 for(let i=0;i<samples.length;i++)samples[i]*=gain;
}
class SynchronizedSpeech {
 constructor(){this.generation=0;this.lastError=false;this.voiceLevels=new Map();this.failedVoiceLevels=new Set();this.reset();}
 reset(){
  this.buffer='';this.queued=[];this.display=[];this.fetching=false;this.controllers=new Set();this.sink=null;
  this.normalizationVoices=[];this.normalizationTarget=undefined;this.final=false;this.fallback=false;this.output=null;this.onDrained=null;this.segments=0;this.owner='assistant';this.voice=null;this.endSent=false;this.watchdog=null;this.lastProgress=0;this.lastPlayed=0;this.recovering=false;this.playbackRetries=0;
  this.metric={firstAudioMs:null,firstPCMms:null,rate:null,buffer:0,underruns:0,history:[],backend:'—',started:null,played:0,stage:'Idle',playbackStage:'Idle',retries:0,lastIssue:null};
 }
 get active(){return !!(this.buffer||this.queued.length||this.fetching||(this.sink&&!this.sink.done));}
 get pendingChars(){return this.buffer.length+this.queued.reduce((n,it)=>n+it.raw.length,0);}
 begin(owner,voice,voices=[]){this.stop();this.reset();this.lastError=false;this.owner=owner;this.voice=voice;this.normalizationVoices=[...new Set(voices.filter(v=>v&&v!=='silent'))];return this.generation;}
 async calibrateVoices(generation){
  if(this.normalizationTarget!==undefined||this.normalizationVoices.length<2)return;
  this.normalizationTarget=null;
  for(const voice of this.normalizationVoices){
   if(this.voiceLevels.has(voice)||this.failedVoiceLevels.has(voice))continue;
   try{
    setVoiceStatus('Balancing voices');
    const {samples}=await this.fetchSegment({voice,spoken:'Hello. This is a short sample of my normal speaking voice.'},generation,true);
    if(generation!==this.generation)return;
    const level=pocketSpeechLevel(samples);if(level)this.voiceLevels.set(voice,level);else this.failedVoiceLevels.add(voice);
   }catch{if(generation!==this.generation)return;this.failedVoiceLevels.add(voice);}
  }
  if(generation!==this.generation)return;
  const levels=this.normalizationVoices.map(v=>this.voiceLevels.get(v));
  if(levels.some(v=>!v))return; // Calibration is optional; never block normal narration on failure.
  this.normalizationTarget=Math.min(Math.max(...levels.map(v=>v.rms)),...levels.map(v=>v.rms*.98/v.peak),...levels.map(v=>v.rms*4));
 }
 stop(){
  const previous=this.metric,owner=this.owner;this.generation++;for(const ctrl of this.controllers)ctrl.abort();if(this.sink)this.sink.stop();if(this.watchdog)clearInterval(this.watchdog);
  this.releaseVisible();setVoiceStatus('VOICE IDLE');this.reset();this.metric=previous;this.metric.buffer=0;this.metric.stage='Idle';this.metric.playbackStage='Idle';this.owner=owner;
 }
 attach(output,onDrained){this.output=output;this.onDrained=onDrained||null;}
 appendVisible(text){
  if(!this.output||!text)return;
  const update=()=>this.output?.appendData(text);
  if(typeof eleFollowChat==='function')eleFollowChat(document.getElementById('assistant-chat-container'),update);else update();
 }
 releaseVisible(){
  if(this.output){this.appendVisible(this.display.map(it=>it.words.slice(it.shown).join('')).join('')+this.buffer);}
  this.output=null;this.display=[];
 }
 // Short initial clause, then sentence/phrase-aware longer requests.
 receive(fragment,flush=false){
  if(this.fallback){this.appendVisible(fragment);if(flush){this.final=true;this.drained();}return;}
  if(fragment){if(this.endSent)this.sink?.open();this.final=false;this.endSent=false;}
  this.buffer+=fragment;
  if(this.pendingChars>64000){this.failToText('Speech backlog limit reached; text remains available');if(flush){this.final=true;this.drained();}return;}
  for(;;){
   const first=this.segments===0,target=first?44:240,min=first?18:100,limit=first?95:380;
   let cut=-1,match;const punct=/[.!?;:](?=\s|$)/g;
   while((match=punct.exec(this.buffer))!==null){if(match.index+1>=min&&match.index+1<=limit){cut=match.index+1;break;}if(match.index>=limit)break;}
   if(cut<0&&this.buffer.length>=target){cut=this.buffer.lastIndexOf(' ',target);if(cut<min)cut=this.buffer.indexOf(' ',target);if(cut>limit)cut=limit;}
   if(cut<0&&this.buffer.length>=limit)cut=limit;
   if(cut<0&&flush)cut=this.buffer.length;
   if(cut<=0||(!flush&&cut<min))break;
   // Avoid splitting a UTF-16 surrogate pair at a hard boundary.
   if(cut<this.buffer.length&&/[\uD800-\uDBFF]/.test(this.buffer[cut-1]))cut--;
   this.enqueue(this.buffer.slice(0,cut),this.voice);this.buffer=this.buffer.slice(cut);
  }
  if(flush){if(this.buffer){this.enqueue(this.buffer,this.voice);this.buffer='';}this.final=true;}
  this.pump();this.drained();
 }
 enqueue(raw,voice){
  const spoken=raw.replace(/https?:\/\/\S+/g,'').replace(/[`*_#>\[\]]/g,'').replace(/\s+/g,' ').trim();
  const item={raw,spoken,voice:voice||window.assistantState?.settings?.voice||'alba',begin:null,end:null,shown:0,done:false};
  if(this.output){item.words=raw.match(/\s*\S+\s*|\s+/g)||[raw];this.display.push(item);}
  this.queued.push(item);this.segments++;
 }
 // Completed collaboration contributions are queued in authoritative turn order.
 queueText(text,voice,owner='collaboration',interrupt=false,voices=[]){
  if(!text||voice==='silent')return false;
  if(interrupt||!this.active&&this.owner!==owner||!this.active&&this.fallback)this.begin(owner,voice,voices);
  if(this.active&&this.owner!==owner)return false;
  this.owner=owner;this.voice=voice;this.receive(text,true);return !this.fallback;
 }
 async ensureRunning(ctx){
  if(ctx.state==='running')return;
  let timer;try{await Promise.race([ctx.resume(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('Browser audio context could not resume')),5000);})]);}finally{clearTimeout(timer);}
  if(ctx.state!=='running')throw Error('Browser audio context is '+ctx.state);
 }
 async makeSink(gen){
  const ctx=effects.ctx;if(!ctx)throw Error('Browser audio is unavailable');await this.ensureRunning(ctx);if(gen!==this.generation)return null;
  const notify=(sink,data)=>{if(gen===this.generation&&this.sink===sink)this.progress(sink,data);};
  // Use Web Audio's native clock and one source per complete speech segment.
  // No AudioWorklet message delivery dependency or network backpressure during synthesis.
  this.metric.backend='Buffered Web Audio';return new ScheduledSink(ctx,notify);
 }
 async recoverPlayback(generation){
  if(this.recovering||generation!==this.generation||!this.sink)return;
  if(this.playbackRetries>=2){this.failToText('Browser playback clock stopped after recovery attempts');return;}
  this.recovering=true;this.playbackRetries++;this.metric.retries++;this.metric.playbackStage='Recovering playback';this.metric.lastIssue='Playback clock stopped';setVoiceStatus('Recovering audio');
  try{await this.ensureRunning(effects.ctx);if(generation!==this.generation)return;this.sink.recover();this.lastProgress=performance.now();}
  catch(e){if(generation===this.generation)this.metric.lastIssue=e.message;}
  finally{if(generation===this.generation){this.recovering=false;this.lastProgress=performance.now();}}
 }
 progress(sink,data){
  if(sink.played!==this.lastPlayed||sink.buffered<.05){if(sink.played>this.lastPlayed)this.playbackRetries=0;this.lastProgress=performance.now();this.lastPlayed=sink.played;}
  if(data.error){this.failToText(data.error);return;}
  this.metric.buffer=sink.buffered;this.metric.underruns=sink.underruns;this.metric.played=sink.played/(sink.rate||1);
  if(data.playing&&this.metric.firstAudioMs===null&&this.metric.started!==null)this.metric.firstAudioMs=performance.now()-this.metric.started;
  if(data.playing&&!this.recovering){this.metric.playbackStage='Speaking';setVoiceStatus('Speaking');}else if(!sink.done&&(sink.buffered>0||this.fetching)&&!this.recovering){this.metric.playbackStage='Buffering';setVoiceStatus('Buffering audio');}
  this.reveal(sink.played);this.drained();
 }
 reveal(played){
  while(this.output&&this.display.length){
   const item=this.display[0];if(item.begin===null||played<item.begin)break;
   const fraction=item.done?Math.min(1,(played-item.begin)/Math.max(1,item.end-item.begin)):Math.min(.95,(played-item.begin)/Math.max(1,(this.sink?.rate||24000)*item.words.length*.3));
   const target=item.done&&played>=item.end?item.words.length:Math.floor(Math.max(0,fraction)*item.words.length);
   if(target>item.shown){this.appendVisible(item.words.slice(item.shown,target).join(''));item.shown=target;}
   if(item.done&&played>=item.end){this.display.shift();continue;}break;
  }
 }
 async fetchSegment(item,generation,calibration=false){
  let last;
  for(let attempt=0;attempt<(calibration?1:3);attempt++){
   if(generation!==this.generation)throw Error('Cancelled');
   const ctrl=new AbortController();this.controllers.add(ctrl);let reader,timer,networkMs=0;
   const timed=async(fn,timeout)=>{const t=performance.now();timer=setTimeout(()=>ctrl.abort(),timeout);try{return await fn();}finally{clearTimeout(timer);networkMs+=performance.now()-t;}};
   try{
    this.metric.stage='Waiting for Pocket TTS';
    const response=await timed(()=>fetch('/api/tts/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:item.spoken,voice:item.voice,buffered:true}),signal:ctrl.signal}),calibration?20000:125000);
    if(!response.ok){const data=await timed(()=>response.json().catch(()=>({})),10000);throw Error(data.error||`Pocket service HTTP ${response.status}`);}
    if(!response.body||response.headers.get('X-Audio-Format')!=='pcm_s16le')throw Error('Pocket PCM stream unavailable');
    const rate=Number(response.headers.get('X-Sample-Rate'));if(!Number.isInteger(rate)||rate<8000||rate>96000)throw Error('Invalid sample rate');
    reader=response.body.getReader();const chunks=[];let bytes=0;
    this.metric.stage='Receiving PCM';
    while(true){const next=await timed(()=>reader.read(),calibration?20000:95000);if(generation!==this.generation)throw Error('Cancelled');if(next.done)break;if(!next.value?.length)continue;
     if(!calibration&&this.metric.firstPCMms===null)this.metric.firstPCMms=performance.now()-this.metric.started;
     bytes+=next.value.length;if(bytes>rate*2*90)throw Error('Speech segment exceeded 90 seconds');chunks.push(next.value);
    }
    const expected=response.headers.get('Content-Length');
    if(!bytes||bytes%2||(expected!==null&&Number(expected)!==bytes))throw Error('Empty or truncated PCM stream');
    const raw=new Uint8Array(bytes);let pos=0;for(const chunk of chunks){raw.set(chunk,pos);pos+=chunk.length;}
    const view=new DataView(raw.buffer),samples=new Float32Array(bytes/2);for(let i=0;i<samples.length;i++)samples[i]=view.getInt16(i*2,true)/32768;
    return {samples,rate,networkMs};
   }catch(e){last=ctrl.signal.aborted?'Pocket synthesis or PCM delivery timed out':e.message;if(generation!==this.generation)throw Error('Cancelled');this.metric.lastIssue=last;}
   finally{clearTimeout(timer);ctrl.abort();if(reader){reader.cancel().catch(()=>{});try{reader.releaseLock();}catch{}}this.controllers.delete(ctrl);}
   if(!calibration&&attempt<2){this.metric.retries++;this.metric.stage='Retrying synthesis';setVoiceStatus('Recovering speech');await speechSleep(1000*(attempt+1));}
  }
  throw Error(last||'Pocket synthesis failed');
 }
 async pump(){
  if(this.fetching||this.fallback||!this.queued.length){this.drained();return;}
  const ctx=effects.ctx;if(!ctx)return this.failToText('Browser audio is unavailable; enable voice playback first');
  const generation=this.generation,item=this.queued.shift();this.fetching=true;
  try{
   await this.ensureRunning(ctx);if(generation!==this.generation)return;
   if(!this.sink||this.sink.done){if(this.sink)this.sink.stop();this.sink=await this.makeSink(generation);if(generation!==this.generation||!this.sink)return;this.lastProgress=performance.now();this.lastPlayed=0;}
   const sink=this.sink;sink.open();this.endSent=false;
   if(!this.watchdog)this.watchdog=setInterval(()=>{if(generation===this.generation&&this.sink&&this.sink.buffered>.05&&performance.now()-this.lastProgress>12000)this.recoverPlayback(generation);},500);
   if(!item.spoken){item.begin=item.end=sink.sent;item.done=true;this.reveal(sink.played);return;}
   if(this.metric.started===null)this.metric.started=performance.now();setVoiceStatus('Buffering audio');
   // Fetch an entire bounded segment before committing any of its audio.
   // A failed download can safely be retried without narrating words twice.
   await this.calibrateVoices(generation);if(generation!==this.generation)return;
   const {samples,rate,networkMs}=await this.fetchSegment(item,generation);if(generation!==this.generation)return;
   this.metric.stage='Queued for playback';
   while(sink.buffered>=6||this.recovering){if(generation!==this.generation)return;await speechSleep(60);}
   if(generation!==this.generation)return;
   await this.ensureRunning(ctx);if(generation!==this.generation)return;
   if(sink.buffered<.05)this.lastProgress=performance.now();
   normalizePocketSegment(samples,this.normalizationTarget);
   item.begin=sink.sent;sink.write(samples,rate);this.metric.stage='Segment delivered';item.done=true;item.end=sink.sent;this.reveal(sink.played);
   const speed=(samples.length/rate)/(Math.max(1,networkMs)/1000);this.metric.rate=speed;this.metric.history.push({time:Date.now(),speed});if(this.metric.history.length>60)this.metric.history.shift();
  }catch(e){if(generation===this.generation)this.failToText(e.message);}
  finally{if(generation===this.generation){this.fetching=false;this.pump();this.drained();}}
 }
 failToText(reason,quiet=false){
  if(this.fallback)return;this.fallback=true;this.generation++;
  // Preserve the current text even if synthesis stopped mid-segment.
  const output=this.output;this.releaseVisible();this.output=output;for(const ctrl of this.controllers)ctrl.abort();this.controllers.clear();if(this.sink)this.sink.stop();this.sink=null;
  this.queued=[];this.buffer='';this.fetching=false;this.metric.buffer=0;this.metric.stage='Failed';this.metric.playbackStage='Stopped';this.metric.lastIssue=reason;if(this.watchdog)clearInterval(this.watchdog);this.watchdog=null;
  setVoiceStatus(quiet?'Audio muted · text live':'Audio unavailable · text live');
  if(!quiet&&!this.lastError){this.lastError=true;if(typeof showToast==='function')showToast('Pocket speech: '+reason,'error');}
  this.drained();
 }
 drained(){
  if(!this.final||this.fetching||this.queued.length||this.buffer)return;
  if(this.sink&&!this.endSent){this.endSent=true;this.sink.end();return;}
  if(this.sink&&!this.sink.done)return;
  if(this.sink){this.sink.stop();this.sink=null;}
  if(this.watchdog)clearInterval(this.watchdog);this.watchdog=null;
  if(this.onDrained){const cb=this.onDrained;this.onDrained=null;cb();}
  if(!this.fallback){this.metric.stage='Idle';this.metric.playbackStage='Idle';setVoiceStatus('VOICE IDLE');}
 }
 diagnostics(){return {...this.metric,owner:this.owner,active:this.active,pendingChars:this.pendingChars,modelInstances:1};}
}
const speech=new SynchronizedSpeech();

// Actual measured browser-side speech diagnostics, no simulated readings.
let pocketServiceMetrics=null;
async function refreshPocketPerformance(){try{const r=await fetch('/api/tts/status');if(r.ok)pocketServiceMetrics=await r.json();}catch{}}
function renderSpeechPerformance(){
 const root=document.getElementById('ele-speech-performance');if(!root)return;
 const m=speech.diagnostics(),fmt=(x,d=0)=>Number.isFinite(x)?x.toFixed(d):'—';
 const metrics=[['First PCM',m.firstPCMms===null?'—':fmt(m.firstPCMms)+' ms'],['First audible audio',m.firstAudioMs===null?'—':fmt(m.firstAudioMs)+' ms'],['Pocket synthesis speed',Number.isFinite(pocketServiceMetrics?.speech_metrics?.last_speed)?fmt(pocketServiceMetrics.speech_metrics.last_speed,2)+'×':'—'],['Delivered audio / fetch time',m.rate===null?'—':fmt(m.rate,2)+'×'],['Buffered audio',fmt(m.buffer,1)+' s'],['Buffer underruns',String(m.underruns)],['Pending speech',m.pendingChars?Math.round(m.pendingChars/14)+' s (est.)':'0 s'],['Playback engine',m.backend],['Synthesis / delivery',m.stage],['Playback stage',m.playbackStage],['Recovery attempts',String(m.retries)],['Last issue',m.lastIssue||'None'],['Pocket model instances',Number.isFinite(pocketServiceMetrics?.model_instances)?String(pocketServiceMetrics.model_instances):'1 (configured)']];
 root.replaceChildren();const header=document.createElement('h3');header.textContent='Pocket TTS performance';root.append(header);
 const grid=document.createElement('div');grid.className='ele-speech-metric-grid';
 for(const [name,value] of metrics){const card=document.createElement('div'),label=document.createElement('small'),n=document.createElement('strong');label.textContent=name;n.textContent=value;card.append(label,n);grid.append(card);}root.append(grid);
 const title=document.createElement('small');title.textContent='Delivered audio / active fetch time · last 60 segments';root.append(title);
 if(!m.history.length){const empty=document.createElement('p');empty.textContent='Speech measurements appear automatically during narration.';empty.className='ele-speech-empty';root.append(empty);return;}
 const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 310 112');svg.setAttribute('role','img');svg.setAttribute('aria-label','Measured speech delivery speed, real-time threshold at one times');
 const high=Math.max(2,Math.ceil(Math.max(...m.history.map(s=>s.speed))));
 const add=(type,attrs,text)=>{const el=document.createElementNS(ns,type);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);if(text!==undefined)el.textContent=text;svg.append(el);return el;};
 const x=i=>30+(m.history.length===1?268:i*268/(m.history.length-1)),y=v=>92-Math.min(high,v)*82/high;
 for(const v of [...new Set([0,1,Math.round(high/2),high])].sort((a,b)=>a-b)){add('line',{x1:30,y1:y(v),x2:298,y2:y(v),stroke:v===1?'#d99a50':'#72839a','stroke-opacity':v===1?1:.35,'stroke-dasharray':'3 4'});add('text',{x:24,y:y(v)+3,'text-anchor':'end','font-size':9,fill:'currentColor'},v+'×');}
 add('path',{d:m.history.map((s,i)=>(i?'L':'M')+x(i)+' '+y(s.speed)).join(' '),fill:'none',stroke:'#61c8a0','stroke-width':2.2,'stroke-linejoin':'round','stroke-linecap':'round'});
 add('circle',{cx:x(m.history.length-1),cy:y(m.history.at(-1).speed),r:3,fill:'#61c8a0'});
 add('text',{x:30,y:108,'font-size':9,fill:'currentColor'},'Earlier');add('text',{x:298,y:108,'text-anchor':'end','font-size':9,fill:'currentColor'},'Latest');root.append(svg);
}
