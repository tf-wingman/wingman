const $=s=>document.querySelector(s);
const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const time=v=>v?new Date(v*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}):'—';
const status=v=>`<span class="status ${escape(v)}">${escape(v?.replaceAll('_',' '))}</span>`;
let state=null,health=null,maintenance=null,view='projects',filter='',room='Room1',lastRender='';
const meta={projects:['Projects','Product work, from discovery to verified delivery.'],tickets:['Tickets','Dependencies, ownership, and evidence for every piece of work.'],rooms:['Communication','Decisions and handoffs across the organization.'],agents:['Agents','Independent Codex conversations with durable inboxes.'],questions:['Questions','Human decisions that shape the work.'],documents:['Directives','Product knowledge, technical contracts, and measured evidence.'],maintenance:['Maintenance','Wingman changes, independent review, and publication.']};
function empty(title,body){return `<div class="empty"><h2>${title}</h2><p>${body}</p></div>`}
function table(headers,body){return `<div class="table-wrap"><table><thead><tr>${headers.map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`}
const scoped=rows=>rows.filter(x=>!filter||x.project_id===filter);
function render(){
 if(!state)return;
 $('#title').textContent=meta[view][0];$('#subtitle').textContent=meta[view][1];
 $('#nav').querySelectorAll('button').forEach(b=>b.classList.toggle('selected',b.dataset.view===view));
 $('#project-count').textContent=state.projects.length;$('#ticket-count').textContent=state.tickets.length;
 const select=$('#project-filter');const opts='<option value="">All projects</option>'+state.projects.map(p=>`<option value="${escape(p.id)}">${escape(p.name)}</option>`).join('');
 if(select.innerHTML!==opts)select.innerHTML=opts;select.value=filter;
 $('.filter-label').hidden=view==='maintenance';
 $('#root-path').textContent=state.root;
 $('#telegram-channel').textContent=health?.bot?'Human direction via @'+health.bot:'Human direction via Telegram';
 const good=health?.codex_online&&health?.telegram_online&&!health?.telegram_error;
 $('#health-dot').classList.toggle('bad',!good);$('#service-state').textContent=good?'Organization online':'Attention needed';
 const hostEntries=Object.entries(health?.hosts||{});
 const retry=h=>h.reconnecting?'connecting':h.next_retry_at?`retry in ${Math.max(0,Math.ceil(h.next_retry_at-Date.now()/1000))}s`:'offline';
 const offline=hostEntries.filter(([id,h])=>id!=='mac'&&!h.online).map(([id,h])=>`${id}: ${h.error||'offline'}; ${retry(h)}; assigned work stays queued`);
 $('#health-banner').textContent=[health?.codex_error,health?.telegram_error,...offline].filter(Boolean).join(' · ');
 const hostEl=$('#hosts'); if(hostEl)hostEl.innerHTML=hostEntries.map(([id,h])=>`<span><i class="dot ${h.online?'':'bad'}"></i>${escape(id)} · ${h.online?'ready':retry(h)} · ${h.capacity} slots</span>`).join('')+`<span>New projects → ${escape(health?.default_project_host||'mac')}</span>`;
 $('#updated').textContent='Synced '+new Date().toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit',second:'2-digit'});
 let html='';
 if(view==='projects'){
  const projects=state.projects.filter(p=>!filter||p.id===filter),tickets=scoped(state.tickets);
  html=`<div class="stats"><div class="stat"><strong>${projects.length}</strong><span>Projects</span></div><div class="stat"><strong>${tickets.filter(t=>t.status==='done').length}<span style="display:inline;font-size:16px;color:var(--muted)"> / ${tickets.length}</span></strong><span>Tickets accepted</span></div><div class="stat"><strong>${state.agents.filter(a=>a.state==='running').length}</strong><span>Active agents</span></div><div class="stat"><strong>${scoped(state.questions).filter(q=>q.status==='open').length}</strong><span>Open questions</span></div></div>`;
  html+=projects.length?table(['PROJECT','PHASE','PROGRESS','LAST UPDATE'],projects.map(p=>{const ts=state.tickets.filter(t=>t.project_id===p.id),done=ts.filter(t=>t.status==='done').length;return `<tr><td><button class="text-button project-name" data-project="${escape(p.id)}">${escape(p.name)}</button><div class="secondary">${escape((p.summary||p.request).slice(0,200))}</div><div class="mono" style="margin-top:10px">${escape(p.id)} · ${escape(p.host_id||'mac')}</div></td><td>${status(p.status)}</td><td><span class="mono">${done} / ${ts.length} accepted</span><div class="progress"><i style="width:${ts.length?done/ts.length*100:0}%"></i></div></td><td class="mono">${time(p.updated)}</td></tr>`}).join('')):empty('Ready for the first project','Send a request to the configured bot from the authorized Telegram account. Butler will route it to ProjectMaster.');
 }else if(view==='maintenance'){
  const board=maintenance||{tasks:[],room:[],revisions:[]};
  html=board.tasks.length?table(['REQUEST','STATE','REVISION','PUBLISHED COMMIT'],board.tasks.map(t=>`<tr><td><button class="text-button" data-maintenance="${escape(t.id)}">${escape(t.brief)}</button><div class="mono">${escape(t.id)}</div></td><td>${status(t.state)}</td><td>${t.revision||'—'}</td><td class="mono">${['published','settings_blocked'].includes(t.state)?escape(t.commit_sha?.slice(0,12)):'—'}</td></tr>`).join('')):empty('No maintenance requests','Ask Butler to change Wingman to start a maintenance task.');
  html+='<h2>Maintenance room</h2>'+board.room.slice(0,30).map(m=>`<article class="message"><div class="message-meta"><strong>${escape(m.author)}</strong><small>${time(m.created)}</small></div><div><span class="tag">${escape(m.task_id)}</span><div class="message-body">${escape(m.body)}</div></div></article>`).join('');
 }else if(view==='tickets'){
  const rows=scoped(state.tickets);html=rows.length?table(['TICKET','STATUS','ASSIGNEE','DEPENDENCIES'],rows.map(t=>`<tr><td><span class="tag">${escape(t.project_id)} · ${escape(t.key)}</span><br><button class="text-button" data-ticket="${escape(t.id)}">${escape(t.title)}</button></td><td>${status(t.status)}</td><td class="mono">${escape(t.assignee||t.role)}</td><td class="mono">${JSON.parse(t.deps).length} prerequisites</td></tr>`).join('')):empty('No tickets yet','TechMaster creates tickets after product discovery establishes the scope.');
 }else if(view==='rooms'){
  html=`<div class="room-tabs"><button data-room="Room1" class="${room==='Room1'?'active':''}">Room 1 · Coordination</button><button data-room="Room2" class="${room==='Room2'?'active':''}">Room 2 · Delivery</button></div>`;
  const messages=scoped(state.messages).filter(m=>m.room===room).reverse();
  html+=messages.length?messages.map(m=>`<article class="message"><div class="message-meta"><strong>${escape(m.sender)}</strong><small>${time(m.created)}</small></div><div><span class="tag">${escape(m.project_id||'organization')}${m.target?' → '+escape(m.target):''}</span><div class="message-body">${escape(m.body)}</div></div></article>`).join(''):empty('The room is quiet','Agent decisions and handoffs will appear here as work begins.');
 }else if(view==='agents'){
  const agents=state.agents.filter(a=>!filter||!a.project_id||a.project_id===filter);html=table(['AGENT','STATE','LAST ACTIVITY','LATEST UPDATE'],agents.map(a=>`<tr><td class="agent-id">${escape(a.id)}<div class="secondary" style="margin-top:9px">${escape(a.host_id||'mac')} · ${escape(a.thread_id||'Thread starts with first inbox job')}</div></td><td>${status(a.state)}</td><td class="mono">${time(a.last_activity)}</td><td><button class="text-button secondary" data-agent="${escape(a.id)}">${escape((a.error||a.last_message||'Standing by').slice(0,190))}</button></td></tr>`).join(''));
 }else if(view==='questions'){
  const qs=scoped(state.questions);html=qs.length?[...qs].reverse().map(q=>`<article class="question"><span class="tag">${escape(q.project_id)} · ${escape(q.id)}</span><h3>${status(q.status)}</h3><p class="secondary">${escape(q.context)}</p><pre>${escape(q.body)}</pre>${q.answer?`<h4>Human response</h4><pre>${escape(q.answer)}</pre>`:''}<div class="mono">${escape(q.owner)} · ${time(q.created)}</div></article>`).join(''):empty('No questions pending','ProductMaster records discovery questions here and asks the human through Butler.');
 }else if(view==='documents'){
  const docs=scoped(state.documents);html=docs.length?table(['DOCUMENT','PROJECT','VERSION','UPDATED'],docs.map(d=>`<tr><td><button class="text-button" data-doc="${escape(d.path)}" data-pid="${escape(d.project_id)}">${escape(d.path)}</button></td><td class="mono">${escape(d.project_id)}</td><td class="mono">v${d.version}</td><td class="mono">${time(d.updated)}</td></tr>`).join('')):empty('Directives start with discovery','Each project keeps its scope, specifications, harness, research, and evidence in DIRECTIVES/.');
 }
 if(html!==lastRender){$('#content').innerHTML=html;lastRender=html;}
}
async function refresh(){try{[state,health,maintenance]=await Promise.all([fetch('/api/state').then(r=>r.json()),fetch('/health').then(r=>r.json()),fetch('/api/maintenance').then(r=>r.json())]);render()}catch(e){$('#health-banner').textContent='Workspace connection lost. Retrying automatically.';$('#service-state').textContent='Offline';$('#health-dot').classList.add('bad')}}
function showDetail(kind,html){$('#detail-kind').textContent=kind;$('#detail').innerHTML=html;$('#inspector').showModal()}
$('#nav').addEventListener('click',e=>{const b=e.target.closest('[data-view]');if(b){view=b.dataset.view;lastRender='';$('#content').classList.remove('view-enter');render();requestAnimationFrame(()=>$('#content').classList.add('view-enter'))}});
$('#project-filter').addEventListener('change',e=>{filter=e.target.value;render()});$('#refresh').onclick=refresh;
$('#close-detail').onclick=()=>$('#inspector').close();$('#inspector').addEventListener('click',e=>{if(e.target===$('#inspector'))$('#inspector').close()});
$('#content').addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b)return;
 try{
  if(b.dataset.project){filter=b.dataset.project;view='tickets';render()}
  if(b.dataset.maintenance){
   const board=await fetch('/api/maintenance?'+new URLSearchParams({task_id:b.dataset.maintenance})).then(r=>r.json());
   const task=board.tasks[0];if(!task)throw Error('Missing maintenance task');
   showDetail(task.id,`<h2>${escape(task.brief)}</h2>${status(task.state)}<h3>Human request</h3><pre>${escape(task.request)}</pre>${task.error?`<h3>Blocker</h3><pre>${escape(task.error)}</pre>`:''}<h3>Revisions</h3>${board.revisions.map(r=>`<div class="comment"><strong>Revision ${r.number} · ${escape(r.decision||'awaiting review')}</strong><pre>${escape(r.summary)}${r.evidence?'\n'+escape(r.evidence):''}</pre></div>`).join('')}`);
  }
  if(b.dataset.room){room=b.dataset.room;render()}
  if(b.dataset.ticket){const t=await fetch('/api/tickets/'+encodeURIComponent(b.dataset.ticket)).then(r=>r.json());showDetail(t.project_id+' / '+t.key,`<h2>${escape(t.title)}</h2>${status(t.status)}<h3>Description</h3><pre>${escape(t.description)}</pre><h3>Acceptance</h3><pre>${escape(t.acceptance)}</pre><h3>Ownership</h3><pre>${escape(t.assignee||t.role)}\n${escape(JSON.parse(t.paths).join('\n'))}</pre><h3>Evidence</h3><pre>${escape(t.evidence||'Awaiting evidence')}</pre><h3>Comments</h3>${t.comments.map(c=>`<div class="comment"><span class="mono">${escape(c.author)} · ${time(c.created)}</span><p>${escape(c.body)}</p></div>`).join('')}`)}
  if(b.dataset.doc){const d=await fetch('/api/document?'+new URLSearchParams({project_id:b.dataset.pid,path:b.dataset.doc})).then(r=>r.json());showDetail(d.project_id+' · v'+d.version,`<h2>${escape(d.path)}</h2><pre>${escape(d.content)}</pre>`)}
  if(b.dataset.agent){const a=state.agents.find(a=>a.id===b.dataset.agent);const jobs=state.jobs.filter(j=>j.agent_id===a.id);showDetail('Agent',`<h2>${escape(a.id)}</h2>${status(a.state)}<h3>Latest message</h3><pre>${escape(a.error||a.last_message||'Standing by')}</pre><h3>Recent inbox jobs</h3>${jobs.map(j=>`<div class="comment">${status(j.state)} <span class="mono">${escape(j.kind)} · ${time(j.created)}</span><pre>${escape(j.error||j.id)}</pre></div>`).join('')}`)}
 }catch(e){showDetail('Error','<p>Could not load details. Refresh and try again.</p>')}
});
await refresh();setInterval(refresh,4000);
