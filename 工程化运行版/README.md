# MSU2 / MSU2_MINI USB 屏幕助手（工程化运行版）

基于社区留存的**官方原始源码** `MSU2_MINI_DemoV1.6_Output.py`（对应你提供的 `MSU2_MINI_DemoV1.6.exe`）整理，修复已知 bug、补齐入口，可直接运行。

## 运行

```bash
# 1. 安装依赖（Python 3.8+，建议 3.10/3.11）
pip install -r requirements.txt

# 2. 连接硬件后运行（需接入 MSU2/MSU2_MINI 屏幕，串口 19200 8N1）
python msu2_screen.py
```

> 本程序是 **Windows 桌面上位机**：需要图形界面（tkinter）和物理/虚拟串口。无屏幕时也能打开界面，但状态栏会显示「设备未连接」。

## 相较官方原版的改动

| # | 位置 | 原版问题 | 修复 |
|---|------|----------|------|
| 1 | `Get_MSN_Device` 握手解码 | `recv.decode("gbk")` —— gbk 是变长编码，握手靠 `ord(recv[n])` 逐字节判断，混入非 ASCII 字节会索引错位或抛 `UnicodeDecodeError` | 改用 `latin-1` + `errors="replace"`，字节与字符一一对应，永不抛异常 |
| 2 | `Get_MSN_Device` 二次应答 | `SER_Read().decode("gbk")` —— 串口异常时 `SER_Read()` 返回整数 `0`，直接 `.decode()` 崩溃；且未校验长度就访问 `recv[0..5]` | 先判 `0` 与 `len < 6`，再解码 |
| 3 | 程序入口 | 末尾裸写 `Thread.start()` + `while(1)`，`import` 模块即启动线程/死循环 | 包进 `main()`，加 `if __name__ == "__main__"` 保护 |
| 4 | 主循环 | `while(1)` 无休眠，空转占满一个 CPU 核 | 循环末尾 `time.sleep(0.01)` |
| 5 | 线程退出 | 原版 `Thread.stop()` 标准库不存在（被 `except` 吞掉） | 改为 `getattr(th, 'stop', None)` 兼容写法并注释说明 |
| 6 | 模块级硬件信息采集 | `psutil.sensors_battery()` 在无电池机器/容器抛 `FileNotFoundError`；`cpu_freq()` 可能为 `None` | 整段加容错降级，无电池/无频率也能正常启动 |

**其余 60 个函数经字节码逐指令比对，与官方原版完全一致**，未改动任何业务逻辑。已实测：模块可正常 `import`、**不自动启动线程**（`__main__` 保护生效）。

## 已知限制（非 bug，属原设计）

- `Thread1.stop()` / `Thread2.stop()`：标准 `threading.Thread` 无此 API，工程版做了兼容处理；真正确认退出依赖 `sys.exit()`。
- `screen capture` 使用 `pyautogui.screenshot()`，多显示器/DPI 缩放下坐标可能需按实际调整（`Show_X/Show_Y/Show_W/Show_H`）。
- 字库/图片烧录使用 `gb2312` 编码，中文路径或特殊字符需留意。
- 串口协议命令字（0x00/0x02/0x03/0x04/0x08 等）见各 API 函数内的 `bytearray`，详见同目录研究报告。

## 音乐播放器（v2.6.0）

`machine_model==6` 为音乐页，读取 PC 上正在播放的曲目投屏到小屏：

- **SMTC 优先**：通过 Windows 系统媒体会话读取网易云/QQ音乐的歌名、歌手、专辑、封面、进度、播放状态；读不到时自动用**网易云窗口标题兜底**（后台窗口也可读）。
- **三子页**（音乐页内切换）：
  - ① 唱片页：大黑胶 + 中心封面 + 歌名歌手，**播放时唱片旋转、暂停即停**；
  - ② 播放页：仿网易云播放界面（左黑胶、右歌名/歌手/三行歌词、底部进度条）；
  - ③ 沉浸歌词页：顶部歌名歌手 + 中间大歌词滚动。
- **切换**：自动轮播（2~60 秒可调）+ 手动"下一个"按钮 + 三个子页直选；横向滑动 + 淡入淡出动画。
- **歌词**：SMTC 协议不含歌词，歌词来源优先级为 `lyrics/`（手动放 `歌名.lrc`）→ `lyrics_cache/`（自动下载缓存）→ 网易云官方接口（下载一次后缓存）。设置页提供 ±0.5 秒歌词校准（按歌曲记忆）。
- **封面**：SMTC 封面 → `covers_cache/` → 官方接口下载，搜索 ID 一次同时供歌词与封面使用。
- 相关控制都在「设置」页的"音乐播放器"分区；缓存目录可一键打开。

## 来源与授权

源码来自 GitHub `5shekel/msu2_mini` 仓库留存的官方原版（店主提供版）。官方 Gitee 仓库 `mo-li-gong/msu2-series-usb-screen` 标注 GPL-2.0 但未实际上传源码。商用授权请自行评估。
