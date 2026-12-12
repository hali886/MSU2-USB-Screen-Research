# MSU2 系列可编程 USB 屏幕 · 深度研究报告

> 基于官方《使用及开发指南 v1.10》与 `MSU2_MINI_DemoV1.6.exe` 上位机程序的字节码逆向分析，还原硬件架构、烧录体系、完整 API 接口与串口通信协议。
>
> 来源 1：官方 PDF（墨砺工作室） · 来源 2：Demo 程序逆向（Python 3.11 / PyInstaller）
> 文档版本 v1.10 · 2024.11.2

## 目录

- [01 · 它是什么](#01--它是什么)
- [02 · 硬件架构](#02--硬件架构)
- [03 · 固件与烧录](#03--固件与烧录)
- [04 · Demo 程序逆向分析](#04--demo-程序逆向分析)
- [05 · 完整 API 清单](#05--完整-api-清单)
- [06 · 串口通信协议](#06--串口通信协议)
- [07 · 工作流与显示模式](#07--工作流与显示模式)
- [08 · 结论与建议](#08--结论与建议)

---

## 01 · 它是什么

MSU2 是墨砺工作室（MORI ATELIERS）出品的一款**可编程 USB 副屏**——插到电脑 USB 口上，可由上位机程序驱动显示时钟、相册、动图、PC 性能监控乃至屏幕投屏，同时对外留出 I2C/SPI/UART 接口，能当一块带屏的 MCU 开发板用。官方把它定位为"电脑副屏"，但硬件本质上是一块**可直接刷写的嵌入式显示终端**。

| 关键参数 | 说明 |
|---|---|
| **CH32X033F8P6** | 主控 MCU · 沁恒 RISC-V |
| **P25D80** | 板载 Flash · 1024 KB |
| **1.54″ / 0.96″** | MSU2 / MSU2_MINI 屏幕 |

**两个来源的关系：**

PDF 是"说明书 + 部分 API 文档"；而 Demo 压缩包里其实是一个 Windows 可执行文件，逆向后发现它内嵌了**完整 Python 上位机源码**（编译成 `.pyc`），包含比官方 PDF 多得多的接口。本报告把两者合并分析。

---

## 02 · 硬件架构

### MSU2（1.54 寸版本）

| 项目 | 参数 |
|---|---|
| 屏幕 | ST7789，240×240 |
| PCB 尺寸 | 45.72 × 31 × 1 mm |
| 外壳尺寸 | 48.9 × 34.1 × 11.2 mm |
| 对外接口 | J1 USB、J2/J3 UART、JP2 I2C、JP3/JP4 SPI、J4 LCD |

### MSU2_MINI（0.96 寸版本）

| 项目 | 参数 |
|---|---|
| 屏幕 | ST7735S，160×80 |
| PCB 尺寸 | 46 × 12 × 2 mm |
| 电池座 | 板载（可 RTC/电池供电场景） |
| 对外接口 | USB、J1 LCD、JP1 I2C、JP2/JP3 排针 |

### Flash 存储规划（P25D80）

1024 KB / 256 B 每页 / 共 4096 页，10 万次擦写、常温保存 20 年。擦除与写入以**页**为单位，读取可任意指定地址与长度。从 Demo 逆向出的典型页分配：

| 页地址区间 | 用途 | 依据 |
|---|---|---|
| 0 ~ 3599 | 系统 / 动图资源区 | Demo 动图从 3600 页附近开始烧写 |
| 3600 ~ 3628 | 单色 / 彩色图片素材（如 Demo1.bin） | API 文档示例 + `show_gif` 使用 3600 |
| 3651 ~ 3778 | 英文字库 ASC64.bin（32×64，128 页） | 官方 API 示例 |
| 3699 / 3826 / 3926 | 单色图标 / 彩色背景 / 时钟背景 | 状态机中的硬编码页地址 |

> **Flash 写入铁律：** 擦除把 bit 置 1、写入只能把 1 变 0。因此写入前必须先擦除目标区域，否则数据会错乱。字库/图片 API 内部已做"先擦后写"，但直接调底层写页函数时要自行保证。

---

## 03 · 固件与烧录

### 两级固件

- **主控固件**（跑在 CH32X033F8P6 上）：用沁恒官方 **WCHISPTool** 烧录。选芯片系列 CH32X03X、型号 CH32X033F8P6、接口 USB，并**关闭 RST 引脚复位**。进入烧录模式需把芯片第 6 脚 **PC17/USB_D+** 短接到 3.3V 再上电，插入 1~3 秒后松开镊子即进入 USB 烧录模式。
- **闪存固件**（Flash_Vx.x.bin）：存放图像/字库出厂数据，更换 Flash 芯片或数据损坏时用上位机"闪存固件更新"恢复，约 10 秒完成。

```
短接 USB_D+ ↔ 3.3V → 插入 USB 上电 → 松开短接 → WCHISPTool 识别设备 → 解除代码保护 → 下载
```

### 上位机可烧录的自定义内容

| 功能 | 格式要求 | 关键约束 |
|---|---|---|
| 背景图片 / 相册图 | JPG/JPEG/BMP/PNG | 1.54″ 按 1:1 居中裁剪，0.96″ 按 2:1 居中裁剪 |
| 待机动图 | 36 张，命名 A0~A35，格式统一 | 100 ms/张切换，3.6 s 循环；建议 ≤2000×1000，缺图会卡住 |
| 字库 | 英文 ASCII 顺序 / 汉字 GB2312 编码 | 汉字建议 16×16（占 255 KB）；英文点阵宽高比 1:2 |

> 动图可借助 PotPlayer「连续截图」生成：把截图间隔设为 100 ms，可得到播放速度匹配的 A0~A35 序列。

---

## 04 · Demo 程序逆向分析

**本次重点发现：** `MSU2_MINI_DemoV1.6.exe` 是 PyInstaller 打包的 **Python 3.11 Windows GUI 程序**（PE32+，约 15 MB，含 967 个归档文件）。用 pyinstxtractor 解包后定位到主模块 `MSU2_MINI_DemoV1.6_Output.pyc`，再从字节码中提取出完整的类、函数、字符串与命令常量，还原出程序全貌。

- 程序名：界面标题为「USB屏幕助手 V1.0」
- 依赖库：`pyserial`（串口）、`psutil`（系统信息）、`pyautogui`（截屏）、`Pillow`（图像处理）、`tkinter`（界面）

### 代码结构（按职责分组）

| 分组 | 函数 / 类 | 作用 |
|---|---|---|
| 设备模型 | `MSN_Device(com,version)`、`MSN_Data(name,unit,family,data)` | 描述串口设备与指标数据项 |
| 串口底层 | `SER_Write`、`SER_Read` | 收发字节流，维护 `Device_State` |
| 内存/SFR | `Read_M_u8/u16`、`Write_M_u8/u16`、`Read_M_SFR_Data`、`Read_ADC_CH` | 读写主控内存、读 ADC（按键检测） |
| 数据项 | `Read_MSN_Data`、`Write_MSN_Data`、`Print_MSN_Data` | 按名称读写"MSN 数据项" |
| Flash | `Erase_Flash_page`、`Write_Flash_Page(_fast)`、`Read_Flash_byte`、`Write_Flash_Photo_fast`、`Write_Flash_hex_fast`、`Write_Flash_ZK` | 页擦除、写图、写字库、写固件 |
| LCD | `LCD_Set_XY/Size/Color`、`LCD_Photo`、`LCD_ADD`、`LCD_State`、`LCD_DATA`、`LCD_Photo_wb`、`LCD_ASCII_32X64`、`LCD_GB2312_16X16`、`LCD_Color_set` 及各自 `_MIX` 版本 | 坐标/尺寸/颜色设置、彩图/单色图/字符显示、叠加显示 |
| 应用展示 | `show_gif`、`show_PC_state`、`show_Photo1`、`show_PC_time`、`show_PC_Screen` | 动图、PC 状态、相册、时钟、投屏 |
| 基础设施 | `Get_MSN_Device`、`MSN_Device_1_State_machine`、`UI_Page`、`Screen_Date_get`、`TIM1` | 设备发现、主状态机、UI、截屏线程、定时器 |

### 界面功能（从 UI_Page 字符串还原）

上翻页 / 下翻页、选择背景图像、选择闪存固件、烧写、切换显示方向、选择相册图像、选择动图文件，以及 Red / Green / Blue 三个颜色滑块（调节前景色 RGB）。底部有文本日志框（"烧写完成，耗时…ms" 等提示）与设备连接状态标签（"设备未连接 / 已连接 / MSN设备——连接完成"）。

---

## 05 · 完整 API 清单

下列签名全部从字节码中**确切提取**（函数名与参数名）。`PDF` 表示官方文档有说明，`逆向` 表示仅在 Demo 源码中发现。

| API | 参数 | 来源 |
|---|---|---|
| `Erase_Flash_page` | `add, size` | PDF / 逆向 |
| `Write_Flash_Photo_fast` | `Page_add, Photo_name` | PDF / 逆向 |
| `Write_Flash_ZK` | `Page_add, ZK_name` | PDF / 逆向 |
| `LCD_Photo_wb` | `X, Y, X_Size, Y_Size, Page_Add, FC, BC` | PDF / 逆向 |
| `LCD_Photo_wb_MIX` | `X, Y, X_Size, Y_Size, Page_Add, FC, BG_Page` | PDF / 逆向 |
| `Write_Flash_Page` / `_fast` | `Page_add, data_w, Page_num` | 逆向 |
| `Write_Flash_hex_fast` | `Page_add, img_use` | 逆向 |
| `Read_Flash_byte` | `add` | 逆向 |
| `LCD_Set_XY` / `LCD_Set_Size` / `LCD_Set_Color` | `LCD_D0, LCD_D1` | 逆向 |
| `LCD_Photo` / `LCD_ADD` | `X, Y, X_Size, Y_Size, Page_Add` | 逆向 |
| `LCD_State` | `LCD_S` | 逆向 |
| `LCD_DATA` | `data_w, size` | 逆向 |
| `LCD_ASCII_32X64` / `_MIX` | `X, Y, Txt, FC, BC/BG_Page, Num_Page` | 逆向 |
| `LCD_GB2312_16X16` / `_MIX` | `X, Y, Txt, FC, BC/BG_Page` | 逆向 |
| `LCD_Color_set` | `X, Y, X_Size, Y_Size, F_Color` | 逆向 |
| `Write_LCD_Photo_fast` / `_fast1` | `x_star, y_star, x_size, y_size, Photo_name` | 逆向 |
| `Write_LCD_Screen_fast` / `_fast1` | `x_star, y_star, x_size, y_size, Photo_data` | 逆向 |
| `Read_M_u8/u16`、`Write_M_u8/u16` | `add [, data_w]` | 逆向 |
| `Read_ADC_CH` | `ch` | 逆向 |
| `Read/Write/Print_MSN_Data` | `name_use [, data_w]` | 逆向 |

配色为 RGB565：红 `0xf800`、绿 `0x07e0`、蓝 `0x001f`、黄 `0xffe0`、白 `0xffff`、黑 `0x0000`。屏幕坐标系以左上角为原点（160×80 屏：X=0~159，Y=0~79）。

---

## 06 · 串口通信协议

> **逆向推断：** 所有 API 最终都通过 `SER_Write(bytearray)` 发送命令帧、`SER_Read()` 轮询应答。从字节码的 `LOAD_CONST` 还原出命令字与参数编码（数值为确凿提取，语义为合理推断）：

| 命令族 | 帧结构（推断） | 对应 API |
|---|---|---|
| 内存读 u8 | `[0x00, 0x30, 0x00, addr_hi, addr_lo, 0x00]` → 应答第 5 字节 | `Read_M_u8` |
| 内存写 u8/u16 | `[0x00, 0x30, 0x80/0x20, addr_hi, addr_lo, data...]` | `Write_M_u8/u16` |
| ADC 读 | `[0x08, ch, 0, 0, 0, 0]` → 应答 `recv[4]·256 + recv[5]` | `Read_ADC_CH` |
| Flash 擦除 | `[0x03, 0x02, add_hi, add_lo, size_hi, size_lo]` | `Erase_Flash_page` |
| Flash 读字节 | `[0x03, 0x00, addr_hi, addr_lo, ...]` | `Read_Flash_byte` |
| LCD 设坐标 | `[0x02, 0x00, x_hi, x_lo, y_hi, y_lo]`（小端） | `LCD_Set_XY` |
| LCD 状态/纯色 | `[0x02, 0x03, 0x0A/0x0B, ...]` | `LCD_State` / `LCD_Color_set` |
| 批量数据 | 命令字 `0x04 / 0x40`，分包发送像素字节 | `LCD_DATA` / `Write_Flash_Page_fast` |
| 设备握手 | 发送 ASCII `"MSN09"`（M S N 0 9） | `Get_MSN_Device` |

> **说明：** 命令字数值来自字节码常量，可信度高；但字段语义（如 `0x30` 的子命令、地址高低位次序）是结合参数变换逻辑推断的，若要精确复现建议用逻辑分析仪抓真实串口波形核对。

---

## 07 · 工作流与显示模式

### 设备连接流程

```
扫描串口 comports() → 打开串口 → Send "MSN09" 握手 → 解析设备/MSN数据项 → 启动截屏线程
```

若检测不到串口提示"未检测到串口，请确保设备已连接到电脑"；被占用则提示"无法打开，请检查是否被其他程序占用"。Win10/11 免驱，Win7/XP 需额外驱动。

### 五种显示模式（主状态机切换）

| 模式 | 数据来源 | 实现要点 |
|---|---|---|
| 动图 `show_gif` | Flash 图片页 | 按 `gif_num` 逐页 `LCD_Photo` 播放 |
| PC 状态 `show_PC_state` | `psutil` 实时数据 | CPU/内存/电池/磁盘占用，单色字叠加显示 |
| 相册 `show_Photo1` | 烧录的相册图 | 蓝底黑字切换 |
| 时钟 `show_PC_time` | `datetime.now()` | 32×64 ASCII 叠加到彩色背景（`_MIX`） |
| 投屏 `show_PC_Screen` | `pyautogui.screenshot` | 双缓冲 `G_screnn0/1`，缩放裁剪后分包刷屏 |

> **投屏原理：** 截屏线程以 pyautogui 抓取屏幕 → 缩放到 240×240 / 160×80 → 裁剪 → 转成 RGB565 字节流 `Screen_Date_Process` → 主循环通过 `Write_LCD_Screen_fast` 分包推给屏幕。双缓冲 + 定时器（TIM1）避免阻塞。

---

## 08 · 结论与建议

### 一句话总结

这是一套**「带屏 RISC-V 小开发板 + 完整 Python 上位机」**组合：官方 PDF 负责讲烧录与基础 API，Demo 程序则暴露了几乎全部底层接口和一套可直接跑的应用范例。对二次开发者而言，真正的金矿是那个 exe——逆向出的源码足以让人绕开官方程序，自己写驱动、做定制界面，甚至把它接入 Home Assistant / 工控面板等场景。

### 实用建议

- **想快速用起来：** 直接用官方上位机烧背景图/动图/字库即可，无需碰代码。
- **想二次开发：** 以逆向出的函数签名为 API 参考，先实现串口帧收发 `SER_Write/SER_Read`，再逐层封装 LCD / Flash 接口；建议用逻辑分析仪校准协议细节。
- **避坑：** ① 写 Flash 前先擦除；② 动图必须齐全 A0~A35 且格式统一；③ 单色图宽度取 8 的整数倍；④ 若与蓝牙冲突，先关蓝牙再运行；⑤ 它不会被系统识别为扩展屏，投屏要靠专用程序。

### 本报告局限

PDF 中的引脚定义、接线图、Image2Lcd/字库生成器配置截图等为图片，文本提取时被省略，硬件细节以文字描述为准；协议字段语义属逆向推断，未经过实机波形验证。

---

*报告基于用户提供的《使用及开发指南-MSU2系列可编程USB屏幕 v1.10》与 MSU2_MINI_DemoV1.6.zip 生成。逆向部分通过 PyInstaller 解包 + Python 3.11 字节码分析完成，仅供学习研究使用。*
