// DOM-double regression for the live update logic extracted from the served application.
// This does not substitute for visual/accessibility testing in real Windows browsers.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, 'web_app.py'), 'utf8');
const start = source.indexOf('  function reconstructSseTasks(');
const end = source.indexOf('  function handleSseEvent(', start);
assert.ok(start >= 0 && end > start);
let state = { tasks: [{ id: 't', title: 'old' }], selectedTaskId: 't', drawerTab: 'comments' };
let renderCount = 0;
let eventCount = 0;
let elements, drawer, table;
function makeInput(id, value, defaultValue = '') {
  return {
    id, value, defaultValue, attributes: [], tagName: 'INPUT', selectionStart: 2,
    selectionEnd: 4, selectionDirection: 'backward', focus() { document.activeElement = this; },
    setSelectionRange(start, end, direction) {
      this.selectionStart = start;
      this.selectionEnd = end;
      this.selectionDirection = direction;
    },
  };
}
function redrawElements() {
  elements = {
    commentInput: makeInput('commentInput', ''),
    drawerCompletionRef: makeInput('drawerCompletionRef', 'server ref', 'server ref'),
  };
  elements.app = { contains: () => true, querySelectorAll: () => [] };
  drawer = { scrollTop: 0 };
  table = { scrollLeft: 0 };
}
redrawElements();
const document = {
  activeElement: elements.commentInput,
  getElementById: (id) => elements[id] || null,
  querySelector: (sel) => sel === '.drawer-body' ? drawer : table,
};
const window = { scrollX: 3, scrollY: 72, scrollTo(x, y) { this.scrollX = x; this.scrollY = y; } };
const sandbox = {
  state, document, window,
  handleSseEvent: () => { eventCount++; },
  findTaskById: (id) => state.tasks.find((t) => t.id === id),
  markTaskRead: () => {},
  render: () => { renderCount++; redrawElements(); document.activeElement = null; window.scrollX = 0; window.scrollY = 0; },
};
vm.createContext(sandbox);
vm.runInContext(source.slice(start, end), sandbox);

elements.commentInput.value = 'draft still being typed';
elements.drawerCompletionRef.value = ''; // deliberately erased remote reference
window.scrollY = 72;
drawer.scrollTop = 320;
table.scrollLeft = 99;
sandbox.applySsePayload({ tasks: [{ id: 't', title: 'new' }] });
assert.equal(renderCount, 1);
assert.equal(elements.commentInput.value, 'draft still being typed');
assert.equal(elements.drawerCompletionRef.value, '');
assert.equal(document.activeElement, elements.commentInput);
assert.deepEqual([document.activeElement.selectionStart, document.activeElement.selectionEnd, document.activeElement.selectionDirection], [2, 4, 'backward']);
assert.equal(window.scrollY, 72);
assert.equal(window.scrollX, 3);
assert.equal(drawer.scrollTop, 320);
assert.equal(table.scrollLeft, 99);

// A notification for an identical view still fires but leaves the DOM and input alone.
const previous = elements.commentInput;
sandbox.applySsePayload({ tasks: [{ id: 't', title: 'new' }], event: { kind: 'direct_assigned' } });
assert.equal(eventCount, 1);
assert.equal(renderCount, 1);
assert.equal(elements.commentInput, previous);

// A non-dirty reference reflects the latest server value rather than retaining stale data.
elements.drawerCompletionRef.value = elements.drawerCompletionRef.defaultValue;
sandbox.applySsePayload({ tasks: [{ id: 't', title: 'newer' }] });
assert.equal(elements.drawerCompletionRef.value, 'server ref');

// Active dialog input is protected by the existing modal no-rerender behavior.
state.modal = { type: 'edit_task' };
sandbox.applySsePayload({ tasks: [{ id: 't', title: 'latest' }] });
assert.equal(renderCount, 2);
assert.equal(state.tasks[0].title, 'latest');
const before = [{id:'a', title:'A'}, {id:'b', title:'B'}, {id:'c', title:'C'}];
const wire = {type:'delta', changed:[{id:'a', title:'New'}, {id:'d', title:'D'}], removed:['b'], order:['d','a','c'], total_visible:3};
assert.equal(JSON.stringify(sandbox.reconstructSseTasks(before, wire)), JSON.stringify([{id:'d', title:'D'}, {id:'a', title:'New'}, {id:'c', title:'C'}]));
assert.throws(() => sandbox.reconstructSseTasks(null, wire));
assert.throws(() => sandbox.reconstructSseTasks(before, {...wire, order:['a','a','c']}));
console.log('Live-update and delta DOM-double checks passed');


// Theme switches modify the root and static toggle controls only, not the DOM.
const themeStart = source.indexOf('  function themeActionLabel()');
const themeEnd = source.indexOf('  function toast(', themeStart);
assert.ok(themeStart >= 0 && themeEnd > themeStart);
let themeAttr = 'light';
let persistedTheme = null;
const button = {
  title: '', innerHTML: '', ariaLabel: '',
  setAttribute(name, val) { if (name === 'aria-label') this.ariaLabel = val; },
  closest(selector) { return selector === '.auth-topbar' ? {} : null; },
  classList: { contains() { return false; } },
};
const themeSandbox = {
  state: { theme: 'light', modal: { type: 'edit_task' } },
  I: { moon: '[moon]', sun: '[sun]' },
  document: {
    documentElement: { setAttribute(name, val) { assert.equal(name, 'data-theme'); themeAttr = val; } },
    querySelectorAll(selector) { assert.equal(selector, '[data-action="toggle-theme"]'); return [button]; },
  },
  localStorage: { setItem(key, val) { assert.equal(key, 'tw_theme'); persistedTheme = val; } },
  render() { throw new Error('Theme change must not rebuild form/drawer DOM'); },
};
vm.runInNewContext(source.slice(themeStart, themeEnd), themeSandbox);
const modalIdentity = themeSandbox.state.modal;
themeSandbox.toggleTheme();
assert.equal(themeAttr, 'dark');
assert.equal(persistedTheme, 'dark');
assert.equal(themeSandbox.state.modal, modalIdentity);
assert.equal(button.innerHTML, '[sun]<span>Светлая тема</span>');
assert.equal(button.ariaLabel, 'Переключить на светлую тему');
themeSandbox.applyTheme('light', false); // from another tab, do not persist again.
assert.equal(themeAttr, 'light');
assert.equal(persistedTheme, 'dark');
assert.equal(button.innerHTML, '[moon]<span>Тёмная тема</span>');
console.log('Theme no-render, labels and cross-tab persistence DOM-double checks passed');

// Use the actual browser functions with fixtures, no network or user data.
const app = source.split('APP_JS = r"""')[1].split('"""')[0];
const expose = app.replace('  initSession();', '  globalThis.ui = {state,renderTasks,computeStats,getFilteredTasks,runWorkflowAction,applySsePayload};');
const fakeStorage = { getItem() { return null; }, removeItem() {} };
let answer;
const response = new Promise((resolve) => { answer = resolve; });
const ctx = {
  localStorage: fakeStorage, sessionStorage: fakeStorage,
  document: {body:{dataset:{}},addEventListener(){},getElementById(){return null;}},
  window: { addEventListener(){} }, fetch: () => response, console,
};
vm.runInNewContext(expose, ctx);
const ui = ctx.ui;
const view = ui.state;
view.user = {id: 4, role: 'admin'};
view.tasks = [{id:'a'}, {id:'b',in_progress:true}, {id:'c',returned:true}, {id:'d',review:true}, {id:'e',done:true}];
view.archivedTasks = [{id:'f',archived:true}, {id:'g',archived:true,done:true}];
for (const scope of ['all','archived']) {
  view.filterScope = scope;
  for (const key of ['all','open','in_progress','review','returned','done','overdue','unread']) {
    view.filterStatus = key;
    const count = Number(ui.renderTasks().match(/class="pill active"[\s\S]*?tabular">(\d+)/)[1]);
    assert.equal(count,ui.getFilteredTasks().length,scope+' '+key);
    if (key === 'in_progress') assert.equal(count,scope === 'all' ? 1 : 0);
  }
}
Object.assign(view,{filterScope:'all',filterStatus:'all',taskView:'table'});
view.tasks = Array.from({length:5000},(_,i)=>({id:String(i),title:'Title '+i}));
assert.equal((ui.renderTasks().match(/<tr class="clickable"/g)||[]).length,100);
view.taskPage = 49;
assert.ok(ui.renderTasks().includes('Title 4999'));
view.search = 'Title 4900';
assert.equal(ui.getFilteredTasks().length,1);
assert.ok(ui.renderTasks().includes('Title 4900'));
assert.equal(view.taskPage,0);
view.modal = {type:'edit_task'};
const action = ui.runWorkflowAction('0','start');
ui.applySsePayload({tasks:[{id:'0',review:true}]});
answer({ok:true,status:200,headers:{get:()=> 'application/json'},json:async()=>({id:'0',in_progress:true,review:false})});
action.then(()=> {
  assert.equal(view.tasks[0].review,true);
  console.log('Task counts, pagination and delayed PATCH checks passed');
}).catch(error=>{console.error(error); process.exitCode = 1;});

// The edit form sends only changed fields plus the values it was opened with.
const keepStart = source.indexOf('  function keepChangedTaskFields(');
const keepEnd = source.indexOf('  async function submitTaskModal(', keepStart);
assert.ok(keepStart >= 0 && keepEnd > keepStart);
const editBox = vm.createContext({});
vm.runInContext(source.slice(keepStart, keepEnd), editBox);
const field = (value, defaultValue = value) => ({ value, defaultValue });
function editForm(changes = {}) {
  return {
    title: field('T'), date: field('2027-01-15'), project: field('P'), tag: field('G'),
    assignee_id: { value: '5', options: [{ value: '' }, { value: '5', defaultSelected: true }, { value: '6' }] },
    boxes: [{ checked: false, defaultChecked: false }],
    querySelectorAll() { return this.boxes; },
    ...changes,
  };
}
const editTask = { title: 'T', date: '2027-01-15', project: 'P', tag: 'G', assignee_id: 5, department_id: 2, coassignee_ids: [] };
function changedOnly(form, extra = {}) {
  const payload = { title: form.title.value, date: form.date.value, project: 'P', tag: 'G', assignee_id: Number(form.assignee_id.value), coassignee_ids: [], ...extra };
  editBox.keepChangedTaskFields(form, payload, editTask);
  return JSON.parse(JSON.stringify(payload));
}
assert.deepEqual(changedOnly(editForm()), {});
assert.deepEqual(changedOnly(editForm({ title: field('T2', 'T') })), { title: 'T2', expected: { title: 'T' } });
const moved = editForm();
moved.assignee_id.value = '6';
assert.deepEqual(changedOnly(moved), { assignee_id: 6, expected: { assignee_id: 5, department_id: 2 } });
assert.deepEqual(changedOnly(editForm({ boxes: [{ checked: true, defaultChecked: false }] }), { coassignee_ids: [7] }),
  { coassignee_ids: [7], expected: { coassignee_ids: [] } });
console.log('Edit form changed-fields checks passed');
