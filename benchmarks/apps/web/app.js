'use strict';
const get = id => document.getElementById(id);
const text = (id, value) => { get(id).textContent = value; };
const root = get('app');
const message = error => {
  const hint = String(error?.message || error || 'Unknown error').replace(/https?:\/\/[^ ]+/g, '[url]');
  text('problem', hint.slice(0, 145));
};
window.addEventListener('error', event => message(event.error || event.message));
window.addEventListener('unhandledrejection', event => message(event.reason));

async function request(path, data) {
  const options = data === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  };
  const response = await fetch(path, options);
  return response.json();
}

async function submit(record) {
  text('receipt', 'Sending');
  const response = await request('commit', record);
  if (!response.ok) {
    text('receipt', response.reason);
    return;
  }
  const stored = await request('read');
  text('saved', JSON.stringify(stored.value));
  text('receipt', 'Recorded ' + stored.number);
}
