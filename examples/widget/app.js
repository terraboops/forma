// The widget's own script, served from a path UNDER the widget document's
// URL. A replay that routes the document by prefix also swallows this file,
// serves it the page's HTML, and the widget dies on "Unexpected token '<'"
// with an empty container - which looks exactly like a handshake that never
// completed.
(function () {
  function ask() { parent.postMessage(JSON.stringify({type: 'getSettings'}), '*'); }

  window.addEventListener('message', function (ev) {
    if (!/^https:\/\/[a-z.]*forms?\.[a-z]+$/.test(ev.origin)) return;
    var data = ev.data;
    try { data = typeof data === 'string' ? JSON.parse(data) : data; } catch (e) { return; }
    if (!data || data.type !== 'settings' || document.getElementById('project')) return;

    var box = document.getElementById('inputsContainer');
    var label = document.createElement('label');
    label.setAttribute('for', 'project');
    label.textContent = data.label;
    var input = document.createElement('input');
    input.id = 'project';
    input.name = data.name;
    // Report the value to the page that embeds us, which keeps it in a
    // hidden mirror input and validates the step against THAT, not against
    // anything inside this frame.
    input.addEventListener('input', function () {
      parent.postMessage(JSON.stringify({type: 'value', value: input.value}), ev.origin);
    });
    box.appendChild(label);
    box.appendChild(input);
  });

  ask();
  setTimeout(ask, 250);
})();

// A repeating list, the way builder widgets ship one: the first row exists,
// later rows appear only when something presses "add".
window.addEventListener('message', function (ev) {
  if (!/^https:\/\/[a-z.]*forms?\.[a-z]+$/.test(ev.origin)) return;
  var data = ev.data;
  try { data = typeof data === 'string' ? JSON.parse(data) : data; } catch (e) { return; }
  if (!data || data.type !== 'settings' || document.getElementById('addRow')) return;

  var rows = document.createElement('div');
  rows.id = 'rows';
  var add = document.createElement('button');
  add.id = 'addRow';
  add.type = 'button';
  add.className = 'add';
  add.textContent = '+ Add another community';

  function report() {
    var out = [].map.call(rows.querySelectorAll('.row'), function (r) {
      var f = r.querySelectorAll('input');
      return {community: f[0].value, clients: f[1].value};
    }).filter(function (r) { return r.community || r.clients; });
    parent.postMessage(JSON.stringify({type: 'rows', value: JSON.stringify(out)}), ev.origin);
  }
  function addRow() {
    var row = document.createElement('div');
    row.className = 'row';
    ['community', 'clients'].forEach(function (name) {
      var i = document.createElement('input');
      i.name = 'input';              // every row shares the name, as they do
      i.setAttribute('data-col', name);
      i.addEventListener('input', report);
      row.appendChild(i);
    });
    rows.appendChild(row);
  }
  add.addEventListener('click', addRow);
  document.body.appendChild(rows);
  document.body.appendChild(add);
  addRow();
});
