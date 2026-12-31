'use strict';

const areas = {
  '窗口与缩放': /窗口|主界面|标题栏|资料卡|外框|最大化|最小化|工作区|锁屏|缩放|DPI|界面过大|big ui/i,
  '消息提醒': /消息.{0,12}(提醒|通知|闪)|托盘图标|桌面通知|通知横幅/,
  '会议与截图': /会议|截[图屏]|共享屏幕|屏幕共享/,
  '内置邮件': /邮件|WeMail/i,
  '输入法': /输入法|拼音|候选框|选字|fcitx|ibus/i,
  '文件与微盘': /文件|微盘|剪贴板|另存为/,
  '安装与升级': /安装失败|无法安装|升级失败|无法启动|启动失败|依赖缺失/,
  '性能': /CPU|内存占用|内存泄漏|卡顿/i,
  '崩溃与卡死': /崩溃|死锁|活锁|卡死|闪退|会话被注销|crash/i,
};

const labelColors = {
  ...Object.fromEntries(Object.keys(areas).map(name => [name, 'C5DEF5'])),
  '崩溃与卡死': 'FFB3AC',
  '附修复建议': 'BFDADC',
  '待补充': 'FBCA04',
  '待复测': 'C2E0C6',
  GNOME: 'D4C5F9', KDE: 'D4C5F9', Xfce: 'D4C5F9',
};

const desktop = /\b(GNOME|KDE|Plasma|Xfce)\b/i;
const distro = /ubuntu|debian|fedora|\barch|manjaro|nixos|mint|opensuse|deepin|uos|kylin|麒麟|统信/i;

function formFields(body) {
  const fields = new Map();
  for (const section of body.split(/^### /m).slice(1)) {
    const [label, ...lines] = section.split(/\r?\n/);
    const value = lines.join('\n').trim();
    if (value && value !== '_No response_') fields.set(label.trim(), value);
  }
  return fields;
}

function needsInfo(title, body, fields) {
  const text = title + '\n' + body;
  if (!fields.has('安装包版本') && !/\d+\.\d+\.\d+\.\d{3,}/.test(text)) return true;
  if (!fields.has('发行版和桌面环境')) {
    if (!distro.test(text)) return true;
    if (!desktop.test(text) && !/niri|sway|hyprland|cinnamon|lxqt|dde/i.test(text)) return true;
  }
  if (!fields.has('会话类型') && !/wayland|\bx11\b|xorg/i.test(text)) return true;
  const steps = fields.get('怎么操作会出现问题') ?? (fields.has('安装包版本') ? '' : body);
  const description = steps.replace(/<img\b[^>]*>|!\[[^\]]*\]\([^)]*\)/gi, '').trim();
  return /^(rt|如题|同上|见图|如图)?[。.!！]*$/i.test(description);
}

function eligible(issue) {
  return !issue.pull_request && !issue.locked && issue.state === 'open' && issue.user.type === 'User';
}

function triage(issue) {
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

  const environment = fields.get('发行版和桌面环境') ?? title + '\n' + body;
  const match = environment.match(desktop);
  if (match) {
    const names = { gnome: 'GNOME', plasma: 'KDE', kde: 'KDE', xfce: 'Xfce' };
    labels.add(names[match[1].toLowerCase()]);
  }

  const solution = !request && /修复方案|解决方案|附补丁/.test(title);
  if (solution) labels.add('附修复建议');
  if (bug && !solution && !issue.comments && !existing.has('待复测') && needsInfo(title, body, fields)) {
    labels.add('待补充');
  }
  return { labels: [...labels].filter(name => !existing.has(name)) };
}

async function ensureLabels(api, repo, labels) {
  const { data } = await api.listLabelsForRepo({ ...repo, per_page: 100 });
  const known = new Set(data.map(label => label.name));
  for (const name of [...labels, '待复测']) {
    if (known.has(name) || !labelColors[name]) continue;
    try {
      await api.createLabel({ ...repo, name, color: labelColors[name] });
    } catch (error) {
      // Two new issues can request the same label concurrently.
      if (!error.response?.data?.errors?.some(item => item.code === 'already_exists')) throw error;
    }
  }
}

async function handleIssue(github, context) {
  const api = github.rest.issues;
  const repo = context.repo;
  const target = { ...repo, issue_number: context.issue.number };
  const { data: issue } = await api.get(target);
  if (!eligible(issue) || issue.user.id !== context.payload.sender.id) return;

  if (context.payload.action !== 'opened') {
    const waiting = issue.labels.map(label => label.name).filter(name => name === '待补充' || name === '待复测');
    for (const name of waiting) {
      if (context.eventName === 'issues') {
        if (name !== '待补充' || !context.payload.changes?.body) continue;
        const body = issue.body ?? '';
        if (needsInfo(issue.title, body, formFields(body))) continue;
      }
      await api.removeLabel({ ...target, name });
    }
    return;
  }

  await applyTriage(api, repo, issue);
}

async function applyTriage(api, repo, issue) {
  const { labels } = triage(issue);
  if (!labels.length) return '无变更';
  await ensureLabels(api, repo, labels);
  const target = { ...repo, issue_number: issue.number };
  if (labels.includes('待补充')) {
    // Avoid marking a report as waiting if someone just replied or edited it.
    const { data: latest } = await api.get(target);
    if (!eligible(latest) || latest.comments || latest.updated_at !== issue.updated_at) return '跳过';
  }
  await api.addLabels({ ...target, labels });
  return '只加标签';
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
      const { data: issue } = await api.get({ ...repo, issue_number: item.number });
      if (eligible(issue)) action = await applyTriage(api, repo, issue);
    }
    result[action].push(item.number);
    console.log('#' + item.number, action);
  }
  return result;
}

module.exports = { handleIssue, handleHistory, triage };

// Local replay reads a GitHub REST issue list from stdin and never calls the GitHub client.
if (require.main === module) {
  const issues = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
  const preview = issues.filter(issue => !issue.pull_request).map(issue => ({
    number: issue.number, state: issue.state, ...triage(issue),
  }));
  console.log(JSON.stringify(preview, null, 2));
}
