#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
复习笔记插图模板。复制到 复习笔记/figs/src/ 下，改完直接运行。

用法:
    1. 复制本文件：复习笔记/figs/src/ch01-xxx.py
    2. 修改 main() 里的绘图逻辑
    3. 运行：python 复习笔记/figs/src/ch01-xxx.py
    4. 图片输出到 复习笔记/figs/，在 Markdown 里用
       ![图 1-1 图题](figs/ch01-xxx.png) 引用

依赖：matplotlib、numpy
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # 不弹窗，直接写文件
import matplotlib.pyplot as plt


# ---- 中文字体：按系统自动挑第一个可用的 ----
plt.rcParams["font.sans-serif"] = [
    "Microsoft YaHei",   # Windows
    "SimHei",            # Windows
    "Noto Sans CJK SC",  # Linux
    "PingFang SC",       # macOS
    "Arial Unicode MS",
    "DejaVu Sans",
]
plt.rcParams["axes.unicode_minus"] = False  # 负号不乱码

# 图片输出目录：figs/src/ 的上一级
OUT_DIR = Path(__file__).resolve().parent.parent


def new_axes(width: float = 6.4, height: float = 4.0, equal: bool = False):
    """创建带网格和坐标轴的画布。"""
    fig, ax = plt.subplots(figsize=(width, height), dpi=200)
    if equal:
        ax.set_aspect("equal")
    else:
        ax.grid(True, alpha=0.3, linestyle="--")
    ax.axhline(0, color="black", linewidth=0.8)
    ax.axvline(0, color="black", linewidth=0.8)
    return fig, ax


def new_figure(width: float = 6.4, height: float = 4.0):
    """创建无坐标轴的画布，用于流程图 / 结构图。"""
    fig, ax = plt.subplots(figsize=(width, height), dpi=200)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6)
    ax.axis("off")
    return fig, ax


def save(fig, filename: str) -> Path:
    """保存并关闭画布，返回文件路径。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    path = OUT_DIR / filename
    fig.savefig(path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"已生成：{path}")
    return path


def main() -> None:
    import numpy as np

    # 示例：画 y = sin x 与 y = x，展示 x→0 时的等价性
    x = np.linspace(-2 * np.pi, 2 * np.pi, 800)
    fig, ax = new_axes()
    ax.plot(x, np.sin(x), label=r"$y=\sin x$", linewidth=1.8)
    ax.plot(x, x, "--", label=r"$y=x$", linewidth=1.2)
    ax.set_xlim(-7, 7)
    ax.set_ylim(-3, 3)
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    ax.set_title(r"$x\to 0$ 时 $\sin x \sim x$")
    ax.legend(loc="upper left")
    save(fig, "demo-sinx.png")


if __name__ == "__main__":
    main()
