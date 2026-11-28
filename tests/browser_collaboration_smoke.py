# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Optional browser smoke test: python tests/browser_collaboration_smoke.py.
Requires Jinja2, Playwright and installed Chromium. Uses simulated inference/PCM, not live TTS.
"""
import os, pathlib, json, urllib.parse, shutil
from jinja2 import Environment,FileSystemLoader
from playwright.sync_api import sync_playwright
root=pathlib.Path(__file__).resolve().parents[1]/'system/web'
env=Environment(loader=FileSystemLoader(root/'templates'), autoescape=True)
env.globals['url_for']=lambda endpoint, filename='', **kwargs: '/static/'+filename+('?' + urllib.parse.urlencode(kwargs) if kwargs else '')
html=env.get_template('full.html').render()
models=[{'name':'gemma4:e4b-mlx','display_name':'Gemma 4 E4B','parameters':'4B','size_gb':9.5,'is_cloud':False},{'name':'llama3.2:3b','display_name':'Llama 3.2','parameters':'3B','size_gb':2,'is_cloud':False},{'name':'gemma4:e2b-mlx','display_name':'Gemma 4 E2B','parameters':'2B','size_gb':7.5,'is_cloud':False}]
voices=[{'id':'alba','name':'Alba'},{'id':'jane','name':'Jane'},{'id':'mary','name':'Mary'},{'id':'custom_a','name':'Example custom','custom':True}]
now='2026-11-27T16:50:00-05:00'
rows=[{'id':'fixture-1','title':'What constitutes genuine intelligence?','status':'completed','created':now,'updated':now},{'id':'fixture-2','title':'Design a self-sufficient research facility','status':'stopped','created':now,'updated':now}]
socket_mock='''window.fixtureEvents=[];window.fixtureHandlers={};window.io=function(){const s={connected:true,on(n,f){window.fixtureHandlers[n]=f;},emit(n,d){window.fixtureEvents.push({n,d});}};setTimeout(()=>window.fixtureHandlers.connect?.(),10);return s;};window.fixtureEmit=(n,d)=>window.fixtureHandlers[n]?.(d);'''
import re
fixture_data={'/api/models':{'models':models,'max_agents':10},'/api/models/local':{'status':'success','models':[]},'/api/models/running':{'status':'success','running':[]},'/api/tts/voices':{'voices':voices},'/api/resources/metrics':{'cpu':12.2,'memory':46.3,'gpu':2.,'uptime':423,'available_bytes':34*1073741824,'total_bytes':64*1073741824,'swap_used_bytes':0,'unified_memory':True,'memory_pressure':'Normal'},'/api/deliberations':{'deliberations':rows},'/api/config/system-prompt':{'system_prompt':'Collaborate effectively.'},'/api/config/advanced-settings':{'status':'success','advanced_settings':{'max_rounds':100,'completion_detection_enabled':True,'completion_markers':['[DONE]']}},'/api/config/system':{'max_agents':10},'/api/debug/status':{'debug_mode':False},'/api/collaboration/research':{'evidence':'SOURCE: Test evidence\nURL: https://example.org\nSUMMARY: Mock source, not live research.'}}
for d in rows: fixture_data['/api/deliberations/'+d['id']]=dict(d,objective=d['title'],participants=[{'model':'gemma4:e4b-mlx'},{'model':'llama3.2:3b'}],turns=[{'speaker':'gemma4:e4b-mlx','content':'We should distinguish **intelligence** from mere fluency.'},{'speaker':'llama3.2:3b','content':'Agreed, but the strongest test is a novel problem with a verifiable solution.'}],reason='Team Lead synthesis finished')
def inline_document(theme):
 def script(m):
  path=m.group(1).split('?')[0];src=socket_mock if path=='/static/vendor/socket.io.min.js' else (root/path.lstrip('/')).read_text();return '<script>'+src.replace('</script','<\\/script')+'</script>'
 def css(m):return '<style>'+ (root/m.group(1).split('?')[0].lstrip('/')).read_text()+'</style>'
 rendered=re.sub(r'<script src="([^"]+)"\s*></script>',script,html)
 rendered=re.sub(r'<link rel="stylesheet" href="([^"]+)"\s*>',css,rendered)
 init="""<script>const storageFixture=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>storageFixture.get(k)??null,setItem:(k,v)=>storageFixture.set(k,String(v)),removeItem:k=>storageFixture.delete(k)}});localStorage.setItem('theme',THEME);localStorage.setItem('ele.collaboration.audio',JSON.stringify({enabled:false}));const fixtureData=DATA;window.fetch=async function(url,options){const path=String(url).split('?')[0];if(options?.method==='DELETE'&&path.startsWith('/api/deliberations')){const id=path.split('/')[3];const rows=fixtureData['/api/deliberations'].deliberations;const deleted=rows.filter(d=>(!id||d.id===id)&&!(collaborationActive&&d.id===currentCollaborationId)).map(d=>d.id);fixtureData['/api/deliberations'].deliberations=rows.filter(d=>!deleted.includes(d.id));for(const i of deleted)delete fixtureData['/api/deliberations/'+i];return {ok:true,status:200,json:async()=>({deleted,count:deleted.length})};}return {ok:true,status:200,json:async()=>fixtureData[path]||{status:'success',models:[],providers:[]}};};</script>""".replace('THEME',json.dumps(theme)).replace('DATA',json.dumps(fixture_data))
 return rendered.replace('<head>','<head>'+init,1)
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path=os.environ.get('ELE_TEST_CHROMIUM') or shutil.which('chromium') or p.chromium.executable_path,headless=True,args=['--no-sandbox'])
 page=browser.new_page(viewport={'width':1440,'height':900})
 errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.set_content(inline_document('dark'),wait_until='domcontentloaded');page.wait_for_selector('#local-models-container .model-card',state='attached');page.wait_for_selector('.collective-history-item')
 live=page.locator('#collective-active-deliberation');assert not live.is_visible();assert page.locator('.page-title h1').inner_text()=='Collaboration'
 page.locator('[data-page=settings]').click();assert page.locator('#settings-page').is_visible();page.locator('.collective-brand').click();assert page.locator('#collaboration-page').is_visible();assert not live.is_visible()
 page.locator('#edit-team-btn').click();page.locator('#local-models-container .model-checkbox').nth(0).check();page.locator('#local-models-container .model-checkbox').nth(1).check();page.locator('#ele-team-dialog').get_by_role('button',name='Done').click()
 page.locator('#problem').fill('Test live navigation');page.locator('#start-btn').click();assert live.is_visible();assert page.locator('.collective-new').is_disabled()
 agents=[{'id':'a','role':'Gemma','model':models[0]['name']},{'id':'b','role':'Llama','model':models[1]['name']}]
 page.evaluate("data=>fixtureEmit('collaboration_update',data)",{'status':'started','collaboration_id':'live-fixture','agents':agents,'team_lead_id':'b','team_lead_name':'Llama','discussion_rounds':3})
 page.evaluate("fixtureData['/api/deliberations'].deliberations.push({id:'live-fixture',title:'Test live navigation',status:'running',created:'2026-11-27T12:00:00'});refreshDeliberations()")
 page.wait_for_selector('.collective-history-item:has-text("Active now")')
 data={'collaboration_id':'live-fixture','message_id':'live-fixture:1','agent_id':'a','agent':'Gemma','model':models[0]['name'],'is_team_lead':False,'phase':'discussion','round':1}
 page.evaluate("data=>fixtureEmit('turn_change',data)",data);page.evaluate("data=>fixtureEmit('thought_chunk',data)",dict(data,chunk='First contribution ',done=False));page.wait_for_timeout(100)
 page.locator('#problem').fill('Draft guidance');page.evaluate("window.outputBefore=document.getElementById('output');window.loadCount=0;window.originalLoadModels=loadModels;loadModels=()=>{window.loadCount++;window.loadStack=new Error().stack;return originalLoadModels()};void 0")
 page.locator('[data-page=settings]').click();assert page.locator('#settings-page').is_visible();assert live.is_visible();assert not live.evaluate("el=>el.classList.contains('active')")
 page.evaluate("data=>fixtureEmit('thought_chunk',data)",dict(data,content='First contribution finished while away.',done=True));page.wait_for_timeout(100)
 live.click();assert page.locator('#collaboration-page').is_visible();assert live.evaluate("el=>el.classList.contains('active')");assert page.locator('#output').inner_text().find('First contribution finished while away.')>=0;assert page.locator('#problem').input_value()=='Draft guidance';assert page.evaluate("document.getElementById('output')===outputBefore")
 page.wait_for_timeout(250);assert page.evaluate('loadCount===0');assert page.evaluate("fixtureEvents.filter(e=>e.n==='collaboration_turn_presented').length===1")
 page.locator('[data-page=config]').click();page.locator('.collective-history-item:has-text("Active now")').click();assert page.locator('#collaboration-page').is_visible();assert not page.locator('#collective-archive-dialog').is_visible()
 page.locator('[data-page=settings]').click();page.evaluate("fixtureEmit('collaboration_update',{status:'completed',collaboration_id:'live-fixture',reason:'Finished'})");assert not live.is_visible();assert not page.locator('.collective-new').is_disabled()
 page.locator('.collective-brand').click();assert page.locator('#output').inner_text().find('First contribution finished while away.')>=0
 page.locator('.collective-history-item').first.click();page.wait_for_selector('.collective-archived-turn');page.locator('#collective-archive-dialog').get_by_role('button',name='Close',exact=True).last.click()
 page.locator('.collective-new').click();assert page.locator('.collective-welcome').is_visible();assert page.locator('#problem').input_value()=='';assert not live.is_visible()
 # Individual deletion, confirmation cancellation, and bulk deletion with an active discussion.
 page.once('dialog',lambda d:d.dismiss());page.locator('.collective-history-delete').first.click();assert page.locator('.collective-history-item').count()==3
 page.locator('.collective-history-item:has-text("What constitutes")').click();page.wait_for_selector('.collective-archived-turn');page.once('dialog',lambda d:d.accept());page.locator('#collective-delete-current').click();page.wait_for_function("!document.getElementById('collective-archive-dialog').open && deliberations.length===2")
 page.locator('#problem').fill('Deletion protection test');page.locator('#start-btn').click();page.evaluate("fixtureEmit('collaboration_update',{status:'started',collaboration_id:'protected',agents:[],discussion_rounds:3});fixtureData['/api/deliberations'].deliberations.push({id:'protected',title:'Protected discussion',status:'running',created:'2026-11-27T12:00:00'});refreshDeliberations()")
 page.wait_for_selector('.collective-history-item:has-text("Protected discussion")');assert page.locator('.collective-history-row:has-text("Protected discussion") .collective-history-delete').count()==0
 page.once('dialog',lambda d:d.accept());page.locator('#collective-delete-all').click();page.wait_for_function("deliberations.length===1 && deliberations[0].id==='protected'");assert live.is_visible();assert page.locator('#collective-delete-all').is_disabled()
 page.evaluate("fixtureEmit('collaboration_update',{status:'completed',collaboration_id:'protected'});fixtureData['/api/deliberations'].deliberations[0].status='completed';refreshDeliberations()")
 page.wait_for_selector('.collective-history-delete');page.once('dialog',lambda d:d.accept());page.locator('.collective-history-delete').click();page.wait_for_function("deliberations.length===0");assert page.locator('#collective-delete-all').is_disabled()
 print('PASS: deletion confirmation, individual deletion, bulk deletion, live discussion protection')
 assert not errors,errors
 # Real Web Audio scheduling and real PCM parsing; only synthesis and model events are simulated.
 page.evaluate("""window.pcmCalls=[]; const fixtureFetch=window.fetch; window.fetch=async (url,opts)=>{if(url!='/api/tts/stream')return fixtureFetch(url,opts);pcmCalls.push(JSON.parse(opts.body));const pcm=new Int16Array(4800);for(let i=0;i<pcm.length;i++)pcm[i]=Math.round(1500*Math.sin(i*2*Math.PI*440/24000));return new Response(pcm.buffer,{headers:{'X-Audio-Format':'pcm_s16le','X-Sample-Rate':'24000','Content-Length':String(pcm.byteLength)}});};setCollaborationAudioEnabled(true);void 0""")
 for n in range(3):
  if n: page.locator('.collective-new').click()
  page.evaluate('window.previousContext=effects.ctx;void 0')
  page.locator('#problem').fill('Repeat audio test '+str(n));page.locator('#start-btn').click()
  assert page.evaluate('effects.ctx!==previousContext && effects.ctx.state!=="closed" && !collabSessionMuted')
  cid='audio-'+str(n);mid=cid+':1';data=dict(data,collaboration_id=cid,message_id=mid)
  page.evaluate("data=>fixtureEmit('collaboration_update',data)",{'status':'started','collaboration_id':cid,'agents':agents,'team_lead_id':'b','team_lead_name':'Llama','discussion_rounds':3})
  page.evaluate("data=>fixtureEmit('turn_change',data)",data)
  page.evaluate("data=>fixtureEmit('thought_chunk',data)",dict(data,content='This is a narrated response.',done=True))
  page.wait_for_function("speech.sink && speech.sink.sent>0")
  if n==1: page.locator('#ele-stop-audio').click()
  page.wait_for_function("mid=>fixtureEvents.some(e=>e.n==='collaboration_turn_presented'&&e.d.message_id===mid)",arg=mid,timeout=10000)
  page.wait_for_function("document.getElementById('output').innerText.includes('This is a narrated response.')");assert page.locator('#output').inner_text().find('This is a narrated response.')>=0
  assert page.evaluate('speech.diagnostics().lastIssue===null')
  page.evaluate("cid=>fixtureEmit('collaboration_update',{status:'completed',collaboration_id:cid})",cid)
 assert page.evaluate('pcmCalls.length===3')
 assert not errors,errors
 print('PASS: three consecutive discussions using native Web Audio and synthetic PCM, including Stop audio and next-session reactivation')
 print('PASS: idle navigation, active link lifecycle, live transcript and guidance preservation, background turn acknowledgement, no model reload, live archive return, completion while away, historical archive, new discussion reset')
 browser.close()
