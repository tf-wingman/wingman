const $ = id => document.getElementById(id);
const uuid = () => crypto.randomUUID?.() ?? [...crypto.getRandomValues(new Uint8Array(16))].map(n => n.toString(16).padStart(2, '0')).join('');
let conversation = new URL(location.href).searchParams.get('conversation') || localStorage.getItem('wingman-conversation') || uuid();
let pending = null;
let busy = false;
let events = [];

function remember() {
  localStorage.setItem('wingman-conversation', conversation);
  const url = new URL(location.href);
  url.searchParams.set('conversation', conversation);
  history.replaceState(null, '', url);
}
remember();

async function api(path, options = {}) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  const value = await response.json();
  if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : 'The request could not be completed.');
  return value;
}

function render() {
  $('messages').replaceChildren();
  if (!events.length) {
    const empty = document.createElement('div');
    empty.className = 'empty';
    const title = document.createElement('h1'); title.textContent = 'A place to get things moving.';
    const subtitle = document.createElement('p'); subtitle.textContent = 'Talk to Butler about an idea, a project, or what comes next.';
    empty.append(title, subtitle); $('messages').append(empty);
  }
  for (const event of events) {
    const article = document.createElement('article');
    article.className = `message ${event.role}${event.error ? ' error' : ''}`;
    const actor = document.createElement('div'); actor.className = 'actor'; actor.textContent = event.role === 'user' ? 'You' : event.actor;
    const text = document.createElement('div'); text.className = 'text'; text.textContent = event.text;
    article.append(actor, text); $('messages').append(article);
  }
}

async function loadHistory() {
  const value = await api(`/api/chat/${encodeURIComponent(conversation)}`);
  events = value.events; render();
}

$('chat-form').addEventListener('submit', async event => {
  event.preventDefault();
  const text = $('message').value.trim();
  if (!text || busy) return;
  pending = pending?.text === text ? pending : {request_id: uuid(), conversation_id: conversation, text};
  busy = true; $('send').disabled = true; $('new-chat').disabled = true;
  $('feedback').textContent = 'Butler is working…';
  try {
    const value = await api('/api/chat', {method: 'POST', body: JSON.stringify(pending)});
    events = value.events; render(); $('message').value = ''; pending = null;
    $('feedback').textContent = value.reply.error ? 'Butler reported a problem. You can send a follow-up.' : 'Messages go to the cluster’s elected leader.';
    $('chat-form').scrollIntoView({block: 'end', behavior: 'smooth'});
  } catch (error) {
    $('feedback').textContent = `${error.message} Your message is kept here so you can retry.`;
    await loadHistory().catch(() => {});
  } finally {
    busy = false; $('send').disabled = false; $('new-chat').disabled = false; $('message').focus();
  }
});

$('message').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault(); $('chat-form').requestSubmit();
  }
});

$('new-chat').addEventListener('click', () => {
  conversation = uuid(); pending = null; events = []; remember(); render(); $('message').focus();
});

async function health() {
  try {
    const state = await api('/health');
    $('connection').textContent = `${state.node_id} · ${state.leader_id ? `Leader: ${state.leader_id}` : 'Electing a leader…'} · ${state.members.length} node${state.members.length === 1 ? '' : 's'}${state.tasks_online ? '' : ' · Task service unavailable'}`;
    $('nodes').replaceChildren();
    for (const node of state.nodes) {
      const row = document.createElement('div'); row.className = 'node';
      const memory = node.specs.memory_bytes ? `${Math.round(node.specs.memory_bytes / 2 ** 30)} GB RAM` : 'RAM unknown';
      row.textContent = `${node.node_id} · ${node.specs.os} ${node.specs.architecture} · ${node.specs.cpu_count} CPUs · ${memory} · ${node.capacity} task slots`;
      $('nodes').append(row);
    }
  } catch { $('connection').textContent = 'Connection lost. Reconnecting…'; }
}

async function settings() {
  const value = await api('/api/settings');
  const form = $('settings-form');
  $('node-identity').textContent = `Node ${value.node_id} · Agent host ${value.host_name}`;
  for (const name of ['network_id', 'advertise_url', 'task_url', 'capacity']) form.elements[name].value = value[name];
  form.elements.peers.value = value.peers.join('\n');
}

$('settings-form').addEventListener('submit', async event => {
  event.preventDefault();
  const fields = new FormData(event.currentTarget);
  const value = Object.fromEntries(fields);
  value.peers = value.peers.split(/\s+/).filter(Boolean); value.capacity = Number(value.capacity);
  try {
    await api('/api/settings', {method: 'PUT', body: JSON.stringify(value)});
    $('settings-feedback').textContent = 'Saved. The node is joining this network.'; await health();
  } catch (error) { $('settings-feedback').textContent = error.message; }
});

await Promise.all([loadHistory().catch(error => {$('feedback').textContent = error.message;}), settings().catch(() => {}), health()]);
setInterval(health, 3000);
setInterval(() => {if (!busy) loadHistory().catch(() => {});}, 5000);
