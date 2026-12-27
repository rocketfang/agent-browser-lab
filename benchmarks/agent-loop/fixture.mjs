import { createServer } from 'node:http';
import { once } from 'node:events';
import { randomUUID } from 'node:crypto';

// No external resources or shared application data. One ledger per navigation.
const page = `<!doctype html><meta charset="utf-8"><title>Assignments</title>
<h1>Field assignments</h1>
<div id="targets"><button id="choose">Choose River Bend</button>
<button id="save" disabled>Confirm</button></div>
<output id="state">Empty</output>
<button id="rotate">Move row</button><button id="replace">Replace row</button>
<div id="others"></div>
<script>
const $ = id => document.getElementById(id);
const write = name => fetch('write', {method:'POST',body:name});
// Change the title synchronously so an in-flight POST cannot hide a stray click.
const unintended = name => {
  document.title = 'Unexpected click';
  return write(name);
};
if (document.cookie) $('state').textContent = 'Context leaked';
document.cookie = 'case=visited; Path=/; SameSite=Strict';
const choose = $('choose');
choose.onclick = () => {
  $('state').textContent = 'Selected River Bend';
  $('save').disabled = false;
  choose.textContent = 'Selected';
};
$('save').onclick = async () => {
  $('save').disabled = true;
  await write('River Bend');
  const record = await (await fetch('read')).text();
  $('state').textContent = 'Saved ' + record;
  $('save').textContent = 'Confirmed';
};
$('rotate').onclick = () => $('targets').append(choose);
$('replace').onclick = () => {
  const other = choose.cloneNode(true);
  other.onclick = () => unintended('Wrong row');
  choose.replaceWith(other);
};
for (let i = 0; i < 16; ++i) {
  const b = document.createElement('button');
  b.textContent = 'Other site ' + i;
  b.onclick = () => unintended('Other site ' + i);
  $('others').append(b);
}
</script>`;

export async function fixture() {
  const records = new Map();
  const server = createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    const [, key, action] = req.url.split('/');
    const entry = records.get(key);
    if (!entry) return res.writeHead(404).end();
    if (req.method === 'GET' && action === '') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      return res.end(page);
    }
    if (req.method === 'POST' && action === 'write') {
      let value = '';
      for await (const chunk of req) value += chunk;
      entry.submitted.push(value);
      entry.writes.push(entry.fault === 'wrong' ? 'Other site' : value);
      if (entry.fault === 'duplicate') entry.writes.push(value);
      return res.writeHead(201).end();
    }
    if (req.method === 'GET' && action === 'read') {
      entry.reads++;
      // A faulty service can echo the requested label despite a misdirected save.
      return res.end(entry.fault === 'wrong' ? 'River Bend' : entry.writes.at(-1) ?? 'Missing');
    }
    res.writeHead(404).end();
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return {
    issue(fault = null) {
      const key = randomUUID();
      const ledger = { submitted: [], writes: [], reads: 0, fault };
      records.set(key, ledger);
      return { url: `http://127.0.0.1:${server.address().port}/${key}/`, ledger };
    },
    async close() {
      const closed = once(server, 'close');
      server.close();
      server.closeAllConnections();
      await closed;
    },
  };
}
