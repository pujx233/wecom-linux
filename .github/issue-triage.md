# Issue 处理

先看[需要跟进的问题][inbox]，优先排查桌面会话退出、企业微信卡死、升级后无法启动等故障。
按桌面、会话和触发操作核对[已有记录](../docs/issue-review.md)与[实机清单](../tests/REAL-CLIENT.md)。

## 新反馈

新建 Issue 时，[分类脚本](scripts/issue-triage.cjs)按功能、桌面和会话类型补标签。
编辑标题或正文后，机器人会重新分类，只撤回自己加过的标签，保留人工添加和移除的分类。
标题已写明操作时，正文只有截图或「如题」也可以正常分类。需要补充信息时，由维护者询问具体缺少的内容。

看到 [`相似候选`][matches] 时，打开 [Issue similarity][similarity] 中对应编号的运行摘要。
新建或编辑 Issue 时，机器人对比编号更小的开放和已关闭问题。摘要列出相似问题的链接、状态和命中位置。
如果只涉及窗口遮挡或切换困难，摘要会单列排查线索，不加候选标签。查重不会发评论、合并或关闭问题。
相似现象可能发生在不同桌面，也可能是修复后的回归。判断是否重复前，先核对操作、版本和验证范围。

## 状态流转

在 Issue 右侧的 Labels 中选择一个状态。机器人按标签事件确认最新选择，移除其他状态，保留功能和环境标签。
状态变更、分类和复测通知共用写入队列。延迟处理的旧回复不会确认之后提出的复测或补充请求。

| 状态 | 何时使用 | 后续处理 |
| --- | --- | --- |
| 待补充 | 维护者已提出具体问题 | 提交者回复或编辑正文后转为待跟进 |
| 待发布 | 维护者希望发版后邀请原作者复测 | 版本匹配且通知成功后转为待复测 |
| 待复测 | 已提供可用安装包，请提交者复测 | 提交者回复后转为待跟进 |
| 待跟进 | 有新反馈需要维护者判断 | 核对复测结果，决定继续排查或关闭 |

## 发版与复测

1. 发布前给需要通知的开放 Issue 加上 `待发布`。在发布标签对应的 [CHANGELOG.md](../CHANGELOG.md) 中，
   用 `## 5.0.13.8035-13` 这样的版本标题，每条更新用 `- ` 开头，行末附本仓库的 Issue 链接。
2. 需要指定复测操作或补充未列入变更日志的环境时，在 GitHub Release 描述中单独写一行，
   例如 `- 复测 #34 请在 KDE X11 下最小化主窗口，再单击任务栏图标，检查能否恢复。`。这行内容优先于变更日志。
3. 上传对应的安装包，发布正式版。`v` 后的版本号须与变更日志一致。默认检查 `com.qq.wecom.spark_<版本>_amd64.deb`。
   如果标题、安装包版本、使用场景、希望怎么改或本版复测内容包含 AppImage，检查 `WeCom-<版本>-x86_64.AppImage`。

[Issue release][release] 只处理最新正式版。首次通知要求本版有对应条目，当前只有 `待发布` 一个跟进状态，
且最后一次添加时间早于发布时间。发布后才加的 `待发布` 留给后续版本。已关闭、已锁定的问题和 PR 均跳过。
评论包含 Release 链接和本次改动或指定的复测操作。

发布时机器人最多等 5 分钟确认所需安装包上传完成。某个包缺失或某条通知失败时，继续处理其他问题，
在摘要中列出失败项，并将本次运行标为失败。附件就绪后，在 **Issue release → Run workflow** 选择
`main`，填入正式版标签。默认仅预览，勾选发送后才补发。更新通知脚本时也会自动预览最新正式版。
同版通知已经发出但标签更新中断时，重跑只补状态。原作者已回复的转为 `待跟进`，否则转为 `待复测`。

## 工作流和验证

仓库变量 `ISSUE_TRIAGE_ENABLED` 设为 `true` 时启用上述工作流。更新主分支的机器人脚本或工作流时，
[Issue triage][triage] 运行单测并初始化状态、会话和相似候选标签。在该工作流手动填写截止编号，可为历史开放问题补分类，
不会补发评论或修改跟进状态。

查重在 GitHub Actions 上运行 [BGE 中文模型](https://huggingface.co/BAAI/bge-small-zh-v1.5)。
[下载脚本](scripts/issue-model.sh)固定 ONNX 版本，每次加载前校验文件，包括从缓存恢复的文件。
[查重脚本](scripts/issue-similarity.py)分别比较标题和最多五条症状描述，按最相似的一对文本打分。
识别出控件、操作或故障表现冲突时排除该对。通常要求相似度至少 0.80，明确匹配操作或对象且故障表现相同时，
可放宽到 0.72。每条最多展示三个候选。

手动运行 **Issue similarity** 时填入编号可查看单条，填 0 回放全部。手动查询和推送回放均只读。
模型作业只有读取权限。新建或编辑时，独立作业核对标题和正文仍与查重时一致后才更新候选标签。
模型下载或推理失败不影响分类和复测通知。

在仓库根目录运行以下命令检查分类和通知，预览数据按需替换为完整的 GitHub REST Issue 列表。

```sh
node --test .github/scripts/issue-*.test.cjs
curl -fsSL 'https://api.github.com/repos/pujx233/wecom-linux/issues?state=all&per_page=100' |
  node .github/scripts/issue-triage.cjs
```

[inbox]: https://github.com/pujx233/wecom-linux/issues?q=is:open+is:issue+-label:待发布+-label:待补充+-label:待复测
[matches]: https://github.com/pujx233/wecom-linux/issues?q=is:open+is:issue+label:相似候选
[triage]: https://github.com/pujx233/wecom-linux/actions/workflows/issue-triage.yml
[similarity]: https://github.com/pujx233/wecom-linux/actions/workflows/issue-similarity.yml
[release]: https://github.com/pujx233/wecom-linux/actions/workflows/issue-release.yml
