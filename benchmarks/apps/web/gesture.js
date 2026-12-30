'use strict';
const kind = get('job').textContent;
root.innerHTML = '<div id="host"></div><output id="result">Waiting</output>';
const host = get('host');
const finish = value => text('result', value);
if (kind === 'shadow') {
  host.attachShadow({mode: 'open'}).innerHTML = '<button id="pick">Choose</button>';
  host.shadowRoot.querySelector('#pick').onclick = () => finish('Chosen');
} else if (kind === 'frame') {
  window.addEventListener('message', event => {
    if (event.origin !== location.origin || event.source !== get('child').contentWindow) return;
    if (event.data === 'chosen') finish('Chosen');
    if (event.data === 'loaded') text('ready', 'Ready');
  });
  host.innerHTML = '<iframe id="child" src="child"></iframe>';
} else if (kind === 'file') {
  host.innerHTML = '<input type="file" id="pick">';
  get('pick').onchange = async event => {
    const file = event.target.files[0];
    if (file.name === 'schedule.js' && await file.text() === await (await fetch('schedule.js')).text()) finish('Chosen');
  };
} else if (kind === 'picker') {
  host.innerHTML = '<select id="pick"><option>Choose</option><option>Chosen</option></select>';
  get('pick').onchange = event => finish(event.target.value);
} else if (kind === 'tab') {
  window.addEventListener('message', event => {
    if (event.origin === location.origin && event.data === 'chosen') finish('Chosen');
  });
  host.innerHTML = '<a href="popup" id="pick" rel="opener" target="_blank">Open details</a>';
}
if (kind !== 'frame') text('ready', 'Ready');
