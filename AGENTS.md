# 仓库文档与维护约定

## 文档分工
- `README.md`：项目简介、当前版本能力、已知限制与安装入口。
- `UBUNTU.md`：用户目录、环境变量、DPI/locale 配置及 Wine/DEB 构建说明。
- `CHANGELOG.md`：按公开里程碑版本记录变更摘要。
- `docs/design-notes.md`：按子系统沉淀长期有效的设计原理、约束与已证伪方案。
- `patches/wine/README.md`：Wine 11.20 累计补丁的当前架构与构建入口。
- `tests/README.md` 与 `REAL-CLIENT.md`：自动化与实机回归的运行方式和场景清单。
- `packaging/release.json`：构建和校验脚本消费的纯指纹与版本清单，不放审计声明字段。
- `packaging/validation.json`：仅记录当前版本的验证摘要；发版时直接覆写，不向同一文件追加历史版本。

## 源码目录

- `runtime/` 保存运行脚本、桌面入口和配置，打包时保留已安装路径。
- `helpers/` 保存辅助程序源码与构建脚本。独立启动器直接使用 `runtime/compat/` 的已构建组件。
- `patches/` 按 Wine、Xlib、CEF 分目录，`patches/wine/upstream/` 保存单独审阅的补丁。
- `packaging/` 保存装配程序、指纹与材料清单，`tests/` 保存回归。
- `extras/` 保存可选宿主补丁，由源码仓库单独提供。

## 写作风格
- 面向用户与维护者，一律使用**当前态、客观陈述句**，不按历史 RC 编号追加流水账。
- 直接写清“做了什么、边界是什么、还缺什么”，不写“没有增加延时/硬编码/未修改宿主/负例不计为通过/未发送消息”等防御性排比。
- 历史版本的完整测试与排查档案归 Git 历史和 GitHub Release 附件，不长期堆积在当前工作区或随新 DEB 重复打包。
