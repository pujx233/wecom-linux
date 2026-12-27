# Issue 处理

从[需要跟进的问题](https://github.com/pujx233/wecom-linux/issues?q=is:open+is:issue+-label:待补充+-label:待复测)中优先排查桌面会话退出、企业微信卡死、升级后无法启动等问题。按桌面、会话类型和触发操作核对[已有记录](../docs/issue-review.md)，必要时在[实机清单](../tests/REAL-CLIENT.md)中查找复现步骤。

## 分类与跟进

| 情况 | 机器人处理 | 维护者跟进 |
| --- | --- | --- |
| 新反馈 | 从标题和表单识别功能、桌面和故障类型，添加对应标签 | 核对是否有相同环境和复现步骤 |
| 信息不全 | 对符合条件的故障标记 `待补充`，只询问缺少的内容 | 根据补充信息复现，功能建议无需补齐系统信息 |
| 现象相近 | 最多列出两条标题中症状相同的开放 Issue | 比较触发条件，再决定是否合并 |
| 附带解决方案 | 按标题标记 `附修复建议` | 对照修复前后的表现，验证方案 |
| 已有修复包 | 不自动关闭 Issue | 贴出版本、下载链接和需要复测的操作，标记 `待复测` |

提交者回复后，机器人移除 `待补充` 和 `待复测`。提交者编辑正文补齐信息时，只移除 `待补充`。

在报告环境或等价环境按原步骤复测通过后，注明版本和结果，再关闭 Issue。只在其他桌面验证过时，写清实际环境和还需复测的步骤。

## 本地预览

在仓库根目录运行以下命令。[分类脚本](scripts/issue-triage.cjs)从标准输入读取 GitHub 返回的列表，忽略 PR，输出拟添加的标签和回复，不写入 GitHub。

```sh
node --test .github/scripts/issue-triage.test.cjs
curl -fsSL 'https://api.github.com/repos/pujx233/wecom-linux/issues?state=all&per_page=100' |
  node .github/scripts/issue-triage.cjs
```

## 自动处理与历史反馈

[问题反馈](ISSUE_TEMPLATE/1-bug.yml)和[功能建议](ISSUE_TEMPLATE/2-feature.yml)表单随默认分支生效。分类脚本按字段标题读取正文，改名时需同步检查脚本中的匹配条件。

仓库变量 `ISSUE_TRIAGE_ENABLED` 设为 `true` 后，[Issue triage](workflows/issue-triage.yml) 工作流使用 GitHub Actions 自带的令牌创建缺少的标签、标记问题并按需回复。日常触发只处理当前 Issue，查找相似问题时最多读取最近 100 条开放记录。已有评论或标记为 `待复测` 的问题不再收到自动回复。

要补处理历史反馈，在 Actions 中打开 **Issue triage**，选择 `main` 分支，点击 **Run workflow**，填入截止编号。工作流会分页读取该编号及以前的问题，只处理用户提交、仍开放且未锁定的 Issue。重复执行时只补缺少的标签，已有评论的问题不会收到重复回复。
