'use strict';

const areas = {
  '窗口与缩放': /窗口|主界面|标题栏|资料卡|外框|最大化|最小化|工作区|锁屏|缩放|DPI|界面过大|big ui|预览.{0,16}顶层|快捷键.{0,12}呼出/i,
  '消息提醒': /消息.{0,12}(提醒|通知|闪)|托盘图标|桌面通知|通知横幅/,
  '会议与截图': /会议|截[图屏]|共享屏幕|屏幕共享/,
  '内置邮件': /邮件|WeMail/i,
  '输入法': /输入法|拼音|候选框|选字|fcitx|ibus/i,
  '文件与微盘': /文件|微盘|剪贴板|另存为/,
  '安装与升级': /安装失败|无法安装|升级失败|无法启动|启动失败|依赖缺失/,
  '性能': /CPU|内存占用|内存泄漏|卡顿/i,
  '崩溃与卡死': /崩溃|死锁|活锁|卡死|闪退|会话被注销|crash/i,
};

const statusColors = {
  '待补充': 'FBCA04',
  '待发布': 'BFD4F2',
  '待复测': 'C2E0C6',
  '待跟进': 'FFD8B5',
};

const categoryColors = {
  bug: 'D73A4A',
  ...Object.fromEntries(Object.keys(areas).map(name => [name, 'C5DEF5'])),
  '崩溃与卡死': 'FFB3AC',
  '附修复建议': 'BFDADC',
  GNOME: 'D4C5F9', KDE: 'D4C5F9', Xfce: 'D4C5F9',
  X11: 'D4C5F9', Wayland: 'D4C5F9',
};

const labelColors = { ...categoryColors, ...statusColors, '相似候选': 'BFDADC' };
const desktopNames = { gnome: 'GNOME', plasma: 'KDE', kde: 'KDE', xfce: 'Xfce' };
const bot = 'github-actions[bot]';

function formFields(body) {
  const fields = new Map();
  for (const section of (body ?? '').split(/^### /m).slice(1)) {
    const [label, ...lines] = section.split(/\r?\n/);
    const value = lines.join('\n').trim();
    if (value && value !== '_No response_') fields.set(label.trim(), value);
  }
  return fields;
}

function eligible(issue) {
  return !issue.pull_request && !issue.locked && issue.state === 'open' && issue.user.type === 'User';
}

function triage(issue, automatic = new Set()) {
  if (!eligible(issue)) return { labels: [] };
  const { title } = issue;
  const body = issue.body ?? '';
  const fields = formFields(body);
  const existing = new Set(issue.labels.map(label => label.name));
  const labels = new Set();
  const subject = title + '\n' + (fields.get('怎么操作会出现问题') ?? fields.get('希望怎么改') ?? '');
  for (const [area, pattern] of Object.entries(areas)) {
    if (pattern.test(subject)) labels.add(area);
  }
  const other = ['enhancement', 'question', 'documentation'].some(name => existing.has(name));
  const request = fields.has('希望怎么改') || /^(建议|希望|功能请求|如何|求助|经验分享)|[?？]$/.test(title);
  const problem = labels.size > 0 || fields.has('安装包版本') || /错误|失败|无法|异常/.test(title);
  const bug = !other && (existing.has('bug') || (!request && problem));
  if (bug) labels.add('bug');

  const environment = fields.get('发行版和桌面环境');
  const text = environment ? environment + '\n' + subject : title + '\n' + body;
  const desktop = text.match(/\b(GNOME|KDE|Plasma|Xfce)\b/i);
  const desktopName = desktop && desktopNames[desktop[1].toLowerCase()];
  // An extra manual environment may describe a second reporter. Keep an existing
  // automatic tag while the original report still supports it.
  if (desktopName && (automatic.has(desktopName) || !Object.values(desktopNames).some(name => existing.has(name)))) {
    labels.add(desktopName);
  }
  const session = (fields.get('会话类型') ?? text).match(/(?<![\w/-])(X11|Xorg|Wayland)(?![\w-])/i);
  const sessionName = session && (session[1].toLowerCase() === 'wayland' ? 'Wayland' : 'X11');
  if (sessionName && (automatic.has(sessionName) || (!existing.has('X11') && !existing.has('Wayland')))) {
    labels.add(sessionName);
  }
  if (!request && /修复方案|解决方案|附补丁/.test(title)) labels.add('附修复建议');
  return { labels: [...labels].filter(name => !existing.has(name)) };
}

async function ensureLabels(api, repo, labels) {
  const { data } = await api.listLabelsForRepo({ ...repo, per_page: 100 });
  const known = new Set(data.map(label => label.name));
  for (const name of new Set([...labels, ...Object.keys(statusColors)])) {
    if (known.has(name) || !labelColors[name]) continue;
    try {
      const description = name === '相似候选' ? 'Actions → Issue similarity 查看相似现象，不自动判重' : undefined;
      await api.createLabel({ ...repo, name, color: labelColors[name], description });
    } catch (error) {
      // Two new issues can request the same label concurrently.
      if (!error.response?.data?.errors?.some(item => item.code === 'already_exists')) throw error;
    }
  }
}

function statuses(issue) {
  return issue.labels.map(label => label.name).filter(name => Object.hasOwn(statusColors, name));
}

async function setStatus(api, repo, issue, name) {
  const target = { ...repo, issue_number: issue.number };
  const current = statuses(issue);
  if (!current.includes(name)) await api.addLabels({ ...target, labels: [name] });
  // Keep the issue discoverable by a release retry until every other status has been removed.
  for (const previous of current.sort((a, b) => Number(a === '待发布') - Number(b === '待发布'))) {
    if (previous !== name) await api.removeLabel({ ...target, name: previous });
  }
}

async function labelEvents(github, target) {
  const events = await github.paginate(github.rest.issues.listEvents, { ...target, per_page: 100 });
  return events.filter(e => e.event === 'labeled' || e.event === 'unlabeled').sort((a, b) => a.id - b.id);
}

// An author may reply after the notification was posted but before the bot changed the label.
async function repliedToNotice(github, target, comment, events) {
  const pending = events.findLast(e => e.event === 'labeled' && e.label.name === '待发布');
  if (!pending || pending.created_at > comment.created_at) return false;
  const comments = await github.paginate(github.rest.issues.listComments, { ...target, per_page: 100 });
  const sent = comments.findLast(c => c.user?.login === bot && c.body?.includes('<!-- wecom-retest:'));
  return sent && sent.created_at > pending.created_at && sent.id < comment.id;
}

async function handleIssue(github, context) {
  const api = github.rest.issues;
  const repo = context.repo;
  const target = { ...repo, issue_number: context.issue.number };
  const { action, label, sender, changes, comment, issue: original } = context.payload;
  if (action === 'labeled' && !Object.hasOwn(statusColors, label.name)) return;
  const events = await labelEvents(github, target);
  const { data: issue } = await api.get(target);
  if (!eligible(issue)) return;
  if (action === 'opened') return applyTriage(api, repo, issue, events);

  const current = statuses(issue);
  const active = events.filter(e => e.event === 'labeled' && current.includes(e.label.name));
  // A label added after we read the events may supersede every status we know about.
  const latest = current.every(name => active.some(e => e.label.name === name)) ? active.at(-1) : undefined;
  const status = current.length === 1 ? current[0] : latest?.label.name;
  if (action === 'labeled') {
    if (status === label.name) await setStatus(api, repo, issue, status);
    return;
  }
  if (sender.id === issue.user.id && (action === 'created' || changes?.body)) {
    const atEvent = statuses(original);
    const waiting = status === '待补充' || (status === '待复测' && action === 'created');
    const afterRequest = !latest || latest.created_at <= (comment?.created_at ?? original.updated_at);
    const publishing = status === '待发布' || (status === '待复测' && latest?.actor?.login === bot);
    if ((waiting && atEvent.includes(status) && afterRequest) ||
        (comment && atEvent.includes('待发布') && publishing && await repliedToNotice(github, target, comment, events))) {
      await setStatus(api, repo, issue, '待跟进');
    }
  }
  if (action === 'edited' && (changes?.title || changes?.body)) return applyTriage(api, repo, issue, events, true);
}

async function applyTriage(api, repo, issue, events, reclassify = false) {
  // Recompute only our own classifications. An explicit removal also counts as a maintainer decision.
  const last = new Map(events.map(e => [e.label.name, e]));
  const automatic = new Set(issue.labels.map(label => label.name).filter(name => {
    if (!reclassify || !Object.hasOwn(categoryColors, name)) return false;
    const event = last.get(name);
    return event?.event === 'labeled' && event.actor?.login === bot;
  }));
  const manual = issue.labels.filter(label => !automatic.has(label.name));
  const wanted = triage({ ...issue, labels: manual }, automatic).labels;
  const labels = wanted.filter(name => {
    const event = last.get(name);
    return !automatic.has(name) && (event?.event !== 'unlabeled' || event.actor?.login === bot);
  });
  const target = { ...repo, issue_number: issue.number };
  if (labels.length) {
    await ensureLabels(api, repo, labels);
    await api.addLabels({ ...target, labels });
  }
  const obsolete = [...automatic].filter(name => !wanted.includes(name));
  for (const name of obsolete) await api.removeLabel({ ...target, name });
  if (obsolete.length) return '重新分类';
  return labels.length ? '只加标签' : '无变更';
}

async function markSimilarity(github, context, matched) {
  if (context.eventName !== 'issues' || !['true', 'false'].includes(matched)) return;
  const original = context.payload.issue;
  const name = '相似候选';
  const api = github.rest.issues;
  const target = { ...context.repo, issue_number: original.number };
  const last = (await labelEvents(github, target)).findLast(e => e.label.name === name);
  const { data: issue } = await api.get(target);
  if (!eligible(issue) || issue.title !== original.title || (issue.body ?? '') !== (original.body ?? '')) return;
  if (last && last.actor?.login !== bot) return;
  const marked = issue.labels.some(label => label.name === name);
  if (matched === 'true' && !marked) await api.addLabels({ ...target, labels: [name] });
  if (matched === 'false' && marked && last?.event === 'labeled') await api.removeLabel({ ...target, name });
}

async function handleHistory(github, repo, through) {
  if (!Number.isSafeInteger(through) || through < 1) throw new Error('请指定有效的 issue 编号');
  const api = github.rest.issues;
  const all = await github.paginate(api.listForRepo, {
    ...repo, state: 'all', sort: 'created', direction: 'desc', per_page: 100,
  });
  const issues = all.filter(item => !item.pull_request && item.number <= through);
  const result = { '只加标签': [], '无变更': [], '跳过': [] };
  for (const item of issues) {
    let action = '跳过';
    if (eligible(item)) {
      const target = { ...repo, issue_number: item.number };
      const events = await labelEvents(github, target);
      const { data: issue } = await api.get(target);
      if (eligible(issue)) action = await applyTriage(api, repo, issue, events);
    }
    result[action].push(item.number);
    console.log('#' + item.number, action);
  }
  return result;
}

module.exports = {
  eligible, ensureLabels, formFields, handleIssue, handleHistory, labelEvents, markSimilarity,
  setStatus, statuses, triage,
};

// Local replay reads a GitHub REST issue list from stdin and never calls the GitHub client.
if (require.main === module) {
  const issues = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
  const preview = issues.filter(issue => !issue.pull_request).map(issue => ({
    number: issue.number, state: issue.state, ...triage(issue),
  }));
  console.log(JSON.stringify(preview, null, 2));
}
