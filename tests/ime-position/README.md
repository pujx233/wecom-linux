# 输入法位置回归

聊天时出现候选框跳动、遮挡文字或跨屏后停在原屏，先区分应用指定的位置、IBus 收到的坐标和实际面板位置。
隔离组使用空白 Wine 用户目录和独立的 Mutter、XWayland 与 IBus 会话。实际编辑框切换见[实机清单](../REAL-CLIENT.md#基础功能)。

| 检查目标 | [统一入口](../README.md#统一入口)选组 |
| --- | --- |
| 换字体、同位置重建插入符、切换编辑区及未配置的窗口类 | `--case ime-caret` |
| IBus 收到的 `SetCursorLocation` 与预期物理坐标 | `--case ime-192`，显式候选位置用 `--case ime-candidate`，双屏用 `--case ime-mixed` |
| Rime 实际候选框与插入符的位置 | `--rime --case ime-rime`，在双屏间移动窗口时不补发按键 |
| 跨进程输入和调用编号 | [run-process.py](run-process.py) 对应 `ime-process-*` 组。同架构属于正式级别，跨架构需 `--level development` |

## 运行

在 `tests/ime-position/` 中单独核对位置请求。除[窗口测试依赖](../frame-composition/README.md#运行)外，还需要 IBus、`dbus-monitor`、X11 库和对应架构的 MinGW。

```sh
python3 run-isolated.py --runtime /absolute/wine --output /absolute/new-qa \
  --name pm192 --dpi 192 --awareness pm
```

使用空目录或带 `.wecom-ime-tests` 标记的输出目录。每个 `--name` 对应独立的运行库、用户目录和同名 JSON 报告，不可重名。
`--driver` 和 `--core` 默认取自 `--runtime`，也可指定配套组件。报告记录运行库、驱动、wineserver、IMM32 和测试程序的指纹，并核对实际加载的模块。

| 参数 | 作用 |
| --- | --- |
| `--dpi 96`、`--dpi 192` | 选择普通或高 DPI，默认 192 |
| `--bits 32`、`--bits 64` | 选择 Windows 架构及对应的 IMM32，默认 64 位 |
| `--awareness pm`、`system`、`unaware` | 分别使用逐显示器感知、系统感知和不感知 DPI 的应用。最后一种检查 96 DPI 坐标到高 DPI 窗口的转换 |
| `--frame 0` | 以普通 X11 窗口对照共享外框 |
| `--preedit position` | 由输入法服务绘制预编辑文字，保留插入点的顶边坐标。默认为 `callbacks` |
| `--mixed-scale` | 使用 100% 和 200% 双屏，增加六项跨屏移动和定位检查 |
| `--candidate` | 检查显式候选位置、排除区域和移动后的定位 |

## 请求语义

默认 31 项操作覆盖插入符移动、换行、24 和 48 单位高度、组合区定位、最大化、还原、移动、切换焦点和销毁插入符。
`CreateCaret`、`SetCaretPos`、`ShowCaret` 均须成功。显式定位请求由公开 IMM32 接口进入 `win32u`。

| 定位方式 | 预期结果 |
| --- | --- |
| `CFS_RECT` | 按 `rcArea` 左上角定位。两项对照故意让 `ptCurrentPos` 与左上角不同 |
| `CFS_POINT`、`CFS_FORCE_POSITION` | 使用 `ptCurrentPos`。在 `callbacks` 模式下，插入符与焦点属于同一窗口和输入线程时，加上插入符的实际高度。失效或无关的插入符不改变传入位置 |
| `CFS_CANDIDATEPOS` | 按指定点定位，即使插入符与指定点重合，也不附加插入符高度 |
| `CFS_EXCLUDE` | 候选框按排除区域底边定位 |

组合位置与插入符位置可以先后更新。两种顺序都要保留调用方的新坐标，不能沿用旧插入符的位置。
逐次检查 IBus 通知，防止只比较最后一次而漏掉换行或连续输入时的跳动。

在 `callbacks` 模式下，显式候选位置随输入上下文保存。组合位置或插入符更新不能覆盖它。
`--candidate` 还检查不同插入点、临时 1 像素插入符、销毁插入符、第四个候选列表和通知重入。
新建 HIMC 没有候选请求时使用插入符。未关联的上下文可以保存请求，但不得改变当前输入框的位置。恢复旧 HIMC 后应重新使用它保存的位置。
组合区参数见 [COMPOSITIONFORM](https://learn.microsoft.com/windows/win32/api/imm/ns-imm-compositionform)。

## 坐标判定

1. 用 `ClientToScreen` 和 `LogicalToPhysicalPointForPerMonitorDPI` 换算应用坐标，用 `XTranslateCoordinates` 获取 X11 客户区原点，另用 `XGetGeometry` 读取原生尺寸。
2. 取 `GetDpiForWindow` 和显示器的实际 DPI，按 `MulDiv` 的舍入规则把正尺寸换到相同逻辑精度。移动、最大化、还原和跨屏时，若首次应用快照与原生尺寸不同，保留该快照，最多再读 5 秒。只读取新状态，不重复原操作。
3. 比较 IBus 通知和预期物理坐标。移动时允许先后报告旧、新原点，最终位置必须精确相等。在同一原点连续更新时，通知不能在不同高度间切换。

报告保留原始 Win32 坐标、原生预期、原点、尺寸及 DPI 比例。尺寸持续不一致或坐标错误均判失败，检查退出码及报告的 `passed` 字段。
输入法面板到达屏幕边缘时能否翻转，需在真实客户端中观察。
