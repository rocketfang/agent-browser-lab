// A single React root serves a queue. Each customer has a separate backend key.
// Reuse the original application, mount a fresh keyed editor, and issue no page navigation.
const queue = JSON.parse(document.getElementById('queue').textContent);
const ui = ReactDOM.createRoot(root);
const load = request;
let index = 0;
request = (resource, data) => load('/' + queue[index].key + '/' + resource, data);
function showJob() {
  text('job', queue[index].job);
  text('receipt', '');
  text('saved', '');
  ui.render(h(Inbox, {key: queue[index].key}));
}
const next = document.createElement('button');
next.textContent = 'Next ticket';
next.id = 'next';
next.onclick = () => { index++; showJob(); };
document.querySelector('header').appendChild(next);
showJob();
