'use strict';
const h = React.createElement;
function Inbox() {
  const [data, setData] = React.useState(null);
  const [query, search] = React.useState('');
  const [ticket, choose] = React.useState(null);
  const [note, edit] = React.useState('');
  const [state, move] = React.useState('Open');
  const [busy, lock] = React.useState(false);
  React.useEffect(() => { request('data').then(setData); }, []);
  if (!data) return h('p', null, 'Loading inbox');
  const matches = data.items.filter(item =>
    (item.id + ' ' + item.title).toLowerCase().includes(query.trim().toLowerCase()));
  async function save(event) {
    event.preventDefault();
    lock(true);
    await submit({ id: ticket.id, note, state, revision: ticket.revision });
  }
  return h('div', null,
    h('h1', { id: 'ready' }, data.items.length + ' open tickets'),
    h('label', null, 'Search ', h('input', { id: 'q', type: 'text', value: query,
      onChange: event => search(event.target.value) })),
    h('output', { id: 'matches' }, matches.length + ' results'),
    h('div', { className: 'scroll' }, matches.map(item => h('article', { key: item.id },
      h('button', { id: 'open-' + item.id, onClick: () => choose(item) }, item.id),
      h('strong', null, item.title), h('small', null, ' / ' + item.team)))),
    ticket && h('form', { onSubmit: save },
      h('h2', { id: 'chosen' }, ticket.id + ' / ' + ticket.team),
      h('label', null, 'Note ', h('input', { id: 'note', value: note,
        onChange: event => edit(event.target.value) })),
      h('button', { id: 'close', type: 'button', onClick: () => move('Resolved') }, 'Resolve'),
      h('button', { id: 'save', type: 'submit', disabled: busy || !note.trim() || state !== 'Resolved' },
        'Save ticket'),
      h('p', { id: 'summary' }, ticket.id + ' / ' + state + ' / ' + note)));
}
ReactDOM.createRoot(root).render(h(Inbox));
