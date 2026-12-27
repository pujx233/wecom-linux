# 私有 Xlib 的输入法回调修复

快速输入后立即切换焦点时，IBus 候选框可能已经显示“你好”，Wine 输入上下文（HIMC）里却仍是“你哈”。此时输入框失去焦点，应用就会提交旧词。

## 回调顺序

Xlib 在 `XSetICValues` 和 `XResetIC` 等待同步应答时，将输入法回调暂存在输入上下文（IC）的队列里。原实现清除 `waitCallback` 后，要等到另一个回调到达才处理队列。如果用户立即切换焦点，最后一次选词可能还没送到 Wine。

[补丁](pending-callbacks.patch)在解析同步结果、清理临时缓冲后立即派发排队的回调。

- 派发前先移除队首。回调重入时，新回调排到队尾，保持先进先出。
- 若回调销毁 IC，销毁路径释放剩余队列。派发方检查栈上的生存标记，停止访问已销毁的 IC。
- 没有排队的回调仍可直接派发，无需分配队列节点。

## 构建与使用范围

[完整构建](../../UBUNTU.md#准备构建材料)会自动编译私有 Xlib。[构建脚本](build.py)核对 Ubuntu `2:1.8.13-1ubuntu0.1` 两份源文件的 SHA-256，依次应用发行版的九项补丁和本项目补丁。

单独编译需要 Python 3、tar、C 编译器、make、patch、pkg-config、strip、Xorg 协议头、xtrans 和 libxcb 开发文件。在 `patches/xlib/` 目录中运行以下命令，`--output` 指向尚不存在的目录。

```sh
python3 build.py --output /absolute/new-output
```

默认从 Ubuntu 下载源码。若已有 `libx11_1.8.13.orig.tar.gz` 和 `libx11_1.8.13-1ubuntu0.1.diff.gz`，可加 `--archives /absolute/xlib-archives` 指定存放这两个文件的目录。

输出目录中的 `libX11.so.6` 供[装配器](../../packaging/assemble-wine.py)放入私有 Wine 的 `lib` 目录，`build.json` 记录源码、补丁和生成库的指纹。`winex11.so` 通过 `$ORIGIN/../..` 查找该库，系统 Xlib 和桌面全局库路径保持不变。

随 DEB 提供的 `libX11-wecom-source.tar.zst` 保存对应源码和发行版许可。[回调专项](../../tests/run-xim-callbacks.py)检查协议队列、重入和销毁。
