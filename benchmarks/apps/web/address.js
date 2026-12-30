'use strict';
request('data').then(data => {
  root.innerHTML = '<h1 id="ready"></h1><label>Town <input id="town"></label>' +
    '<button id="save">Update address</button><p id="summary"></p>';
  get('town').oninput = event => text('summary', data.id + ' / ' + event.target.value);
  get('save').onclick = async event => {
    event.target.disabled = true;
    await submit({ id: data.id, town: get('town').value });
  };
  text('ready', 'Edit address');
});
