'use strict';
async function warehouse() {
  const data = await request('data');
  root.innerHTML = '<h1 id="ready"></h1><button id="sort">Sort by count</button>' +
    '<span id="order">SKU order</span><div class="scroll"><table><thead><tr><th>SKU</th><th>Bin</th>' +
    '<th>On hand</th><th>Action</th></tr></thead><tbody id="body"></tbody></table></div>' +
    '<form id="form" hidden><h2 id="chosen"></h2><label>New count <input id="count" inputmode="numeric"></label>' +
    '<button id="save" type="submit">Confirm count</button><output id="summary"></output></form>';
  const render = () => {
    get('body').innerHTML = data.items.map(row => '<tr><td>' + row.id + '</td><td>' + row.bin +
      '</td><td>' + row.units + '</td><td><button id="edit-' + row.id + '">Adjust</button></td></tr>').join('');
  };
  render();
  let selected;
  get('sort').onclick = () => {
    data.items.sort((a, b) => b.units - a.units);
    render();
    text('order', 'High to low');
  };
  get('body').onclick = event => {
    if (event.target.tagName !== 'BUTTON') return;
    selected = data.items.find(item => 'edit-' + item.id === event.target.id);
    get('form').hidden = false;
    get('count').value = String(selected.units);
    text('chosen', selected.id + ' / ' + selected.bin);
  };
  get('count').oninput = event => text('summary', selected.id + ' / ' + event.target.value + ' in stock');
  get('form').onsubmit = async event => {
    event.preventDefault();
    get('save').disabled = true;
    await submit({ id: selected.id, bin: selected.bin, units: Number(get('count').value), previous: selected.units });
  };
  text('ready', data.items.length + ' warehouse records');
}
warehouse();
