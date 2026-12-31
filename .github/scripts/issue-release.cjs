'use strict';

const { eligible, formFields, labelEvents, setStatus, statuses } = require('./issue-triage.cjs');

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
  return eligible(issue) && statuses(issue).includes('待发布');
}

function packageName(issue, description, version) {
  const fields = formFields(issue.body);
  const sources = [issue.title, fields.get('安装包版本'), fields.get('使用场景'), fields.get('希望怎么改'), description];
  return sources.some(text => /appimage/i.test(text))
    ? 'WeCom-' + version + '-x86_64.AppImage'
    : 'com.qq.wecom.spark_' + version + '_amd64.deb';
}

function uploaded(release, name) {
  return release.assets.some(a => a.name === name && a.state === 'uploaded' && a.size > 0);
}

async function latest(github, repo, tag) {
  const { data } = await github.rest.repos.getLatestRelease(repo);
  if ((tag && data.tag_name !== tag) || data.draft || data.prerelease || !data.published_at) {
    throw new Error('只处理最新的已发布正式版');
  }
  if (!/^v\d+\.\d+\.\d+\.\d+-\d+$/.test(data.tag_name)) throw new Error('请选择正式版标签');
  return data;
}

async function candidates(github, repo, tag) {
  const release = await latest(github, repo, tag);
  const { repos, issues } = github.rest;
  const { data } = await repos.getContent({ ...repo, path: 'CHANGELOG.md', ref: release.tag_name });
  const items = releaseItems(Buffer.from(data.content, 'base64').toString(), release.tag_name.slice(1), release.body);
  const waiting = await github.paginate(issues.listForRepo, {
    ...repo, labels: '待发布', state: 'open', per_page: 100,
  });
  return { release, items, waiting: waiting.filter(pending) };
}

// Run before entering the shared write queue. The sender checks each asset again after the wait.
async function waitForUploads(github, repo, tag, wait) {
  const { release, items, waiting } = await candidates(github, repo, tag);
  const required = waiting.filter(i => items.has(i.number) && statuses(i).length === 1)
    .map(i => packageName(i, items.get(i.number), tag.slice(1)));
  let current = release;
  for (let attempt = 0; attempt < 10 && required.some(name => !uploaded(current, name)); attempt++) {
    await wait(30000);
    current = await latest(github, repo, tag);
  }
}

async function queuedIssue(github, target, release, sent) {
  const events = await labelEvents(github, target);
  const { data: issue } = await github.rest.issues.get(target);
  if (!pending(issue)) return { skip: '状态已变更' };
  const last = new Map(events.map(e => [e.label.name, e]));
  const queued = last.get('待发布');
  if (queued?.event !== 'labeled' || !queued.created_at) throw new Error('未找到待发布标签事件');
  if (queued.created_at >= release.published_at) return { skip: '保留本版发布后新加的待发布' };

  // Only our own interrupted add-then-remove transition may leave two statuses to repair.
  for (const name of statuses(issue)) {
    if (name === '待发布') continue;
    const added = last.get(name);
    if (!sent || !['待复测', '待跟进'].includes(name) || added?.event !== 'labeled' ||
        added.actor?.login !== 'github-actions[bot]' || added.created_at < sent.created_at) {
      return { skip: '保留其他跟进状态' };
    }
  }
  return { issue };
}

async function notify(github, repo, number, release, description, send) {
  const api = github.rest.issues;
  const target = { ...repo, issue_number: number };
  const tag = release.tag_name;
  const marker = '<!-- wecom-retest:' + tag + ' -->';
  const comments = await github.paginate(api.listComments, { ...target, per_page: 100 });
  const sent = comments.find(c => c.user?.login === 'github-actions[bot]' && c.body?.includes(marker));
  const { issue, skip } = await queuedIssue(github, target, release, sent);
  if (skip) return skip;
  if (sent) {
    const replied = comments.some(c => c.user?.id === issue.user.id && c.id > sent.id);
    const state = replied || statuses(issue).includes('待跟进') ? '待跟进' : '待复测';
    if (send) await setStatus(api, repo, issue, state);
    return '已通知，' + (send ? '补齐' : '拟补齐') + state;
  }

  const filename = packageName(issue, description, tag.slice(1));
  if (!uploaded(release, filename)) throw new Error('待上传 ' + filename);
  if (!send) return '预览';
  const body = [
    '[' + tag.slice(1) + '](' + release.html_url + ') 已发布。', description,
    '麻烦更新后按原来的操作试一下，看看问题是否还会出现。', marker,
  ].join('\n\n');
  await api.createComment({ ...target, body });
  const after = await queuedIssue(github, target, release);
  if (after.skip) return '已通知，' + after.skip;
  await setStatus(api, repo, after.issue, '待复测');
  return '已通知';
}

async function handleRelease(github, repo, tag, send) {
  if (send && !tag) throw new Error('请选择正式版标签');
  const { release, items, waiting } = await candidates(github, repo, tag);
  const rows = [];
  const failed = [];
  for (const { number } of waiting) {
    const description = items.get(number);
    let result = '无对应条目';
    try {
      if (description) result = await notify(github, repo, number, release, description, send);
    } catch (error) {
      failed.push(number);
      console.error('#' + number, error.message);
      result = '失败，见日志';
    }
    rows.push(['#' + number, result, description || '']);
  }
  console.log(release.tag_name, '关联条目', items.size, '待发布', rows.length, send ? '发送' : '只读预览');
  return { tag: release.tag_name, rows, failed };
}

module.exports = { handleRelease, releaseItems, waitForUploads };
