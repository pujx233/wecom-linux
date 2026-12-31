'use strict';

const { eligible, setStatus } = require('./issue-triage.cjs');

// Only the exact version section at the published tag can describe its fixes.
function releaseItems(changelog, version, notes) {
  const items = new Map();
  const section = changelog.split(/^## /m).slice(1).find(part => part.split('\n')[0].trim() === version);
  for (const line of (section || '').split('\n')) {
    if (!line.startsWith('- ')) continue;
    const link = /\[#(\d+)\]\(https:\/\/github\.com\/pujx233\/wecom-linux\/issues\/\1\)/g;
    const description = line.slice(2).replace(link, '').trim();
    if (!description) continue;
    for (const match of line.matchAll(link)) items.set(Number(match[1]), description);
  }
  // Explicit release notes cover extra environments or a narrower retest than the changelog.
  for (const match of (notes || '').matchAll(/^- 复测 #([1-9]\d*)[ \t]+([^\r\n]+)/gm)) {
    items.set(Number(match[1]), match[2].trim());
  }
  return items;
}

function pending(issue) {
  return eligible(issue) && issue.labels.some(label => label.name === '待发布');
}

async function notify(github, repo, issue, release, description, send) {
  const api = github.rest.issues;
  const target = { ...repo, issue_number: issue.number };
  const tag = release.tag_name;
  const marker = '<!-- wecom-retest:' + tag + ' -->';
  const comments = await github.paginate(api.listComments, { ...target, per_page: 100 });
  const sent = comments.find(c => c.user?.login === 'github-actions[bot]' && c.body?.includes(marker));
  const { data: current } = await api.get(target);
  if (!pending(current)) return '状态已变更';
  if (!send) return sent ? '已通知' : '预览';
  if (sent) {
    // A maintainer can reselect the issue for a later release after a failed retest.
    const events = await github.paginate(api.listEvents, { ...target, per_page: 100 });
    if (events.some(e => e.event === 'labeled' && e.label.name === '待发布' && e.created_at >= sent.created_at)) {
      return '本版已通知，保留待发布';
    }
  } else {
    const body = [
      '[' + tag.slice(1) + '](' + release.html_url + ') 已发布。', description,
      '麻烦更新后按原来的操作试一下，看看问题是否还会出现。', marker,
    ].join('\n\n');
    await api.createComment({ ...target, body });
  }
  // A failed label update can be retried without repeating the comment.
  await setStatus(api, repo, current, '待复测');
  return sent ? '已通知，补齐状态' : '已通知';
}

async function handleRelease(github, repo, tag, send, wait) {
  const { repos, issues } = github.rest;
  let { data: release } = await repos.getLatestRelease(repo);
  if (!send && !tag) tag = release.tag_name;
  if (!/^v\d+\.\d+\.\d+\.\d+-\d+$/.test(tag)) throw new Error('请选择正式版标签');
  const version = tag.slice(1);
  const filename = 'com.qq.wecom.spark_' + version + '_amd64.deb';
  // Release publication can precede the upload of a large DEB. Only a release event waits.
  for (let attempt = 0; ; attempt++) {
    if (release.tag_name !== tag || release.draft || release.prerelease || !release.published_at) {
      throw new Error('只处理最新的已发布正式版');
    }
    if (release.assets.some(a => a.name === filename && a.state === 'uploaded' && a.size > 0)) break;
    if (!wait || attempt === 10) throw new Error('请等 ' + filename + ' 上传完成后重新运行');
    await wait(30000);
    release = (await repos.getLatestRelease(repo)).data;
  }
  const { data } = await repos.getContent({ ...repo, path: 'CHANGELOG.md', ref: tag });
  const items = releaseItems(Buffer.from(data.content, 'base64').toString(), version, release.body);
  const waiting = await github.paginate(issues.listForRepo, {
    ...repo, labels: '待发布', state: 'open', per_page: 100,
  });
  const results = [];
  for (const issue of waiting.filter(pending)) {
    const description = items.get(issue.number);
    const result = description ? await notify(github, repo, issue, release, description, send) : '无对应条目';
    results.push(['#' + issue.number, result, description || '']);
  }
  console.log(tag, '关联条目', items.size, '待发布', results.length, send ? '发送' : '只读预览');
  return { tag, rows: results };
}

module.exports = { handleRelease, releaseItems };
