'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const { ensureLabels, handleIssue, handleHistory, markSimilarity, setStatus, triage } = require('./issue-triage.cjs');

const repo = { owner: 'test', repo: 'issues' };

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
  const { labels } = triage(issue);
  assert.ok(['内置邮件', '崩溃与卡死', 'KDE', 'Wayland'].every(label => labels.includes(label)));
  assert.ok(!labels.includes('bug') && !labels.includes('help wanted') && !labels.includes('待补充'));
});

test('a screenshot or RT does not trigger a waiting state or hide the title', () => {
  for (const [title, steps] of [
    ['群中图片预览双击后不能显示在最顶层', '<img src="test.png">'],
    ['使用快捷键呼出主面版失效，能快捷隐藏它，但无法快捷呼出', 'RT'],
  ]) {
    const body = filled.replace('关掉邮件写信窗口后，主界面卡死。', steps);
    assert.deepEqual(triage(report(title, { body })).labels, ['窗口与缩放', 'bug', 'KDE', 'Wayland']);
  }
  assert.ok(!triage(report('截图快捷键失效')).labels.includes('窗口与缩放'));
  assert.ok(!triage(report('双击文件无法呼出默认应用')).labels.includes('窗口与缩放'));
});

test('prefer the reported environment and read the desktop from the steps if needed', () => {
  const title = '最小化后任务栏图标无法激活窗口，只能从托盘激活';
  const body = filled.replace('，KDE Plasma', '').replace('Wayland', 'X11')
    .replace('关掉邮件写信窗口后，主界面卡死。', 'KDE\n\n' + title);
  assert.deepEqual(triage(report(title, { body })).labels, ['窗口与缩放', 'bug', 'KDE', 'X11']);
  const comparison = report('GNOME X11 可以激活，当前桌面不行', { body: filled });
  assert.ok(!triage(comparison).labels.some(label => ['GNOME', 'X11'].includes(label)));
  const unknown = report('切换至 X11 后正常', { body: filled.replace('Wayland', '不确定') });
  assert.ok(!triage(unknown).labels.includes('X11'));
  const manual = report(title, { body, labels: [{ name: 'GNOME' }, { name: 'Wayland' }] });
  assert.deepEqual(triage(manual).labels, ['窗口与缩放', 'bug']);
});

test('plain reports distinguish session names from XWayland, packages and paths', () => {
  const issue = report('锁屏后有两个窗口', { body: 'NixOS 27.05 KDE Wayland，锁屏恢复后出现两个窗口。' });
  assert.deepEqual(triage(issue).labels, ['窗口与缩放', 'bug', 'KDE', 'Wayland']);
  assert.deepEqual(triage(report('打开微盘闪烁', { body: null })).labels, ['文件与微盘', 'bug']);
  const logs = report('崩溃', { body: 'XWayland kwin-wayland wecom-x11-hook.so /usr/lib/X11' });
  assert.deepEqual(triage(logs).labels, ['崩溃与卡死', 'bug']);
  const xfce = triage(report('Xfce 资料卡一直闪烁，GNOME 下不会'));
  assert.ok(xfce.labels.includes('Xfce') && !xfce.labels.includes('GNOME'));
});

test('discussions, proposed fixes and feature requests do not get a waiting label', () => {
  const solution = triage(report('共享屏幕黑屏的修复方案'));
  assert.ok(solution.labels.includes('附修复建议') && !solution.labels.includes('待补充'));
  assert.ok(!triage(report('窗口消失', { comments: 1 })).labels.includes('待补充'));
  for (const name of ['enhancement', 'question', 'documentation', '待复测']) {
    const { labels } = triage(report('窗口布局', { labels: [{ name }] }));
    assert.ok(!labels.includes('待补充'));
    if (name !== '待复测') assert.ok(!labels.includes('bug'));
  }
});

test('ignore pull requests, bots, locked and closed reports', () => {
  for (const extra of [{ pull_request: {} }, { user: { type: 'Bot' } }, { locked: true }, { state: 'closed' }]) {
    assert.deepEqual(triage(report('窗口异常', extra)), { labels: [] });
  }
});

const bot = 'github-actions[bot]';

function labeled(name, id, login = 'maintainer') {
  return { id, actor: { login }, event: 'labeled', label: { name }, created_at: '2026-12-31T00:00:0' + id + 'Z' };
}

function simulate(issue, events = [], comments = []) {
  const calls = [];
  const api = {
    get: async () => ({ data: issue }),
    listForRepo: () => [issue],
    listEvents: () => events,
    listComments: () => comments,
    listLabelsForRepo: async () => ({ data: [{ name: 'bug' }] }),
    createLabel: async ({ name }) => calls.push(['create', name]),
    addLabels: async ({ labels }) => {
      calls.push(['add', ...labels]);
      issue.labels.push(...labels.map(name => ({ name })));
    },
    removeLabel: async ({ name }) => {
      calls.push(['remove', name]);
      issue.labels = issue.labels.filter(label => label.name !== name);
    },
    createComment: () => assert.fail('Issue triage must never post comments'),
  };
  const github = { rest: { issues: api }, paginate: (fn, args) => fn(args) };
  const run = (action, sender = 1, extra = {}) => handleIssue(github, {
    eventName: action === 'created' ? 'issue_comment' : 'issues',
    issue, repo, payload: { issue, action, sender: { id: sender }, ...extra },
  });
  return { api, calls, run, github };
}

test('similarity only toggles the bot label for the version of the report it compared', async () => {
  const issue = report('主窗口无法还原', { labels: [{ name: '待发布' }] });
  const events = [];
  const { github, calls } = simulate(issue, events);
  const context = { eventName: 'issues', repo, payload: { issue: { ...issue } } };
  await markSimilarity(github, { ...context, eventName: 'workflow_dispatch' }, 'true');
  await markSimilarity(github, context, '');
  await markSimilarity(github, context, 'true');
  events.push(labeled('相似候选', 1, bot));
  await markSimilarity(github, context, 'true');
  issue.body = '补充另一个问题';
  await markSimilarity(github, context, 'false');
  assert.deepEqual(calls, [['add', '相似候选']]);
  context.payload.issue.body = issue.body;
  await markSimilarity(github, context, 'false');
  assert.deepEqual(calls[1], ['remove', '相似候选']);
  assert.deepEqual(issue.labels, [{ name: '待发布' }]);
  events.push({ ...labeled('相似候选', 2), event: 'unlabeled' });
  await markSimilarity(github, context, 'true');
  events.push(labeled('相似候选', 3));
  issue.labels.push({ name: '相似候选' });
  await markSimilarity(github, context, 'false');
  assert.equal(calls.length, 2);
});

test('manual history respects the cutoff, skips closed issues and PRs, and is safe to rerun', async () => {
  const issue = report('Xfce 任务栏新消息不会闪', { labels: [{ name: '待发布' }] });
  const { api, calls } = simulate(issue);
  const github = {
    rest: { issues: api },
    paginate: async fn => fn === api.listEvents ? [] : [
      { ...issue, number: 51 }, issue, { ...issue, number: 49, state: 'closed' },
      { ...issue, number: 48, pull_request: {} }, { ...issue, number: 47, locked: true },
    ],
  };
  await assert.rejects(handleHistory(github, repo, 0));
  assert.deepEqual(await handleHistory(github, repo, 50), {
    '只加标签': [50], '无变更': [], '跳过': [49, 47],
  });
  assert.deepEqual(issue.labels.map(label => label.name), ['待发布', '消息提醒', 'bug', 'Xfce']);
  const count = calls.length;
  assert.deepEqual((await handleHistory(github, repo, 50))['无变更'], [50]);
  assert.equal(calls.length, count);
});

test('opening an issue adds labels once without posting comments or looking up similar issues', async () => {
  const { api, calls, run } = simulate(report('GNOME 任务栏新消息无提醒'));
  api.listForRepo = assert.fail;
  await run('opened');
  await run('opened');
  const added = calls.filter(([kind]) => kind === 'add');
  assert.equal(added.length, 1);
  assert.deepEqual(added[0], ['add', '消息提醒', 'bug', 'GNOME']);
  assert.ok(!calls.some(([kind, name]) => kind === 'create' && name === 'bug'));
});

test('initialize all manual status labels once, without any issue', async () => {
  const { api, calls } = simulate();
  await ensureLabels(api, repo, []);
  assert.deepEqual(calls, ['待补充', '待发布', '待复测', '待跟进'].map(name => ['create', name]));
  api.listLabelsForRepo = async () => ({ data: calls.map(([, name]) => ({ name })) });
  await ensureLabels(api, repo, ['待发布']);
  assert.equal(calls.length, 4);
});

test('initialize the similarity label without treating it as a category or status', async () => {
  const { api } = simulate();
  const created = [];
  api.createLabel = args => created.push(args);
  await ensureLabels(api, repo, ['相似候选']);
  const suggestion = created.find(c => c.name === '相似候选');
  assert.equal(suggestion.description, 'Actions → Issue similarity 查看相似现象，不自动判重');
});

test('a maintainer label replaces all other statuses and leaves custom labels alone', async () => {
  const issue = report('窗口异常', { labels: ['待补充', '待发布', '待复测', '待跟进', '私有分类'].map(name => ({ name })) });
  const events = ['待补充', '待复测', '待跟进', '待发布'].map((name, id) => labeled(name, id));
  const { calls, run } = simulate(issue, events);
  await run('labeled', 2, { label: { name: '私有分类' } });
  assert.deepEqual(calls, []);
  await run('labeled', 2, { label: { name: '待发布' } });
  await run('labeled', 2, { label: { name: '待补充' } });
  assert.deepEqual(calls, [['remove', '待补充'], ['remove', '待复测'], ['remove', '待跟进']]);
  assert.deepEqual(issue.labels, [{ name: '待发布' }, { name: '私有分类' }]);
});

test('setStatus adds before removing, and repeating the same transition does nothing', async () => {
  const issue = report('窗口异常', { labels: [{ name: '待发布' }, { name: 'bug' }] });
  const { api, calls } = simulate(issue);
  await setStatus(api, repo, issue, '待复测');
  await setStatus(api, repo, issue, '待复测');
  assert.deepEqual(calls, [['add', '待复测'], ['remove', '待发布']]);
  assert.deepEqual(issue.labels, [{ name: 'bug' }, { name: '待复测' }]);
});

test('an author reply returns a waiting issue to the maintainer without another comment', async () => {
  for (const name of ['待复测', '待补充']) {
    const { calls, run } = simulate(report('窗口异常', { labels: [{ name }, { name: 'bug' }] }));
    await run('created', 2);
    assert.deepEqual(calls, []);
    await run('created');
    await run('created');
    assert.deepEqual(calls, [['add', '待跟进'], ['remove', name]]);
  }
});

test('interrupted retest cleanup remains discoverable by release retries', async () => {
  const issue = report('反馈', { labels: [{ name: '待发布' }, { name: '待复测' }] });
  const { api } = simulate(issue);
  const remove = api.removeLabel;
  api.removeLabel = args => args.name === '待复测' ? Promise.reject(new Error('interrupted')) : remove(args);
  await assert.rejects(setStatus(api, repo, issue, '待跟进'), /interrupted/);
  assert.ok(issue.labels.some(label => label.name === '待发布'));
  api.removeLabel = remove;
  await setStatus(api, repo, issue, '待跟进');
  assert.deepEqual(issue.labels, [{ name: '待跟进' }]);
});

test('only an author body edit moves a request for information to follow-up', async () => {
  const issue = report('反馈', { labels: [{ name: '待补充' }] });
  const { calls, run } = simulate(issue);
  await run('edited', 1, { changes: { title: {} } });
  await run('edited', 2, { changes: { body: {} } });
  assert.deepEqual(calls, []);
  await run('edited', 1, { changes: { body: {} } });
  assert.deepEqual(calls, [['add', '待跟进'], ['remove', '待补充']]);
});

test('author activity preserves pending releases and body edits do not mean a retest', async () => {
  for (const name of ['待发布', '待复测', '待跟进', 'bug']) {
    const { calls, run } = simulate(report('反馈', { labels: [{ name }] }));
    await run('edited', 1, { changes: { body: {} } });
    if (name !== '待复测') await run('created');
    assert.deepEqual(calls, []);
  }
});

test('delayed author and label events cannot override a newer request', async () => {
  const issue = report('窗口', { labels: [{ name: '待复测' }, { name: '待发布' }] });
  const { calls, run } = simulate(issue, [labeled('待复测', 1), labeled('待发布', 2)]);
  await run('labeled', 2, { label: { name: '待复测' }, issue: { labels: [{ name: '待复测' }] } });
  assert.deepEqual(calls, []);
  const waiting = simulate(report('窗口', { labels: [{ name: '待复测' }] }));
  await waiting.run('created', 1, { issue: { labels: [] } });
  assert.deepEqual(waiting.calls, []);
});

test('a new request supersedes the old one even before its label job runs', async () => {
  const issue = report('反馈', { labels: [{ name: '待复测' }, { name: '待补充' }] });
  const old = { labels: [{ name: '待补充' }], updated_at: '2026-12-31T00:00:02Z' };
  const comment = { id: 10, created_at: old.updated_at };
  const { calls, run } = simulate(issue, [labeled('待复测', 3), labeled('待补充', 1)]);
  await run('created', 1, { issue: old, comment });
  await run('edited', 1, { issue: old, changes: { body: {} } });
  await run('labeled', 2, { label: { name: '待补充' } });
  assert.deepEqual(calls, []);
  await run('labeled', 2, { label: { name: '待复测' } });
  assert.deepEqual(calls, [['remove', '待补充']]);
  const reselected = simulate(issue, [labeled('待复测', 3)]);
  await reselected.run('created', 1, { comment });
  assert.deepEqual(reselected.calls, []);
});

test('a reply between the retest invitation and label change still counts', async () => {
  const notice = { id: 20, user: { login: bot }, created_at: '2026-12-31T00:00:02Z',
    body: '<!-- wecom-retest:v5.0.13.8035-13 -->' };
  const waiting = { labels: [{ name: '待发布' }] };
  const reply = { id: 21, created_at: notice.created_at };
  for (const names of [['待发布'], ['待发布', '待复测'], ['待复测']]) {
    const issue = report('反馈', { labels: names.map(name => ({ name })) });
    const events = [labeled('待发布', 1), labeled('待复测', 3, bot)];
    const { run, calls } = simulate(issue, events, [notice]);
    await run('created', 1, { issue: waiting, comment: { ...reply, id: 19 } });
    assert.deepEqual(calls, []);
    await run('created', 1, { issue: waiting, comment: reply });
    assert.deepEqual(issue.labels, [{ name: '待跟进' }]);
  }
  const selected = simulate(report('反馈', waiting), [labeled('待发布', 4)], [notice]);
  await selected.run('created', 1, { comment: { ...reply, created_at: '2026-12-31T00:00:05Z' } });
  assert.deepEqual(selected.calls, []);
});

test('edit replaces only obsolete bot categories and respects manual changes and other workflows', async () => {
  const names = ['bug', 'GNOME', 'X11', '文件与微盘', '输入法', '相似候选', '待发布'];
  const issue = report('内置邮件卡死', { body: filled, labels: names.map(name => ({ name })) });
  const events = names.map((name, i) => labeled(name, i, bot));
  events.push(labeled('GNOME', 7), { ...labeled('崩溃与卡死', 8), event: 'unlabeled' });
  const { run } = simulate(issue, events);
  await run('edited', 2, { changes: { title: {} } });
  assert.deepEqual(issue.labels.map(l => l.name), ['bug', 'GNOME', '相似候选', '待发布', '窗口与缩放', '内置邮件', 'Wayland']);
});

test('editing a report keeps a supported automatic environment alongside another manually reported one', async () => {
  const names = ['KDE', 'GNOME', 'Wayland', 'X11'];
  const issue = report('KDE Wayland 问题', { labels: names.map(name => ({ name })) });
  const { run, calls } = simulate(issue, [labeled('KDE', 1, bot), labeled('Wayland', 2, bot)]);
  await run('edited', 2, { changes: { body: {} } });
  assert.deepEqual(calls, []);
});

test('history only adds classifications and never restores a manually removed label', async () => {
  const issue = report('窗口消失', { labels: [{ name: '内置邮件' }] });
  const { github } = simulate(issue, [labeled('内置邮件', 1, bot), { ...labeled('窗口与缩放', 2), event: 'unlabeled' }]);
  await handleHistory(github, repo, issue.number);
  assert.deepEqual(issue.labels.map(l => l.name), ['内置邮件', 'bug']);
});

test('an edit to a feature request only retracts a bug label applied by the bot', async () => {
  for (const actor of [bot, 'author', 'maintainer']) {
    const issue = report('建议增加导出功能', { labels: [{ name: 'bug' }] });
    const { run } = simulate(issue, [labeled('bug', 1, actor)]);
    await run('edited', 1, { changes: { title: {} } });
    assert.deepEqual(issue.labels, actor === bot ? [] : [{ name: 'bug' }]);
  }
});
