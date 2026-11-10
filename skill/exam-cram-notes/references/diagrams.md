# Python 绘图与插图规范

只在"文字说不清"的时候画图。图要服务于理解或记忆，不做装饰。

---

## 1. 什么时候画

适合画：

- 函数图像、曲线形状、单调性/凹凸性变化
- 几何关系（三角形、圆、坐标系、向量）
- 受力分析、电路、光学光路
- 流程、状态转移、算法步骤
- 知识结构树、章节关系图
- 分值占比、考频分布

不适合画：

- 纯公式推导
- 用表格就能说清的数据
- 需要大量文字标注的复杂系统图（改用 Markdown 列表）

---

## 2. 环境

```bash
# 先确认是否已安装；需要安装时先询问用户，不要静默执行
python -c "import matplotlib, numpy; print(matplotlib.__version__)"
pip install matplotlib numpy
```

如果环境装不了依赖，或用户明确不需要图，跳过插图，用文字描述，不要留下指向不存在文件的图片引用。

中文字体是最大的坑。Windows 自带 Microsoft YaHei / SimHei，macOS 用 PingFang SC，Linux 用 Noto Sans CJK SC。模板会自动按顺序尝试。

```python
import matplotlib
matplotlib.use("Agg")          # 不弹窗，服务器/脚本环境必须
import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = [
    "Microsoft YaHei", "SimHei", "Noto Sans CJK SC",
    "PingFang SC", "Arial Unicode MS", "DejaVu Sans",
]
plt.rcParams["axes.unicode_minus"] = False   # 负号不显示成方块
```

如果中文仍然乱码，先运行下面这段确认系统里有哪些中文字体：

```python
from matplotlib import font_manager
names = sorted({f.name for f in font_manager.fontManager.ttflist})
print([n for n in names if any(k in n for k in ("Hei", "Song", "YaHei", "PingFang", "Noto"))])
```

把输出里存在的字体名放到 `font.sans-serif` 第一位。

---

## 3. 目录与命名

```
复习笔记/figs/
├── ch01-two-limits.png
├── ch02-derivative-tangent.png
└── src/
    ├── ch01-two-limits.py
    └── ch02-derivative-tangent.py
```

- 图片：`chNN-英文slug.png`
- 源码：同名 `.py`，放在 `src/`
- 分辨率：`dpi=200`，宽度 6–8 英寸，足够清晰又不会让文件过大
- 背景：白色，保证打印和深色主题下都能看

嵌入：

```markdown
![图 1-1 两个重要极限的几何直观](figs/ch01-two-limits.png)
```

---

## 4. 常用图型模板

### 4.1 函数图像

```python
import numpy as np
import matplotlib.pyplot as plt

x = np.linspace(-2 * np.pi, 2 * np.pi, 800)
fig, ax = plt.subplots(figsize=(6.4, 4), dpi=200)
ax.plot(x, np.sin(x), label=r"$y=\sin x$", linewidth=1.8)
ax.plot(x, x, "--", label=r"$y=x$", linewidth=1.2)
ax.axhline(0, color="black", linewidth=0.8)
ax.axvline(0, color="black", linewidth=0.8)
ax.set_xlim(-7, 7)
ax.set_ylim(-2, 2)
ax.set_xlabel("x")
ax.set_ylabel("y")
ax.set_title("$x\\to 0$ 时 $\\sin x \\sim x$")
ax.legend()
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig("figs/ch01-sinx.png", dpi=200, bbox_inches="tight", facecolor="white")
```

要点：

- 采样点足够密（≥400），避免曲线折线感。
- 关键点用 `ax.plot([x0], [y0], "o")` 标出，并 `ax.annotate` 注释。
- 坐标轴范围要能看出趋势，不要裁掉关键部分。

### 4.2 几何示意图

```python
fig, ax = plt.subplots(figsize=(5, 5), dpi=200)
ax.set_aspect("equal")
# 三角形
ax.plot([0, 4, 2, 0], [0, 0, 3, 0], linewidth=2)
ax.annotate("A", (0, 0), xytext=(-0.2, -0.3), fontsize=12)
ax.annotate("B", (4, 0), xytext=(4.1, -0.3), fontsize=12)
ax.annotate("C", (2, 3), xytext=(2, 3.2), fontsize=12)
# 直角标记、角度弧、辅助线
ax.plot([2, 2], [0, 3], "--", color="gray")
ax.set_xlim(-1, 5)
ax.set_ylim(-1, 4)
ax.axis("off")
fig.savefig("figs/ch01-triangle.png", dpi=200, bbox_inches="tight", facecolor="white")
```

要点：

- `ax.set_aspect("equal")` 防止图形变形。
- 几何图可以关掉坐标轴 `ax.axis("off")`。
- 标注用 `annotate`，不要用 `text` 叠在线上。

### 4.3 流程图 / 步骤图

```python
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

fig, ax = plt.subplots(figsize=(7, 4), dpi=200)
ax.set_xlim(0, 10)
ax.set_ylim(0, 6)
ax.axis("off")

steps = [("判断类型", 1.5), ("选方法", 4.0), ("计算", 6.5), ("检查", 9.0)]
for text, x in steps:
    box = FancyBboxPatch((x - 1.0, 2.5), 2.0, 1.0,
                         boxstyle="round,pad=0.1", fc="#eef3fb", ec="#3b6ea5")
    ax.add_patch(box)
    ax.text(x, 3.0, text, ha="center", va="center", fontsize=11)

for i in range(len(steps) - 1):
    ax.add_patch(FancyArrowPatch((steps[i][1] + 1.0, 3.0),
                                 (steps[i + 1][1] - 1.0, 3.0),
                                 arrowstyle="->", mutation_scale=16))
fig.savefig("figs/ch01-flow.png", dpi=200, bbox_inches="tight", facecolor="white")
```

### 4.4 知识结构树

```python
fig, ax = plt.subplots(figsize=(8, 4.5), dpi=200)
ax.set_xlim(0, 10)
ax.set_ylim(0, 6)
ax.axis("off")

root = (5, 5)
children = [(2, 2.8), (5, 2.8), (8, 2.8)]
ax.text(*root, "极限", ha="center", va="center", fontsize=13,
        bbox=dict(boxstyle="round", fc="#fde9d9", ec="#c55a11"))
for x, y in children:
    ax.plot([root[0], x], [root[1] - 0.3, y + 0.3], color="gray", linewidth=1)
    ax.text(x, y, "子考点", ha="center", va="center", fontsize=11,
            bbox=dict(boxstyle="round", fc="#e2f0d9", ec="#548235"))
fig.savefig("figs/ch01-tree.png", dpi=200, bbox_inches="tight", facecolor="white")
```

### 4.5 分值占比条形图

```python
chapters = ["第1章", "第2章", "第3章", "第4章"]
shares = [18, 22, 35, 25]
fig, ax = plt.subplots(figsize=(6.4, 3.6), dpi=200)
bars = ax.barh(chapters, shares, color="#4472c4")
ax.invert_yaxis()
ax.set_xlabel("分值占比（%）")
ax.set_title("各章分值占比")
for bar, v in zip(bars, shares):
    ax.text(v + 0.5, bar.get_y() + bar.get_height() / 2, f"{v}%", va="center")
ax.grid(axis="x", alpha=0.3)
fig.tight_layout()
fig.savefig("figs/ch00-share.png", dpi=200, bbox_inches="tight", facecolor="white")
```

---

## 5. 质量检查

- [ ] 中文标签正常显示，没有方块/乱码
- [ ] 负号正常显示（`axes.unicode_minus = False`）
- [ ] 图片不是空白、没有被裁切
- [ ] 坐标轴标签、图例、标题齐全，带单位
- [ ] 关键点/辅助线有注释
- [ ] 文件大小合理（一般 <500 KB）
- [ ] 正文中有对应说明，不是"孤儿图"
- [ ] 生成脚本保留在 `figs/src/`，可重新运行

---

## 6. 常见问题

| 现象 | 原因 | 解决 |
|---|---|---|
| 中文变方块 | 字体没设或字体不存在 | 按第 2 节设置并确认字体存在 |
| 负号变方块 | 用了 Unicode 负号 | `axes.unicode_minus = False` |
| 图片空白 | 用了 `plt.show()` 但没保存 | 改用 `savefig` + `matplotlib.use("Agg")` |
| 输出被裁切 | 标签超出画布 | `bbox_inches="tight"` |
| 图模糊 | dpi 太低 | `dpi=200` 起 |
| 曲线折线感 | 采样点太少 | `linspace` 点数 ≥400 |
| 运行报错找不到 numpy | 没装依赖 | `pip install matplotlib numpy` |
| 在 Jupyter 里不显示 | `Agg` 后端不弹窗 | 这是脚本模式，去 `figs/` 找文件 |
