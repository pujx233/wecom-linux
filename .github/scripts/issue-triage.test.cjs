'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const { handleIssue, handleHistory, triage } = require('./issue-triage.cjs');

function report(title, extra = {}) {
  return {
    number: 50, state: 'open', user: { id: 1, type: 'User' }, title, body: 'RT', comments: 0, labels: [], ...extra,
  };
}

const filled = [
  '### 安装包版本', '5.0.13.8035-8~rc12',
  '### 发行版和桌面环境', 'Ubuntu 24.04，KDE Plasma',
  '### 会话类型', 'Wayland',
  '### 怎么操作会出现问题', '关掉邮件写信窗口后，主界面卡死。',
].join('\r\n\r\n');

test('a complete report only gets relevant labels, preserving existing ones', () => {
  const issue = report('内置邮件关窗卡死', { body: filled, labels: [{ name: 'bug' }, { name: 'help wanted' }] });
  const { labels, reply } = triage(issue, []);
  assert.equal(reply, '');
  assert.ok(['内置邮件', '崩溃与卡死', 'KDE'].every(label => labels.includes(label)));
  assert.ok(!labels.includes('bug') && !labels.includes('help wanted'));
});

test('a sparse taskbar report references only older open issues with the same symptom', () => {
  const issue = report('GNOME 任务栏新消息不闪烁');
  const similar = report('Xfce 任务栏来消息不会闪动提醒，状态栏有提醒', { number: 10 });
  const history = [
    issue, similar, report('新消息不弹出 Plasma 通知', { number: 11 }),
    report('托盘图标闪烁时出现黑色方块', { number: 12 }),
    { ...similar, number: 15, state: 'closed' }, { ...similar, number: 16, pull_request: {} },
    { ...similar, number: 17, labels: [{ name: 'enhancement' }] }, { ...similar, number: 51 },
  ];
  const { labels, reply } = triage(issue, history);
  assert.ok(['GNOME', '消息提醒', '待补充'].every(name => labels.includes(name)));
  assert.deepEqual(reply.match(/#\d+/g), ['#10']);
  assert.match(reply, /安装包版本/);
  assert.doesNotMatch(reply, /桌面环境/);
  assert.doesNotMatch(triage(similar, []).reply, /托盘图标是否会闪/);
});

test('plain reports request only missing details, without repeating untrusted text', () => {
  const issue = report('锁屏后有两个窗口 @someone', { body: 'NixOS 27.05 KDE Wayland，锁屏恢复后出现两个窗口。' });
  const { reply } = triage(issue, []);
  assert.match(reply, /安装包版本/);
  assert.doesNotMatch(reply, /@someone|会话类型|桌面环境|发行版/);
  assert.match(triage(report('打开微盘闪烁', { body: null }), []).reply, /操作/);
  const xfce = triage(report('Xfce 资料卡一直闪烁，GNOME 下不会'), []);
  assert.ok(xfce.labels.includes('Xfce') && !xfce.labels.includes('GNOME'));
});

test('no boilerplate on discussions, proposed fixes or feature requests', () => {
  const solution = triage(report('共享屏幕黑屏的修复方案'), []);
  assert.equal(solution.reply, '');
  assert.ok(solution.labels.includes('附修复建议'));
  assert.equal(triage(report('窗口消失', { comments: 1 }), []).reply, '');
  for (const name of ['enhancement', 'question', 'documentation', '待复测']) {
    const { reply, labels } = triage(report('窗口布局', { labels: [{ name }] }), []);
    assert.equal(reply, '');
    if (name !== '待复测') assert.ok(!labels.includes('bug'));
  }
});

test('ignore pull requests, bots, locked and closed reports', () => {
  for (const extra of [{ pull_request: {} }, { user: { type: 'Bot' } }, { locked: true }, { state: 'closed' }]) {
    assert.deepEqual(triage(report('窗口异常', extra), []), { labels: [], reply: '' });
  }
});

function simulate(issue) {
  const calls = [];
  const api = {
    get: async () => ({ data: issue }),
    listForRepo: async () => ({ data: [issue] }),
    listLabelsForRepo: async () => ({ data: [{ name: 'bug' }] }),
    createLabel: async ({ name }) => calls.push(['create', name]),
    addLabels: async ({ labels }) => {
      calls.push(['add', ...labels]);
      issue.labels.push(...labels.map(name => ({ name })));
    },
    removeLabel: async ({ name }) => calls.push(['remove', name]),
    createComment: async ({ body }) => {
      calls.push(['reply', body]);
      issue.comments++;
    },
  };
  const run = (action, sender = 1) => handleIssue({ rest: { issues: api } }, {
    eventName: action === 'created' ? 'issue_comment' : 'issues',
    issue, repo: { owner: 'test', repo: 'issues' }, payload: { action, sender: { id: sender }, changes: { body: {} } },
  });
  return { api, calls, run };
}

test('manual history respects the cutoff, skips closed issues and PRs, and is safe to rerun', async () => {
  const issue = report('Xfce 任务栏新消息不会闪');
  const { api, calls } = simulate(issue);
  const github = {
    rest: { issues: api },
    paginate: async () => [
      { ...issue, number: 51 }, issue, { ...issue, number: 49, state: 'closed' },
      { ...issue, number: 48, pull_request: {} }, { ...issue, number: 47, locked: true },
    ],
  };
  const repo = { owner: 'test', repo: 'issues' };
  await assert.rejects(handleHistory(github, repo, 0));
  assert.deepEqual(await handleHistory(github, repo, 50), {
    '已回复': [50], '只加标签': [], '无变更': [], '跳过': [49, 47],
  });
  const count = calls.length;
  assert.deepEqual((await handleHistory(github, repo, 50))['无变更'], [50]);
  assert.equal(calls.length, count);
});

test('re-running an opening event adds labels and replies only once', async () => {
  const { calls, run } = simulate(report('任务栏新消息无提醒'));
  await run('opened');
  await run('opened');
  assert.equal(calls.filter(([kind]) => kind === 'reply').length, 1);
  assert.equal(calls.filter(([kind]) => kind === 'add').length, 1);
  assert.ok(!calls.some(([kind, name]) => kind === 'create' && name === 'bug'));
});

test('skip a pending reply if someone has already responded during classification', async () => {
  const issue = report('窗口卡死', { labels: [{ name: 'bug' }] });
  const api = {
    get: async () => ({ data: { ...issue } }),
    listLabelsForRepo: async () => {
      issue.comments++;
      return { data: [] };
    },
    createLabel: async () => {},
    addLabels: assert.fail,
    createComment: assert.fail,
  };
  await handleIssue({ rest: { issues: api } }, {
    issue, repo: { owner: 'test', repo: 'issues' }, payload: { action: 'opened', sender: { id: 1 } },
  });
  assert.equal(issue.comments, 1);
});

test('an author reply returns a waiting issue to the maintainer without another comment', async () => {
  for (const name of ['待复测', '待补充']) {
    const { calls, run } = simulate(report('窗口异常', { labels: [{ name }, { name: 'bug' }] }));
    await run('created', 2);
    assert.deepEqual(calls, []);
    await run('created');
    assert.deepEqual(calls, [['remove', name]]);
  }
});

test('a partial body edit keeps the request open until the missing information is supplied', async () => {
  const issue = report('内置邮件卡死', { labels: [{ name: '待补充' }] });
  const { calls, run } = simulate(issue);
  await run('edited');
  assert.deepEqual(calls, []);
  issue.body = filled;
  await run('edited');
  assert.deepEqual(calls, [['remove', '待补充']]);
});
