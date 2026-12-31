'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { handleRelease, releaseItems } = require('./issue-release.cjs');

const tag = 'v5.0.13.8035-13';
const repo = { owner: 'pujx233', repo: 'wecom-linux' };
const url = 'https://github.com/pujx233/wecom-linux';
const changelog = [
  '## 5.0.13.8035-13', '### 窗口', '- 修复圆角黑块。[#40](' + url + '/issues/40)',
  '## 历史版本', '- 旧记录。[#35](' + url + '/issues/35)',
].join('\n');

function setup() {
  const issue = {
    number: 40, state: 'open', user: { type: 'User' }, labels: [{ name: '待发布' }, { name: 'Xfce' }],
  };
  const comments = [];
  const asset = { name: 'com.qq.wecom.spark_5.0.13.8035-13_amd64.deb', state: 'uploaded', size: 42 };
  const release = {
    tag_name: tag, published_at: '2026-12-27', html_url: url + '/releases/tag/' + tag, assets: [asset],
  };
  const repos = {
    getLatestRelease: async () => ({ data: release }),
    getContent: async args => {
      assert.equal(args.ref, tag);
      return { data: { content: Buffer.from(changelog).toString('base64') } };
    },
  };
  const issues = {
    listForRepo: () => [issue],
    get: () => ({ data: issue }),
    listComments: () => comments,
    listEvents: () => [],
    createComment: ({ body }) => comments.push({ user: { login: 'github-actions[bot]' }, body }),
    addLabels: ({ labels }) => issue.labels.push(...labels.map(name => ({ name }))),
    removeLabel: ({ name }) => { issue.labels = issue.labels.filter(label => label.name !== name); },
  };
  const github = { rest: { repos, issues }, paginate: (fn, args) => fn(args) };
  const run = async (send, wait) => (await handleRelease(github, repo, tag, send, wait)).rows;
  return { issue, release, issues, asset, comments, run, github };
}

test('only the selected version and explicit retest lines count', () => {
  const notes = '已知问题 #12\n- 复测 #34 KDE X11 待确认。';
  assert.deepEqual([...releaseItems(changelog, tag.slice(1), notes)], [[40, '修复圆角黑块。'], [34, 'KDE X11 待确认。']]);
  assert.equal(releaseItems(changelog, '5.0.13.8035-1').size, 0);
});

test('a preview changes nothing, a published fix notifies once and retains area labels', async () => {
  const { run, comments, issue, release } = setup();
  assert.deepEqual(await run(false), [['#40', '预览', '修复圆角黑块。']]);
  assert.equal(comments.length, 0);
  assert.deepEqual(await run(true), [['#40', '已通知', '修复圆角黑块。']]);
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
    await assert.rejects(run(true), /上传完成/);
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
  await assert.rejects(run(true), /interrupted/);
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

test('a delayed upload is rechecked and a newer release cancels the old invitation', async () => {
  const { run, asset, release, comments } = setup();
  asset.state = 'new';
  await run(true, () => {
    assert.equal(comments.length, 0);
    asset.state = 'uploaded';
  });
  assert.equal(comments.length, 1);
  asset.state = 'new';
  await assert.rejects(run(true, () => { release.tag_name = tag + '1'; }), /正式版/);
  assert.equal(comments.length, 1);
});
