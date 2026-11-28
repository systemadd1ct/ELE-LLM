/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const ctx=vm.createContext({window:{},document:{addEventListener(){},getElementById(){return null;}},localStorage:{getItem(){return null;}},console});
vm.runInContext(fs.readFileSync('system/web/static/js/pocket-speech.js','utf8')+'\n'+fs.readFileSync('system/web/static/js/collaboration.js','utf8')+`
collabVoiceCatalog=[{id:'custom_a',name:'Example Voice A',custom:true},{id:'custom_b',name:'Example Voice B',custom:true}];
collabAudio.voices={'gemma4:e4b-mlx':'custom_a','other':'custom_b'};
window.selectedModels=new Map([['gemma4:e4b-mlx',{}],['other',{}]]);
globalThis.api={speech,pocketSpeechLevel,normalizePocketSegment,collaborationSpeakerLabel,collaborationNormalizationVoices};`,ctx);
const {speech,pocketSpeechLevel:level,normalizePocketSegment:normalize,collaborationSpeakerLabel:label,collaborationNormalizationVoices:voices}=ctx.api;
(async()=>{
assert.equal(label('gemma4:e4b-mlx'),'gemma4:e4b-mlx (Example Voice A)');assert.equal(label('gemma4:e4b-mlx','custom_b'),'gemma4:e4b-mlx (Example Voice B)');assert.equal(label('other','silent'),'other (Muted)');assert.deepEqual(Array.from(voices()),['custom_a','custom_b']);
const samples=v=>Float32Array.from([0,v,-v,v,-v,0]);let calls=[];
speech.fetchSegment=async(item,g,calibration)=>{assert.equal(calibration,true);calls.push(item.voice);return {samples:samples(item.voice==='custom_a'?.2:.4)};};
speech.begin('collaboration','custom_a',voices());await speech.calibrateVoices(speech.generation);assert.ok(Math.abs(speech.normalizationTarget-.4)<1e-6);assert.equal(calls.length,2);
const quiet=samples(.2),loud=samples(.4);normalize(quiet,speech.normalizationTarget);normalize(loud,speech.normalizationTarget);assert.ok(Math.abs(level(quiet).rms-level(loud).rms)<1e-6);assert.ok(Math.abs(level(loud).rms-.4)<1e-6);
speech.begin('collaboration','custom_b',voices());await speech.calibrateVoices(speech.generation);assert.equal(calls.length,2);
const peaked=Float32Array.from([.99,.1,.1,.1]);normalize(peaked,.8);assert.ok(level(peaked).peak<=.980001);const silence=samples(0);normalize(silence,.4);assert.equal(level(silence),null);
speech.begin('collaboration','custom_a',['custom_a','silent']);await speech.calibrateVoices(speech.generation);assert.equal(speech.normalizationTarget,undefined);
speech.begin('collaboration','custom_a',['custom_a','missing']);speech.fetchSegment=async()=>{throw Error('offline');};await speech.calibrateVoices(speech.generation);assert.equal(speech.normalizationTarget,null);const original=samples(.2);normalize(original,speech.normalizationTarget);assert.ok(Math.abs(level(original).rms-.2)<1e-6);
console.log('Selected voice calibration, caching, peak safety, fallback and clean speaker labels passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
