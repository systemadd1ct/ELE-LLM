/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Sanitize model-generated markup using an explicit element and attribute allowlist.
function eleMarkdown(text){
 const raw=String(text??'');
 const template=document.createElement('template');
 if(typeof marked!=='undefined')template.innerHTML=marked.parse(raw);else{const p=document.createElement('p');p.textContent=raw;return p.outerHTML;}
 const allowed=new Set('P BR H1 H2 H3 H4 H5 H6 UL OL LI BLOCKQUOTE PRE CODE STRONG EM B I DEL S HR TABLE THEAD TBODY TR TH TD A SPAN DIV'.split(' '));
 function clean(parent){for(const node of [...parent.childNodes]){if(node.nodeType===8){node.remove();continue;}if(node.nodeType!==1)continue;if(!allowed.has(node.tagName)){node.replaceWith(document.createTextNode(node.textContent||''));continue;}const href=node.getAttribute('href');for(const attr of [...node.attributes])node.removeAttribute(attr.name);if(node.tagName==='A'&&href){try{const u=new URL(href);if(['http:','https:','mailto:'].includes(u.protocol)){node.href=u.href;node.rel='noopener noreferrer';node.target='_blank';}}catch(e){}}clean(node);}}
 clean(template.content);return template.innerHTML;
}
