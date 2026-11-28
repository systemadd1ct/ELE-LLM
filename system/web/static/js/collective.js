/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Collective workspace: presentation, local archive browsing and evidence input.
// No inference or audio scheduling takes place in this module.
let deliberations=[], archiveSelection=null, archiveRequest=0, researchResult='', researchRequest=0, archiveDeleting=false;
const collectiveEl=id=>document.getElementById(id);
function collectiveText(tag,text,className){const el=document.createElement(tag);el.textContent=text;if(className)el.className=className;return el;}
function refreshCollectiveParticipants(){const el=collectiveEl('collective-team-count');if(el)el.textContent=String(window.selectedModels?.size||0);}
function showCollectiveSpeaker(model){for(const el of document.querySelectorAll('#selected-models-container .selected-model-tag'))el.classList.toggle('collective-current-speaker',el.dataset.model===model);}
// Navigation is separate from discussion creation: never reset a live transcript.
function returnToDeliberation(){navigateTo('collaboration');}
function startNewDeliberation(){
 if(collaborationActive){returnToDeliberation();return;}
 returnToDeliberation();clearOutput();const input=collectiveEl('problem');if(input){input.value='';input.focus();}
}
function collectiveStateChanged(label,active){
 const changed=document.body.classList.contains('collective-in-session')!==active;
 document.body.classList.toggle('collective-in-session',active);
 const live=collectiveEl('collective-active-deliberation');
 if(live){live.hidden=!active;live.classList.toggle('active',active&&window.currentPage==='collaboration');if(active&&window.currentPage==='collaboration')live.setAttribute('aria-current','page');else live.removeAttribute('aria-current');}
 if(changed)renderDeliberations();
 if(!active)showCollectiveSpeaker(null);
 const hint=document.querySelector('.ele-team-composer-actions>span');if(hint)hint.textContent=active?'Enter to send guidance · Shift+Enter for a new line':'Enter to convene · Shift+Enter for a new line';
 const newButton=document.querySelector('.collective-new');if(newButton)newButton.disabled=active;
}
function setCollectiveObjective(text){collectiveEl('collective-objective').hidden=false;collectiveEl('collective-objective-text').textContent=text;collectiveEl('collective-objective-text').title=text;}
function resetCollectiveWorkspace(){collectiveEl('collective-objective').hidden=true;collectiveEl('collective-objective-text').textContent='';collectiveEl('problem').placeholder='What should your team investigate?';showCollectiveSpeaker(null);refreshDeliberations();}
function useDeliberationTemplate(kind){
 const templates={debate:'Debate the following proposition from genuinely different perspectives. Challenge each other’s reasoning, identify the strongest arguments on each side, and synthesize what remains unresolved.\n\nProposition: ',solve:'Work together to solve the following problem. Develop candidate solutions, independently verify the constraints and calculations, and correct each other’s mistakes.\n\nProblem: ',review:'Critically evaluate the following claim. Identify assumptions, counterexamples and missing evidence. Build a stronger conclusion through discussion.\n\nClaim: '};
 const input=collectiveEl('problem');if(!input||!templates[kind])return;if(input.value.trim()&&!confirm('Replace the current draft?'))return;input.value=templates[kind];input.focus();input.setSelectionRange(input.value.length,input.value.length);
}
async function collectiveJSON(url,options){const response=await fetch(url,options), data=await response.json();if(!response.ok)throw Error(data.error||'Request failed');return data;}
async function refreshDeliberations(){
 const req=++archiveRequest;
 try{const result=await collectiveJSON('/api/deliberations',{cache:'no-store'});if(req!==archiveRequest)return;deliberations=result.deliberations||[];renderDeliberations();}
 catch(e){if(req!==archiveRequest)return;const root=collectiveEl('collective-history');if(root)root.replaceChildren(collectiveText('p',e.message,'collective-empty'));}
}
function archiveStatus(status){return ({completed:'Complete',stopped:'Stopped',running:'In progress / interrupted',waiting_for_human:'Awaiting input / interrupted',idle:'Draft'})[status]||status;}
function renderDeliberations(){
 const root=collectiveEl('collective-history');if(!root)return;root.replaceChildren();const q=(collectiveEl('collective-search')?.value||'').toLowerCase();
 const all=collectiveEl('collective-delete-all');if(all)all.disabled=archiveDeleting||!deliberations.some(d=>!isLiveDeliberation(d.id));
 const filtered=deliberations.filter(d=>d.title.toLowerCase().includes(q));
 if(!filtered.length){root.append(collectiveText('p',q?'No matching discussions.':'Your discussions will appear here.','collective-empty'));return;}
 for(const row of filtered){
  const b=collectiveText('button','','collective-history-item');b.type='button';b.title=row.title;
  const isLive=isLiveDeliberation(row.id);
  const title=collectiveText('strong',row.title||'Untitled discussion'),meta=collectiveText('small',(isLive?'Active now':archiveStatus(row.status))+' · '+new Date(row.created).toLocaleDateString());b.append(title,meta);b.onclick=()=>{if(collaborationActive&&row.id===currentCollaborationId)returnToDeliberation();else openDeliberation(row.id);};const item=collectiveText('div','','collective-history-row');item.append(b);
  if(!isLive){const del=collectiveText('button','','collective-history-delete');del.type='button';del.title='Delete discussion';del.setAttribute('aria-label','Delete '+row.title);del.innerHTML='<i class="fas fa-trash" aria-hidden="true"></i>';del.disabled=archiveDeleting;del.onclick=()=>deleteDeliberations(row.id,row.title);item.append(del);}root.append(item);
 }
}
function isLiveDeliberation(id){return collaborationActive&&id===currentCollaborationId;}
function deleteSelectedDeliberation(){if(archiveSelection)return deleteDeliberations(archiveSelection.id,archiveSelection.title);}
async function deleteDeliberations(id,title){
 if(archiveDeleting||(id&&isLiveDeliberation(id)))return;
 if(!confirm(id?'Delete this saved discussion permanently?\n\n'+title:'Delete ALL saved discussions permanently? Any active deliberation will be kept. This cannot be undone.'))return;
 archiveDeleting=true;renderDeliberations();collectiveEl('collective-delete-current').disabled=true;
 try{
  const result=await collectiveJSON('/api/deliberations'+(id?'/'+encodeURIComponent(id):''),{method:'DELETE'});
  const deleted=new Set(result.deleted);++archiveRequest;
  deliberations=deliberations.filter(d=>!deleted.has(d.id));
  if(archiveSelection&&deleted.has(archiveSelection.id)){++openDeliberation.token;archiveSelection=null;collectiveEl('collective-archive-dialog').close();}
  if(!collaborationActive&&deleted.has(currentCollaborationId))clearOutput();
  showToast(result.count===1?'Discussion deleted.':result.count+' discussions deleted.','success');
 }catch(e){showToast(e.message,'error');}
 finally{archiveDeleting=false;collectiveEl('collective-delete-current').disabled=!archiveSelection;await refreshDeliberations();renderDeliberations();}
}
async function openDeliberation(id){
 const dialog=collectiveEl('collective-archive-dialog'),body=collectiveEl('collective-archive-body');archiveSelection=null;collectiveEl('collective-delete-current').disabled=true;
 collectiveEl('collective-archive-title').textContent='Saved discussion';collectiveEl('collective-archive-meta').textContent='Loading…';body.replaceChildren();
 if(!dialog.open)dialog.showModal();const token=++openDeliberation.token;
 try{const d=await collectiveJSON('/api/deliberations/'+encodeURIComponent(id),{cache:'no-store'});if(token!==openDeliberation.token||!dialog.open)return;archiveSelection=d;collectiveEl('collective-delete-current').disabled=archiveDeleting;collectiveEl('collective-archive-title').textContent=d.title||'Discussion';collectiveEl('collective-archive-meta').textContent=archiveStatus(d.status)+' · '+d.participants.length+' participants · '+d.turns.length+' recorded contributions';
  body.append(collectiveText('h3','Objective','collective-archive-label'),collectiveText('p',d.objective,'collective-archive-objective'));
  if(d.reason)body.append(collectiveText('p',d.reason,'collective-archive-reason'));
  for(const t of d.turns){const article=document.createElement('article');article.className='collective-archived-turn';article.append(collectiveText('h3',t.speaker));const content=document.createElement('div');content.className='markdown-body';content.innerHTML=eleMarkdown(t.content);article.append(content);body.append(article);}
  if(!d.turns.length)body.append(collectiveText('p','No completed contributions have been recorded.','collective-empty'));
 }catch(e){if(token!==openDeliberation.token)return;collectiveEl('collective-archive-meta').textContent='';body.replaceChildren(collectiveText('p',e.message,'collective-empty'));}
}
openDeliberation.token=0;
function downloadDeliberation(text,name){const url=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));const link=document.createElement('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function exportArchivedDiscussion(){if(!archiveSelection)return;const d=archiveSelection;downloadDeliberation('# ELE — Deliberation\n\n## Objective\n'+d.objective+'\n\nStatus: '+archiveStatus(d.status)+'\n\n'+d.turns.map(t=>'## '+t.speaker+'\n\n'+t.content).join('\n\n')+'\n','ELE-'+d.id+'.md');}
function exportLiveDiscussion(){const turns=[...document.querySelectorAll('#output .thought')].map(el=>{const name=el.querySelector('.agent-name')?.textContent||'ELE';const content=el.querySelector('.thought-content')?.innerText||el.innerText;return '## '+name+'\n\n'+content;});downloadDeliberation('# ELE — Visible discussion\n\n'+turns.join('\n\n')+'\n','ELE-live-discussion.md');}
// Voice library is a shared service, no standalone chat state required.
async function loadVoiceLibrary(preferred){
 const select=collectiveEl('voice-library-select');if(!select)return;
 try{const data=await collectiveJSON('/api/tts/voices');const current=preferred||select.value;select.replaceChildren();for(const voice of data.voices){const opt=new Option(voice.name+(voice.custom?' · Custom':''),voice.id);opt.dataset.custom=String(!!voice.custom);select.add(opt);}if([...select.options].some(o=>o.value===current))select.value=current;updateVoiceLibraryControls();}catch(e){collectiveEl('voice-library-feedback').textContent=e.message;}
}
function updateVoiceLibraryControls(){const s=collectiveEl('voice-library-select');collectiveEl('voice-library-rename').disabled=s.selectedOptions[0]?.dataset.custom!=='true';collectiveEl('voice-library-delete').disabled=s.selectedOptions[0]?.dataset.custom!=='true';}
function previewLibraryVoice(){if(collaborationActive)return showToast('Voice previews are available between discussions.','warning');const id=collectiveEl('voice-library-select').value;if(id){effects.unlock();speech.queueText('Hello. This is my voice for the ELE collaboration.',id,'preview',true);}}
async function importLibraryVoice(){const input=collectiveEl('voice-library-file'),file=input.files[0];if(!file)return;const feedback=collectiveEl('voice-library-feedback');if(file.size>64*1024*1024){feedback.textContent='Voice file too large (64 MiB maximum).';input.value='';return;}feedback.textContent='Importing…';const body=new FormData();body.append('voice',file);try{const response=await fetch('/api/tts/voices',{method:'POST',body});const result=await response.json().catch(()=>({}));if(!response.ok)throw Error(result.error||(response.status===413?'Voice file too large (64 MiB maximum).':'Voice import failed (HTTP '+response.status+').'));if(!result.id)throw Error('Invalid voice import response.');await loadVoiceLibrary(result.id);await refreshCollaborationVoices();feedback.textContent='Voice imported. Assign it to a participant in Voices.';}catch(e){feedback.textContent=e.message;}finally{input.value='';}}
async function renameLibraryVoice(){const s=collectiveEl('voice-library-select'),id=s.value;if(s.selectedOptions[0]?.dataset.custom!=='true')return;const name=prompt('Name this voice',s.selectedOptions[0].textContent.replace(/ · Custom$/,''));if(!name?.trim())return;try{await collectiveJSON('/api/tts/voices/'+encodeURIComponent(id)+'/name',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:name.trim()})});await loadVoiceLibrary(id);await refreshCollaborationVoices();collectiveEl('voice-library-feedback').textContent='Voice renamed.';}catch(e){collectiveEl('voice-library-feedback').textContent=e.message;}}
async function deleteLibraryVoice(){
 const s=collectiveEl('voice-library-select'),id=s.value,feedback=collectiveEl('voice-library-feedback');
 if(s.selectedOptions[0]?.dataset.custom!=='true')return;
 if(collaborationActive){feedback.textContent='Finish or stop the discussion before deleting voices.';return;}
 if(!confirm('Delete '+s.selectedOptions[0].textContent.replace(/ · Custom$/,'')+' permanently? Models assigned this voice will use a built-in voice instead.'))return;
 const button=collectiveEl('voice-library-delete');button.disabled=true;
 try{await collectiveJSON('/api/tts/voices/'+encodeURIComponent(id),{method:'DELETE'});await loadVoiceLibrary();await refreshCollaborationVoices();feedback.textContent='Voice deleted.';}
 catch(e){feedback.textContent=e.message;}finally{updateVoiceLibraryControls();}
}
async function loadDebugStatus(){const el=collectiveEl('collective-debug-status');if(!el)return;try{const d=await collectiveJSON('/api/debug/status');el.textContent=d.debug_mode?'Enabled':'Disabled';}catch(e){el.textContent=e.message;}}
async function toggleCollectiveDebug(){try{await collectiveJSON('/api/debug/toggle',{method:'POST'});loadDebugStatus();}catch(e){showToast(e.message,'error');}}
// Research is initiated and reviewed by the human, then travels through the existing guidance path.
function openResearchDialog(){const d=collectiveEl('collective-research-dialog');d.showModal();collectiveEl('collective-research-query').focus();}
async function runCollectiveResearch(event){event.preventDefault();const query=collectiveEl('collective-research-query').value.trim();if(!query)return;const req=++researchRequest;researchResult='';collectiveEl('collective-add-evidence').disabled=true;collectiveEl('collective-research-submit').disabled=true;collectiveEl('collective-research-results').textContent='';collectiveEl('collective-research-status').textContent='Searching…';try{const d=await collectiveJSON('/api/collaboration/research',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query})});if(req!==researchRequest)return;researchResult=d.evidence;collectiveEl('collective-research-results').textContent=researchResult;collectiveEl('collective-research-status').textContent='Review the returned sources.';collectiveEl('collective-add-evidence').disabled=!researchResult;}catch(e){if(req===researchRequest)collectiveEl('collective-research-status').textContent=e.message;}finally{if(req===researchRequest)collectiveEl('collective-research-submit').disabled=false;}}
function addResearchEvidence(){if(!researchResult)return;const input=collectiveEl('problem');input.value+=(input.value?'\n\n':'')+'Research evidence (external, review critically):\n'+researchResult;collectiveEl('collective-research-dialog').close();input.focus();}
document.addEventListener('DOMContentLoaded',()=>{window.eleWelcomeMarkup=collectiveEl('output').innerHTML;refreshDeliberations();collectiveEl('collective-research-form').addEventListener('submit',runCollectiveResearch);refreshCollectiveParticipants();});
