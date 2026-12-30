'use strict';
async function editor() {
  const data = await request('data');
  root.innerHTML = '<h1 id="ready"></h1><button id="insert">Insert decision</button>' +
    '<button id="undo">Undo</button><button id="redo">Redo</button><button id="publish">Publish</button>' +
    '<section id="editor"></section><output id="summary"></output>';
  const doc = CodeMirror(get('editor'), { value: data.draft, lineNumbers: true, lineWrapping: true });
  const summary = () => text('summary', doc.lineCount() + ' lines / ' + doc.getLine(doc.lastLine()));
  doc.on('change', summary);
  get('insert').onclick = () => doc.replaceRange('\n' + data.decision, { line: doc.lastLine(), ch: doc.getLine(doc.lastLine()).length });
  get('undo').onclick = () => doc.undo();
  get('redo').onclick = () => doc.redo();
  get('publish').onclick = async event => {
    event.target.disabled = true;
    await submit({ id: data.id, content: doc.getValue(), revision: data.revision });
  };
  summary();
  text('ready', 'Edit ' + data.id);
}
editor();
