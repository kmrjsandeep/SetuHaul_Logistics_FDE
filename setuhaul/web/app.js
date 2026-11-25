'use strict';
const $ = id => document.getElementById(id);
let token = '', user = null, thread = null, busy = false, countdown = null;
for (let i = 1; i <= 15; i++) { const id = 'DRV' + String(i).padStart(3, '0'); $('account').append(new Option('Driver ' + id, id)); }
const uid = () => 'web-' + crypto.randomUUID();
const time = value => value ? new Date(value).toLocaleTimeString('en-IN', {timeZone:'Asia/Kolkata', hour:'2-digit', minute:'2-digit'}) : 'ongoing';
function node(tag, text, cls) { const el = document.createElement(tag); if (text != null) el.textContent = text; if (cls) el.className = cls; return el; }
async function api(path, options = {}) {
  const headers = {'Authorization': 'Bearer ' + token, ...options.headers};
  if (options.body) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, {...options, headers});
  if (!response.ok) throw new Error(response.status === 401 ? 'Access token not recognised.' : 'Could not complete that request. Please refresh and try again.');
  return response.json();
}
function error(message = '') { $('error').textContent = message; }
function addMessage(text, mine = false) { $('messages').append(node('div', text, 'message' + (mine ? ' mine' : ''))); $('messages').scrollTop = $('messages').scrollHeight; }
function badge(kind, expires, now) {
  clearInterval(countdown); const el = $('status');
  const labels = {HELD:'Held', PENDING_CONFIRMATION:'Pending warehouse', CONFIRMED:'Confirmed', ESCALATED:'Escalated'};
  if (!labels[kind]) { el.hidden = true; return; }
  el.hidden = false; el.textContent = labels[kind];
  if (kind === 'HELD' && expires && now) {
    const until = Date.now() + Math.max(0, new Date(expires) - new Date(now));
    const tick = () => { const seconds = Math.max(0, Math.ceil((until - Date.now()) / 1000)); el.textContent = seconds ? `Held ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2,'0')}` : 'Hold may have expired — send a message to check'; };
    tick(); countdown = setInterval(tick, 1000);
  }
}
let shown = [];
function showOptions(options, kind) {
  const gone = ['OPTIONS', 'ASK', 'REFUSED', 'ESCALATED', 'INFO'].includes(kind) ? shown.filter(o => !(options || []).some(n => n.option_id === o.option_id)) : [];
  shown = options || [];
  const container = $('options'); container.replaceChildren();
  if (gone.length) container.append(node('p', 'No longer available: ' + gone.map(o => `Dock ${o.dock} at ${time(o.start)}`).join(', ') + '. Nothing was booked for you.', 'notice'));
  for (const option of options || []) {
    const card = node('article', null, 'card'); card.append(node('h3', `Option ${option.n} · Dock ${option.dock}`));
    card.append(node('p', `${time(option.start)} – ${time(option.finish)}`));
    card.append(node('p', `Fits your arrival; unloading should finish about ${time(option.finish)}.` + (option.needs_approval ? ' Warehouse approval required.' : '')));
    const button = node('button', 'Choose this time'); button.type = 'button'; button.onclick = () => send(String(option.n)); card.append(button); container.append(card);
  }
}
async function send(text) {
  if (busy) return; busy = true; error(); $('chat-form').querySelector('button').disabled = true;
  try {
    const id = uid(); const body = {driver_id:user.id, thread_id:thread, message_id:id, text};
    const reply = await api('/v1/driver/messages', {method:'POST', headers:{'Idempotency-Key':id}, body:JSON.stringify(body)});
    thread = reply.thread_id; addMessage(text, true); addMessage(reply.text); showOptions(reply.options, reply.kind);
    if (reply.kind === 'HELD') {
      const state = await api('/v1/driver/threads/' + encodeURIComponent(thread));
      // The service clock is fixed to the snapshot unless configured otherwise.
      const clock = await api('/v1/clock');
      badge('HELD', state.conversation?.hold_expires_at, clock.now);
    } else badge(reply.kind === 'ESCALATED' ? 'ESCALATED' : reply.booking_state);
  } catch (e) { error(e.message); } finally { busy = false; $('chat-form').querySelector('button').disabled = false; }
}
$('login-form').onsubmit = async e => { e.preventDefault(); token = $('token').value.trim(); error(); try { user = await api('/v1/me'); if ((user.kind === 'DRIVER' ? user.id : 'COORDINATOR') !== $('account').value) throw new Error('The access token does not match the selected account.'); $('token').value = ''; $('login').hidden = true; $('workspace').hidden = false; $('who').textContent = user.kind === 'DRIVER' ? `Driver ${user.id}` : `Coordinator · ${user.facility_id}`; $('driver').hidden = user.kind !== 'DRIVER'; $('coordinator').hidden = user.kind !== 'COORDINATOR'; if (user.kind === 'COORDINATOR') await refresh(); } catch (err) { error(err.message); } };
$('logout').onclick = () => { token = ''; user = null; thread = null; shown = []; clearInterval(countdown); $('workspace').hidden = true; $('login').hidden = false; $('messages').replaceChildren(); $('options').replaceChildren(); $('status').hidden = true; error(); };
$('chat-form').onsubmit = e => { e.preventDefault(); const input = $('message'); const text = input.value.trim(); if (text && !busy) { input.value = ''; send(text); } };
$('refresh').onclick = refresh; $('day').onchange = refresh;
async function action(path, body) { const id = uid(); const result = await api(path, {method:'POST', headers:{'Idempotency-Key':id}, body:JSON.stringify(body)}); await refresh(); if (!['CONFIRMED', 'REJECTED'].includes(result.status)) error(result.message || 'The request could not be changed. Please review the latest details.'); }
async function refresh() {
  error(); try {
    const [day, escalations] = await Promise.all([api('/v1/coordinator/day?day=' + encodeURIComponent($('day').value)), api('/v1/escalations')]);
    const pending = $('pending'); pending.replaceChildren(); const requests = day.bookings.filter(x => x.appointment_status === 'PENDING_CONFIRMATION');
    if (!requests.length) pending.append(node('p', 'No requests waiting for approval on this day.'));
    for (const item of requests) {
      const box = node('article', null, 'item'); box.append(node('h3', `${item.shipment_id} · ${item.dock_id.split('-').pop()} · ${time(item.start)}`));
      box.append(node('p', `Waiting for warehouse${item.expires_at ? ' · answer by ' + time(item.expires_at) : ''}${item.reason ? ' · ' + item.reason : ''}`));
      const approve = node('button', 'Approve'); approve.onclick = async () => { try { await action(`/v1/appointments/${encodeURIComponent(item.appointment_id)}/approve`, {}); } catch(e) { error(e.message); } };
      const reject = node('button', 'Reject', 'secondary'); reject.onclick = async () => { const reason = prompt('Why is this request being rejected?'); if (!reason || !reason.trim()) return; try { await action(`/v1/appointments/${encodeURIComponent(item.appointment_id)}/reject`, {reason:reason.trim()}); } catch(e) { error(e.message); } };
      const controls = node('div', null, 'inline'); controls.append(approve, reject); box.append(controls); pending.append(box);
    }
    const queue = $('escalations'); queue.replaceChildren(); const open = escalations.filter(x => x.status === 'OPEN');
    if (!open.length) queue.append(node('p', 'No open escalations.'));
    for (const item of open) { const box = node('article', null, 'item'); box.append(node('h3', `${item.shipment_id || 'Shipment unknown'} · ${item.driver_id}`)); box.append(node('p', item.reason)); const details = node('details'); details.append(node('summary', 'Full hand-off record')); let record; try { record = {...item, handoff: item.handoff_json ? JSON.parse(item.handoff_json) : null}; } catch { record = item; } details.append(node('pre', JSON.stringify(record, null, 2))); box.append(details); queue.append(box); }
    const timeline = $('timeline'); timeline.replaceChildren();
    for (const dock of day.docks) { const row = node('div', null, 'timeline-row'); row.append(node('h3', 'Dock ' + dock.dock_code)); const events = node('div', null, 'timeline-items');
      const entries = [ ...day.bookings.map(x => ({...x, label:x.appointment_status.replaceAll('_',' '), cls:x.appointment_status === 'PENDING_CONFIRMATION' ? 'pending' : ''})), ...day.holds.map(x => ({...x, label:'HELD', cls:'hold'})), ...day.blocked.map(x => ({...x, label:'BLOCKED', cls:'blocked'})), ...day.dock_events.map(x => ({...x, label:x.event_type.replaceAll('_',' '), cls:'blocked'})) ].filter(x => x.dock_id === dock.dock_id).sort((a,b) => a.start.localeCompare(b.start));
      for (const x of entries) events.append(node('div', `${time(x.start)}–${time(x.end)} · ${x.label}${x.shipment_id ? ' · ' + x.shipment_id : ''}${x.reason ? ' · ' + x.reason : ''}`, 'event ' + x.cls));
      if (!entries.length) events.append(node('p', 'No activity recorded.')); row.append(events); timeline.append(row);
    }
  } catch (e) { error(e.message); }
}
