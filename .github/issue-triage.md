# Issue 处理

平时看[需要跟进的问题](https://github.com/pujx233/wecom-linux/issues?q=is:open+is:issue+-label:待补充+-label:待复测)。
优先看桌面会话退出、企业微信卡死、升级后无法启动等影响使用的问题。

| 情况 | 处理方式 |
| --- | --- |
| 新问题 | 机器人按功能和桌面环境打标签。信息够用时直接排查。 |
| 缺复现信息 | 机器人加 `待补充`，只问缺少的内容。已有评论时跳过自动回复。 |
| 现象相近 | 机器人最多列出两条相似的开放 issue。维护者核对触发条件和环境后再决定是否合并。 |
| 反馈附带方案 | `附修复建议` 表示提交者提供了方案，仍需验证。 |
| 有可供复测的安装包 | 维护者贴出版本、下载链接和要复测的操作，标记 `待复测`。 |
| 提交者有新回复 | 机器人移除 `待补充` 和 `待复测`，由维护者判断是否解决。编辑正文补齐信息也会移除 `待补充`。 |

在报告的环境或等价环境按原步骤复测通过后，注明版本和验证范围，再关闭 issue。
如果只在其他桌面上验证过，保留原环境的复测要求。机器人不会自动关闭 issue。

## 本地预览

在仓库根目录运行以下命令。脚本从标准输入读取 GitHub REST API 的 issue 列表，输出拟新增的标签和回复。

```sh
node --test .github/scripts/issue-triage.test.cjs
curl -fsSL 'https://api.github.com/repos/pujx233/wecom-linux/issues?state=all&per_page=100' |
  node .github/scripts/issue-triage.cjs
```

## 启用范围

表单随默认分支生效。只有仓库变量 `ISSUE_TRIAGE_ENABLED` 为 `true` 时，
[工作流](workflows/issue-triage.yml)才会通过 GitHub Actions 自带的令牌创建缺少的标签、标记新 issue 和回复。
机器人按标题中的具体症状匹配最近 100 条开放记录里的 issue，忽略 PR。功能建议跳过环境补问。
日常触发只处理当前 issue。要补处理历史反馈，在 Actions 的 Issue triage 页面选中 `main`，
点击 `Run workflow`，填入截止编号。机器人会检查该编号及之前的所有 issue，跳过已关闭和已锁定的问题。
重复执行只补缺少的标签，已有评论的 issue 不会再收到自动回复。分类和回复规则见[处理脚本](scripts/issue-triage.cjs)。
