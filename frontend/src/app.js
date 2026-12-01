const $ = id => document.getElementById(id);
const uuid = () => crypto.randomUUID?.() ?? [...crypto.getRandomValues(new Uint8Array(16))].map(n => n.toString(16).padStart(2, '0')).join('');
let conversation = new URL(location.href).searchParams.get('conversation') || localStorage.getItem('wingman-conversation') || uuid();
let agent = new URL(location.href).searchParams.get('agent');
let worker = new URL(location.href).searchParams.get('worker');
let catalog;
let pending = null;
let busy = false;
let events = [];

function remember() {
  localStorage.setItem('wingman-conversation', conversation);
  const url = new URL(location.href);
  url.searchParams.set('conversation', conversation);
  url.searchParams.set('agent', agent);
  if (worker) url.searchParams.set('worker', worker); else url.searchParams.delete('worker');
  history.replaceState(null, '', url);
}


function chatPath() {
  return worker ? `/api/workers/${encodeURIComponent(worker)}/chat` : '/api/chat';
}
function agentLabel() { return worker ? `${agent} Worker` : agent; }

async function api(path, options = {}) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  const value = await response.json();
  if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : 'The request could not be completed.');
  return value;
}

function render() {
  $('messages').replaceChildren();
  $('runtime').disabled = events.length > 0 || Boolean(worker) || busy;
  $('agent-options').disabled = busy || Boolean(worker);
  $('agent-name').textContent = agentLabel();
  $('message-label').textContent = `Message ${agentLabel()}`;
  if (!events.length) {
    const empty = document.createElement('div');
    empty.className = 'empty';
    const title = document.createElement('h1'); title.textContent = 'A place to get things moving.';
    const subtitle = document.createElement('p'); subtitle.textContent = catalog?.agents.find(value => value.id === agent)?.role || 'Talk with your selected agent.';
    empty.append(title, subtitle); $('messages').append(empty);
  }
  for (const event of events) {
    const article = document.createElement('article');
    article.className = `message ${event.role}${event.error ? ' error' : ''}`;
    const actor = document.createElement('div'); actor.className = 'actor'; actor.textContent = event.role === 'user' ? 'Commander' : event.actor;
    const text = document.createElement('div'); text.className = 'text'; text.textContent = event.text;
    article.append(actor, text); $('messages').append(article);
  }
}

async function loadHistory() {
  const value = await api(worker ? `/api/workers/${encodeURIComponent(worker)}` : `${chatPath()}/${encodeURIComponent(conversation)}?agent=${encodeURIComponent(agent)}`);
  if (value.runtime || value.selection?.runtime) $('runtime').value = value.runtime || value.selection.runtime;
  events = value.events; render();
}

$('chat-form').addEventListener('submit', async event => {
  event.preventDefault();
  const text = $('message').value.trim();
  if (!text || busy) return;
  pending = pending?.text === text ? pending : {request_id: uuid(), conversation_id: conversation, agent, text, runtime: events.length || worker ? null : $('runtime').value};
  busy = true; $('send').disabled = true; $('new-chat').disabled = true;
  $('agent').disabled = true; $('runtime').disabled = true;
  $('feedback').textContent = `${agentLabel()} is working…`;
  try {
    const value = await api(chatPath(), {method: 'POST', body: JSON.stringify(pending)});
    events = value.events; render(); $('message').value = ''; pending = null;
    $('feedback').textContent = value.reply.error ? `${agentLabel()} reported a problem. You can send a follow-up.` : 'Conversation saved.';
    $('chat-form').scrollIntoView({block: 'end', behavior: 'smooth'});
  } catch (error) {
    $('feedback').textContent = `${error.message} Your message is kept here so you can retry.`;
    await loadHistory().catch(() => {});
  } finally {
    busy = false; $('agent').disabled = false; render(); $('send').disabled = false; $('new-chat').disabled = false; $('message').focus();
  }
});

$('message').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault(); $('chat-form').requestSubmit();
  }
});

$('new-chat').addEventListener('click', () => {
  conversation = uuid(); worker = null; pending = null; events = []; configure(); remember(); render(); $('message').focus();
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
  const value = {capacity: Number(event.currentTarget.elements.capacity.value)};
  try {
    await api('/api/settings', {method: 'PUT', body: JSON.stringify(value)});
    $('settings-feedback').textContent = 'Capacity saved.'; await health();
  } catch (error) { $('settings-feedback').textContent = error.message; }
});

await loadCatalog();
await Promise.all([loadHistory().catch(error => {$('feedback').textContent = error.message;}), settings().catch(() => {}), health()]);
setInterval(health, 3000);
setInterval(() => {if (!busy) loadHistory().catch(() => {});}, 5000);

$('agent').addEventListener('change', () => {
  agent = $('agent').value; $('new-chat').click();
});
$('find-workers').addEventListener('click', async () => {
  try {
    const value = await api(`/api/workers?query=${encodeURIComponent($('worker-query').value)}`);
    $('worker-list').replaceChildren();
    if (!value.workers.length) $('worker-list').textContent = 'No matching Workers.';
    for (const thread of value.workers) {
      const button = document.createElement('button'); button.textContent = `${thread.title} · ${thread.selection.runtime} · ${thread.id.slice(0, 8)}`;
      button.disabled = busy;
      button.addEventListener('click', async () => {
        if (busy) return;
        worker = thread.id; agent = thread.agent; $('agent').value = agent; pending = null;
        configure(); remember(); await loadHistory();
      });
      $('worker-list').append(button);
    }
  } catch (error) { $('feedback').textContent = error.message; }
});

function configure() {
  const definition = catalog.agents.find(value => value.id === agent);
  if (!definition) throw new Error('Agent is not configured on this node.');
  $('runtime').replaceChildren(...definition.allow.runtimes.map(name => {
    const option = document.createElement('option'); option.value = name; option.textContent = name;
    return option;
  }));
  $('runtime').value = definition.selection.runtime;
  for (const [id, field] of [['capability-options', 'capabilities'], ['memory-options', 'memories']]) {
    $(id).replaceChildren(...definition.allow[field].map(name => {
      const label = document.createElement('label');
      const input = document.createElement('input'); input.type = 'checkbox'; input.name = field;
      input.value = name; input.checked = definition.selection[field].includes(name);
      label.append(input, document.createTextNode(name)); return label;
    }));
  }
}

async function loadCatalog() {
  catalog = await api('/api/agents');
  agent = agent || catalog.lineup.lead;
  $('agent').replaceChildren(...catalog.agents.map(value => {
    const option = document.createElement('option'); option.value = value.id;
    option.textContent = `${value.id} · ${value.role}`; return option;
  }));
  $('agent').value = agent;
  configure(); remember();
}

$('agent-selection').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy || worker) return;
  const data = new FormData(event.currentTarget);
  try {
    const selection = await api(`/api/agents/${encodeURIComponent(agent)}/selection`, {
      method: 'POST', body: JSON.stringify({runtime: $('runtime').value,
        capabilities: data.getAll('capabilities'), memories: data.getAll('memories')})});
    catalog.agents.find(value => value.id === agent).selection = selection;
    $('selection-feedback').textContent = 'Saved for new conversations.';
  } catch (error) { $('selection-feedback').textContent = error.message; }
});
