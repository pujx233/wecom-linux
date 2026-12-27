# 会议组件的授权接口回归

WeMeet 3.26.511.637 的 `wemeet_platform.dll` 静态导入 `slwga.dll!SLIsGenuineLocal`。缺少该模块时，会议组件无法加载。
Wine 补丁提供 PE 模块和公开类型，未实现 Windows 激活或正版验证服务。

[正式回归](../README.md#统一入口)的 `software-licensing` 组用一次性 Wine 用户目录运行 [slwga.c](slwga.c)，检查 32 位和 64 位模块的导出及调用约定。
参数有效时应返回 `E_NOTIMPL`，必填参数为空时应返回 `E_INVALIDARG`。两种情况都应保留输出参数和 `LastError`。

在 `tests/software-licensing/` 中单独运行。

```sh
python3 run.py --runtime /absolute/package/wine --output /absolute/new-result
```

开发时加 `--module-dir /absolute/build/dlls/slwga` 可直接测试两种架构的构建产物。
接口定义见 [SLIsGenuineLocal](https://learn.microsoft.com/windows/win32/api/slpublic/nf-slpublic-slisgenuinelocal)。实际创建和结束快速会议见[实机清单](../REAL-CLIENT.md#会议与共享)。
