# MSU2 / MSU2_MINI 可编程 USB 屏幕 —— 源码与研究资料

墨砺工作室 MSU2 系列（CH32X033 主控、I2C/SPI/UART 背板的 USB 副屏）相关资料整理：官方原始上位机源码、社区增强版、逆向研究结果与工程化可运行版本。

> 本仓库内容为公开资料的整理与学习研究用途。商用授权请自行评估（官方 Gitee 仓库标注 GPL-2.0）。

## 目录结构

```
.
├── 研究报告/
│   └── MSU2系列可编程USB屏幕_研究报告.html   # 硬件架构/烧录/API/串口协议研究
├── 官方源码/
│   ├── MSU2_MINI_DemoV1.6_官方原始.py        # 对应 MSU2_MINI_DemoV1.6.exe 的原始源码
│   ├── MSU2_DemoV1.0_官方原始.py             # MSU2 (1.54寸) 早期版本
│   ├── MSU2_MINI_DemoV1.6_增强版MG.py        # 社区增强版（网速/传感器/多显示器/托盘等）
│   ├── README_增强版.md
│   └── 源码说明.md                            # 各文件来源与关系
└── 工程化运行版/
    ├── msu2_screen.py                         # 基于官方原版修复 bug + 补齐入口，可直接运行
    ├── requirements.txt
    └── README.md                              # 修复项说明与运行方法
```

## 快速开始

```bash
cd 工程化运行版
pip install -r requirements.txt
python msu2_screen.py        # 需接入 MSU2/MSU2_MINI 硬件，串口 19200 8N1
```

程序是 Windows 桌面上位机（tkinter + pyautogui 截图），需图形界面与串口；无硬件时界面仍可打开，状态栏显示「设备未连接」。

## 来源

- 官方 Gitee 仓库 `mo-li-gong/msu2-series-usb-screen`（标注 GPL-2.0，源码未实际上传）
- GitHub 社区留存的官方原版 `.py`（`5shekel/msu2_mini` 等）
- 配套 PDF：《使用及开发指南-MSU2系列可编程USB屏幕》v1.10
