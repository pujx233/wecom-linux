'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { handleRelease, releaseItems, waitForUploads } = require('./issue-release.cjs');

const tag = 'v5.0.13.8035-13';
const repo = { owner: 'pujx233', repo: 'wecom-linux' };
const url = 'https://github.com/pujx233/wecom-linux';
const changelog = [
  '## 5.0.13.8035-13', '### 窗口', '- 修复圆角黑块。[#40](' + url + '/issues/40)',
  '## 历史版本', '- 旧记录。[#35](' + url + '/issues/35)',
].join('\n');

const bot = { id: 9, login: 'github-actions[bot]' };
const published = '2026-12-27T13:08:58Z';

function setup() {
  const issue = {
    number: 40, state: 'open', user: { type: 'User', id: 1 }, labels: [{ name: '待发布' }, { name: 'Xfce' }],
  };
  const reports = [issue];
  const comments = [];
  const events = [{ id: 1, event: 'labeled', label: { name: '待发布' }, created_at: '2026-12-26T00:00:00Z' }];
  const asset = { name: 'com.qq.wecom.spark_5.0.13.8035-13_amd64.deb', state: 'uploaded', size: 42 };
  const release = { tag_name: tag, published_at: published, html_url: url + '/releases/tag/' + tag, assets: [asset] };
  const repos = {
    getLatestRelease: async () => ({ data: structuredClone(release) }),
    getContent: async args => {
      assert.equal(args.ref, tag);
      return { data: { content: Buffer.from(changelog).toString('base64') } };
    },
  };
  const lookup = number => reports.find(report => report.number === number);
  const issues = {
    listForRepo: () => structuredClone(reports),
    get: ({ issue_number }) => ({ data: structuredClone(lookup(issue_number)) }),
    listComments: ({ issue_number }) => comments.filter(c => c.issue_number === issue_number),
    listEvents: () => events,
    createComment: ({ issue_number, body }) => {
      const comment = { issue_number, user: bot, body, id: comments.length + 1, created_at: '2026-12-27T13:09:00Z' };
      comments.push(comment);
      return { data: comment };
    },
    addLabels: ({ issue_number, labels }) => {
      for (const name of labels) {
        lookup(issue_number).labels.push({ name });
        events.push({ id: events.length + 1, event: 'labeled', label: { name }, actor: bot,
          created_at: '2026-12-27T13:09:05Z' });
      }
    },
    removeLabel: ({ issue_number, name }) => {
      const report = lookup(issue_number);
      report.labels = report.labels.filter(label => label.name !== name);
    },
  };
  const github = { rest: { repos, issues }, paginate: (fn, args) => fn(args) };
  const run = send => handleRelease(github, repo, tag, send);
  return { issue, reports, release, issues, asset, comments, events, run, github };
}

test('only the selected version and explicit retest lines count', () => {
  const notes = '已知问题 #12\n- 复测 #34 KDE X11 待确认。';
  assert.deepEqual([...releaseItems(changelog, tag.slice(1), notes)], [[40, '修复圆角黑块。'], [34, 'KDE X11 待确认。']]);
  assert.equal(releaseItems(changelog, '5.0.13.8035-1').size, 0);
});

test('a preview changes nothing, a published fix notifies once and retains area labels', async () => {
  const { run, comments, issue, release } = setup();
  assert.deepEqual((await run(false)).rows, [['#40', '预览', '修复圆角黑块。']]);
  assert.equal(comments.length, 0);
  assert.deepEqual((await run(true)).rows, [['#40', '已通知', '修复圆角黑块。']]);
  await run(true);
  assert.equal(comments.length, 1);
  assert.ok(comments[0].body.includes(release.html_url));
  assert.match(comments[0].body, /修复圆角黑块/);
  assert.deepEqual(issue.labels.map(l => l.name), ['Xfce', '待复测']);
});

test('unpublished, old and incomplete releases never notify', async () => {
  for (const change of [{ draft: true }, { prerelease: true }, { published_at: null }, { tag_name: tag + '1' }]) {
    const { release, run, comments } = setup();
    Object.assign(release, change);
    await assert.rejects(run(true), /正式版/);
    assert.equal(comments.length, 0);
  }
  for (const change of [{ name: 'previous.deb' }, { state: 'new' }, { size: 0 }]) {
    const { asset, run, comments } = setup();
    Object.assign(asset, change);
    assert.deepEqual((await run(true)).failed, [40]);
    assert.equal(comments.length, 0);
  }
});

test('no notification without both selection and a matching release item', async () => {
  for (const change of [{ number: 35 }, { labels: [] }, { locked: true }, { state: 'closed' }, { pull_request: {} }]) {
    const { issue, run, comments } = setup();
    Object.assign(issue, change);
    await run(true);
    assert.equal(comments.length, 0);
  }
  const { issues, issue, run, comments } = setup();
  issues.get = () => ({ data: { ...issue, labels: [] } });
  await run(true);
  assert.equal(comments.length, 0);
});

test('retry after label failure repairs state without posting twice, even after partial success', async () => {
  const { issues, issue, run, comments } = setup();
  const remove = issues.removeLabel;
  issues.removeLabel = () => { throw new Error('interrupted'); };
  assert.deepEqual((await run(true)).failed, [40]);
  issues.removeLabel = remove;
  await run(true);
  assert.equal(comments.length, 1);
  assert.deepEqual(issue.labels.map(l => l.name), ['Xfce', '待复测']);
});

test('a retry preserves a pending fix for the next release', async () => {
  const { issues, issue, run, comments } = setup();
  await run(true);
  comments[0].created_at = '2026-12-27T20:00:00Z';
  issue.labels = [{ name: '待发布' }];
  issues.listEvents = () => [{ event: 'labeled', label: { name: '待发布' }, created_at: '2026-12-28T00:00:00Z' }];
  await run(true);
  assert.deepEqual(issue.labels, [{ name: '待发布' }]);
  assert.equal(comments.length, 1);
});

test('updating the workflow only previews the latest release', async () => {
  const { github, comments, issue } = setup();
  const preview = await handleRelease(github, repo, undefined, false);
  assert.equal(preview.tag, tag);
  assert.equal(preview.rows[0][2], '修复圆角黑块。');
  assert.equal(comments.length, 0);
  assert.equal(issue.labels[0].name, '待发布');
  await assert.rejects(handleRelease(github, repo, undefined, true), /正式版/);
});

test('a delayed upload is rechecked before sending', async () => {
  const { github, run, asset, comments } = setup();
  asset.state = 'new';
  await waitForUploads(github, repo, tag, () => { asset.state = 'uploaded'; });
  assert.equal(comments.length, 0);
  await run(true);
  assert.equal(comments.length, 1);
});

test('a newer release during upload cancels the old invitation', async () => {
  const { github, run, asset, release } = setup();
  asset.state = 'new';
  await assert.rejects(waitForUploads(github, repo, tag, () => { release.tag_name = tag + '1'; }), /正式版/);
  await assert.rejects(run(true), /正式版/);
});

test('first send requires the latest selection to precede publication and no other status', async () => {
  for (const date of [published, '2026-12-28T00:00:00Z']) {
    const { events, run, comments, issue } = setup();
    events.unshift({ id: 2, event: 'labeled', label: { name: '待发布' }, created_at: date });
    await run(true);
    assert.equal(comments.length, 0);
    assert.equal(issue.labels[0].name, '待发布');
  }
  const { issue, run, comments, events } = setup();
  issue.labels.push({ name: '待复测' });
  await run(true);
  assert.equal(comments.length, 0);
  issue.labels.pop();
  events.length = 0;
  assert.deepEqual((await run(true)).failed, [40]);
  assert.equal(comments.length, 0);
});

test('repair counts only the author reply after the notice', async () => {
  for (const [sender, id, expected] of [[1, 2, '待跟进'], [3, 2, '待复测'], [1, 0, '待复测']]) {
    const { issues, issue, run, comments } = setup();
    const add = issues.addLabels;
    issues.addLabels = () => { throw new Error('interrupted'); };
    assert.deepEqual((await run(true)).failed, [40]);
    issues.addLabels = add;
    comments.push({ issue_number: 40, id, user: { id: sender }, body: '已更新' });
    await run(false);
    assert.equal(issue.labels[0].name, '待发布');
    assert.deepEqual((await run(true)).failed, []);
    assert.deepEqual(issue.labels.map(l => l.name), ['Xfce', expected]);
    assert.equal(comments.length, 2);
  }
});

test('an author reply after a partial transition is recoverable even if label removal fails twice', async () => {
  const { issues, issue, run, comments } = setup();
  const remove = issues.removeLabel;
  issues.removeLabel = () => { throw new Error('interrupted'); };
  assert.deepEqual((await run(true)).failed, [40]);
  comments.push({ issue_number: 40, id: 2, user: issue.user, body: '已更新' });
  issues.removeLabel = args => {
    if (args.name === '待复测') throw new Error('interrupted again');
    remove(args);
  };
  assert.deepEqual((await run(true)).failed, [40]);
  assert.ok(issue.labels.some(label => label.name === '待发布'));
  issues.removeLabel = remove;
  assert.deepEqual((await run(true)).failed, []);
  assert.deepEqual(issue.labels.map(l => l.name), ['Xfce', '待跟进']);
  assert.equal(comments.length, 2);
});

test('a manual state change during posting survives completion and retry', async () => {
  const { issues, issue, run, comments, events } = setup();
  const post = issues.createComment;
  issues.createComment = args => {
    issue.labels.push({ name: '待复测' });
    events.push({ id: 2, event: 'labeled', label: { name: '待复测' }, actor: { login: 'owner' },
      created_at: '2026-12-27T13:09:05Z' });
    return post(args);
  };
  await run(true);
  await run(true);
  assert.deepEqual(issue.labels.map(l => l.name), ['待发布', 'Xfce', '待复测']);
  assert.equal(comments.length, 1);
});

test('one failed API call does not stop a batch and retry sends only the outstanding notice', async () => {
  const { issues, reports, issue, release, comments, run } = setup();
  reports.push({ ...structuredClone(issue), number: 34 });
  release.body = '- 复测 #34 KDE X11';
  const post = issues.createComment;
  issues.createComment = args => {
    if (args.issue_number === 40) throw new Error('temporarily unavailable');
    return post(args);
  };
  const first = await run(true);
  assert.deepEqual(first.failed, [40]);
  assert.equal(first.rows.length, 2);
  assert.deepEqual(comments.map(c => c.issue_number), [34]);
  issues.createComment = post;
  assert.deepEqual((await run(true)).failed, []);
  assert.deepEqual(comments.map(c => c.issue_number), [34, 40]);
});

test('AppImage waits separately from DEB and can be sent later without repeating DEB invitations', async () => {
  const { github, reports, issue, release, comments, run } = setup();
  reports.unshift({ ...structuredClone(issue), number: 44, title: '希望Release提供AppImage' });
  release.body = '- 复测 #44 请下载后试用。';
  const app = { name: 'WeCom-5.0.13.8035-13-x86_64.AppImage', state: 'new', size: 0 };
  release.assets.push(app);
  let elapsed = 0;
  await waitForUploads(github, repo, tag, ms => { elapsed += ms; });
  assert.equal(elapsed, 300000);
  assert.deepEqual((await run(true)).failed, [44]);
  assert.deepEqual(comments.map(c => c.issue_number), [40]);
  app.state = 'uploaded';
  app.size = 42;
  assert.deepEqual((await run(true)).failed, []);
  assert.deepEqual(comments.map(c => c.issue_number), [40, 44]);
});

test('version field, feature request, and explicit notes can identify AppImage', async () => {
  for (const field of ['安装包版本', '使用场景', '希望怎么改', null]) {
    const { issue, release, comments, run } = setup();
    if (field) issue.body = '### ' + field + '\n\nAppImage';
    else release.body = '- 复测 #40 请使用 AppImage 验证。';
    assert.deepEqual((await run(true)).failed, [40]);
    assert.equal(comments.length, 0);
  }
});
