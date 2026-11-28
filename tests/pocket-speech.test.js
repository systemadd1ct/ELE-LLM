/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
const assert=require('node:assert/strict');
const vm=require('node:vm');const fs=require('node:fs');
const context=vm.createContext({window:{assistantState:{settings:{voice:'alba'}}},document:{getElementById:()=>null},showToast:()=>{},console});
vm.runInContext(fs.readFileSync('system/web/static/js/pocket-speech.js','utf8')+`
 globalThis.testSpeech=speech;`,context);
const speech=context.testSpeech;
let output='';let drained=0;
speech.attach({appendData:s=>output+=s},()=>drained++);
speech.receive('Hello there, this is a streaming response with more words.');
// No audio context: fall back to exact text instead of losing queued content.
speech.receive(' And a final line.',true);
assert.equal(output,'Hello there, this is a streaming response with more words. And a final line.');assert.equal(drained,1);
speech.stop();output='';speech.pump=()=>{};speech.attach({appendData:s=>output+=s});speech.receive('A short first segment should queue before the answer ends.');assert.ok(speech.queued.length>0);speech.failToText('muted',true);speech.receive(' Tail.',true);assert.equal(output,'A short first segment should queue before the answer ends. Tail.');
console.log('Pocket segmentation and text fallback passed');
