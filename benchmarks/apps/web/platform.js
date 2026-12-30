'use strict';
const names = ['module', 'import', 'storage', 'db', 'worker', 'canvas', 'frame', 'shadow', 'resize', 'form'];
const pending = new Set(names);
function done(key, value) {
  if (!pending.delete(key)) return;
  text(key, value === true ? 'ok' : value?.name || 'failed');
  if (!pending.size) text('finished', 'Finished');
}
function test(key, fn) {
  try { fn(value => done(key, value)); } catch (e) { done(key, e); }
}
for (const key of names) {
  const out = document.createElement('output');
  out.id = key;
  out.textContent = 'pending';
  root.appendChild(out);
}
root.insertAdjacentHTML('beforeend', '<output id="finished"></output>');
window.moduleDone = () => done('module', true);
const script = document.createElement('script');
script.type = 'module';
script.src = 'module.js';
script.onerror = () => done('module', false);
document.head.appendChild(script);
test('import', finish => import('./schedule.js').then(m => finish(m.label({day:'D',time:'T'}) === 'D at T'), finish));
test('storage', finish => {
  const clean = localStorage.getItem('platform') === null && sessionStorage.getItem('platform') === null;
  localStorage.setItem('platform', 'yes');
  sessionStorage.setItem('platform', 'ok');
  finish(clean && localStorage.getItem('platform') === 'yes' && sessionStorage.getItem('platform') === 'ok');
});
test('db', finish => {
  const r = indexedDB.open('tasks', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('list');
  r.onsuccess = () => {
    const db = r.result;
    const tx = db.transaction('list', 'readwrite');
    tx.objectStore('list').put('North', 'zone');
    tx.oncomplete = () => {
      const read = db.transaction('list').objectStore('list').get('zone');
      read.onsuccess = () => { finish(read.result === 'North'); db.close(); };
    };
  };
  r.onerror = () => finish(r.error);
});
test('worker', finish => {
  const worker = new Worker('worker.js');
  worker.onmessage = event => { finish(event.data === 42); worker.terminate(); };
  worker.onerror = () => finish(false);
  worker.postMessage(21);
});
test('canvas', finish => {
  const c = document.createElement('canvas').getContext('2d');
  c.fillStyle = '#125783';
  c.fillRect(0, 0, 10, 10);
  finish(c.getImageData(1, 1, 1, 1).data.join(',') === '18,87,131,255');
});
test('frame', finish => {
  const frame = document.createElement('iframe');
  window.addEventListener('message', event => {
    if (event.origin === location.origin && event.source === frame.contentWindow && event.data === 'loaded') finish(true);
  });
  frame.src = 'child';
  root.appendChild(frame);
});
test('shadow', finish => {
  const host = document.createElement('div');
  root.appendChild(host);
  host.attachShadow({mode:'open'}).innerHTML = '<button>Pick</button>';
  finish(host.shadowRoot.querySelector('button').textContent === 'Pick');
});
test('resize', finish => {
  const observer = new ResizeObserver(entries => {
    if (entries.some(e => e.target === root && e.contentRect.width > 0)) { observer.disconnect(); finish(true); }
  });
  observer.observe(root);
});
test('form', finish => {
  const field = document.createElement('input');
  field.type = 'email';
  field.required = true;
  field.value = 'missing';
  const invalid = !field.checkValidity() && field.validity.typeMismatch;
  field.value = 'contact@example.test';
  finish(invalid && field.checkValidity());
});
setTimeout(() => { for (const key of pending) done(key, { name:'timeout' }); }, 1800);
