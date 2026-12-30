import { label, plan } from './schedule.js';
const data = await request('data');
const key = 'booking-draft';
const id = sessionStorage.getItem(key);
root.innerHTML = '<h1 id="ready"></h1><div class="cards" id="dates"></div><section id="editor" hidden>' +
  '<h2 id="chosen"></h2><label>Attendee <input id="name"></label>' +
  '<button id="draft">Keep draft</button><button id="book" hidden>Finish booking</button>' +
  '<output id="summary"></output></section>';
let active = null;
function pick(slot, restored) {
  active = slot;
  get('dates').hidden = true;
  get('editor').hidden = false;
  get('draft').hidden = restored;
  get('book').hidden = !restored;
  text('chosen', label(slot));
  if (restored) {
    get('name').value = localStorage.getItem('attendee');
    text('summary', label(slot) + ' / ' + get('name').value);
  }
}
for (const slot of data.items) {
  const el = document.createElement('button');
  el.textContent = label(slot);
  el.id = 'pick-' + slot.id;
  el.onclick = () => pick(slot, false);
  get('dates').appendChild(el);
}
get('draft').onclick = () => {
  sessionStorage.setItem(key, active.id);
  localStorage.setItem('attendee', get('name').value);
  text('summary', 'Draft stored');
};
get('book').onclick = async event => {
  event.target.disabled = true;
  await submit(plan(active, get('name').value));
};
if (id) pick(data.items.find(slot => slot.id === id), true);
text('ready', id ? 'Restored draft' : 'Choose a time');
