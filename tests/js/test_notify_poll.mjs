import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const appPath = new URL('../../ui/app/app.js', import.meta.url);
const src = fs.readFileSync(appPath, 'utf8');
const start = src.indexOf('  function startNotifyPoll(d) {');
const end = src.indexOf('\n  function startPairPoll()', start);
assert.ok(start >= 0 && end > start, 'startNotifyPoll function not found in app.js');
const code = src.slice(start, end) + '\nglobalThis.__startNotifyPoll = startNotifyPoll;';

function makeHarness(opts = {}) {
  let pollFn = null;
  let resolveApi = null;
  let apiCalls = 0;
  const notes = [];
  const ctx = {
    N: {},
    has: () => true,
    TOKEN: opts.token ?? 'token-1',
    document: { hidden: opts.hidden ?? true },
    NOTIFY: { last: 0, timer: null },
    setInterval: (fn, ms) => { pollFn = fn; ctx.__intervalMs = ms; return 42; },
    api: (path) => { apiCalls += 1; ctx.__apiPath = path; return new Promise((res) => { resolveApi = res; }); },
    nativeNotify: (title, body) => notes.push({ title, body }),
    Number, String, Math,
  };
  vm.createContext(ctx);
  vm.runInContext(code, ctx);
  return { ctx, notes, get poll() { return pollFn; }, get resolve() { return resolveApi; }, get apiCalls() { return apiCalls; } };
}

async function settle() {
  await Promise.resolve();
  await new Promise((r) => setImmediate(r));
}

// 1) 初始 last 取历史最大 id（不是最老的一条），分组 days 里的新 TA 留言只提醒一次
{
  const h = makeHarness();
  h.ctx.__startNotifyPoll({ messages: [{ id: 3 }, { id: 9 }, { id: 5 }] });
  assert.equal(h.ctx.NOTIFY.last, 9);
  assert.equal(h.ctx.__intervalMs, 20000);
  h.poll();
  assert.equal(h.ctx.__apiPath, '/api/ui/messages?limit=6');
  h.resolve({ days: [{ items: [
    { id: 10, mine: true, content: '我自己' },
    { id: 11, mine: false, from: '阿乙', content: '第一条新留言' },
    { id: 12, mine: false, from: '阿乙', content: '最新一条新留言' },
  ] }] });
  await settle();
  assert.equal(h.notes.length, 1);
  assert.match(h.notes[0].body, /最新一条新留言/);
  assert.equal(h.ctx.NOTIFY.last, 12);

  // 同一批数据再次轮询：不重复提醒
  h.poll();
  h.resolve({ days: [{ items: [{ id: 12, mine: false, from: '阿乙', content: '最新一条新留言' }] }] });
  await settle();
  assert.equal(h.notes.length, 1);
}

// 2) 空历史的新账号收到第一条 TA 留言也要提醒（旧代码因 last 必须非零而漏报）
{
  const h = makeHarness();
  h.ctx.__startNotifyPoll({ messages: [] });
  assert.equal(h.ctx.NOTIFY.last, 0);
  h.poll();
  h.resolve({ days: [{ items: [{ id: 1, mine: false, from: '阿乙', content: '第一条' }] }] });
  await settle();
  assert.equal(h.notes.length, 1);
  assert.match(h.notes[0].body, /第一条/);
  assert.equal(h.ctx.NOTIFY.last, 1);
}

// 3) 只有自己发的留言：只推进 last，不通知
{
  const h = makeHarness();
  h.ctx.__startNotifyPoll({ messages: [{ id: 4 }] });
  assert.equal(h.ctx.NOTIFY.last, 4);
  h.poll();
  h.resolve({ days: [{ items: [{ id: 5, mine: true, content: '我发的' }] }] });
  await settle();
  assert.equal(h.notes.length, 0);
  assert.equal(h.ctx.NOTIFY.last, 5);
}

// 4) 切账号（TOKEN 变了）或页面不在后台时不弹旧请求的通知
{
  const h = makeHarness();
  h.ctx.__startNotifyPoll({ messages: [{ id: 1 }] });
  h.poll();
  h.ctx.TOKEN = 'token-2';
  h.resolve({ days: [{ items: [{ id: 2, mine: false, from: '阿乙', content: '旧账号请求' }] }] });
  await settle();
  assert.equal(h.notes.length, 0);
  assert.equal(h.ctx.NOTIFY.last, 1);

  const fg = makeHarness({ hidden: false });
  fg.ctx.__startNotifyPoll({ messages: [{ id: 1 }] });
  fg.poll();
  assert.equal(fg.apiCalls, 0);
}

// 5) 没有 days 字段时兼容旧的扁平结构 r.items
{
  const h = makeHarness();
  h.ctx.__startNotifyPoll({ messages: [{ id: 2 }] });
  h.poll();
  h.resolve({ items: [{ id: 3, mine: false, from: '阿乙', content: '扁平结构' }] });
  await settle();
  assert.equal(h.notes.length, 1);
  assert.equal(h.ctx.NOTIFY.last, 3);
}

console.log('notify poll tests: OK');
