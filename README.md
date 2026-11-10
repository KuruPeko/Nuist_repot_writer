# ReportWriter

**南信大理工科实验报告写作器**

需搭配 skill `nuist-stem-lab-report` 使用（已内置在程序目录的 `skill\` 下）：

[Yutai233/NUIST-stem-lab-report-skill: 这是一个面向南信大（NUIST）理工科课程实验报告自动化生成Skill，可根据用户提供的材料自动生成实验报告。](https://github.com/Yutai233/NUIST-stem-lab-report-skill)

正文由 DSH 加载 skill **`nuist-stem-lab-report`** 按课程资源写作，软件本身不编造任何实验数据。

两个 skill 都放在程序目录的 **`skill\`** 下统一管理：

```text
skill/
├── nuist-stem-lab-report/   # 实验报告
└── exam-cram-notes/         # 考前复习笔记
```

📺 **使用教程**：[南京信息工程大学 ReportWriter 使用说明与介绍（Bilibili）](https://www.bilibili.com/video/BV1iunA6xEeM/)

![](示例/界面-封面.png)

封面上那行红色毛体校名，是软件按 `config.json` 里的素材图渲染的，颜色和字体都能在界面上换：

![](示例/封面预览.png)

**它能做什么**

- **两个功能页，顶部导航切换**：`实验报告`（原有四步流程）和 `复习笔记`（新增，全自动按课件 + 往年试卷写考前笔记）
- 右上角 **⚙ 设置** 面板：直接修改 `config.json` 里的 DSH/Python 路径、两个 skill 目录、工作区、超时、权限、端口和封面默认样式，保存后立即生效（端口/工作区需重启）
- 复习笔记：上传 PPTX/PDF/DOCX 课件（必需）+ 往年试卷（可选）→ 全自动按 `exam-cram-notes` skill 的五阶段流程
  产出 `00-考试分析与考频总览.md`、逐章笔记、`99-附录-公式口诀与抱佛脚.md` 和 `README.md`
- **章节范围可选**：自动识别课件章级标题并勾选，也支持自定义范围（`第1-4章`、`1.1-1.4`）；不选则生成全部章节
- **课件抽取范围（逐个文件确认）**：上传课件时会弹窗，为每个 PDF / PPTX 单独设置页码范围或幻灯片范围（如 `1-20,35-40`），只抽取该范围，避免大课件漏读或读偏
- **整合版导出**：笔记完成后可在结果区一键导出整合 Word 或整合 PDF，把 00-考试分析、各章笔记和 99-附录合并成一份文档
- 四步走：填封面 → 拖材料 →（可选）自动复现 → 启动程序
- 封面自动生成，并保存本地填写历史：下次可从下拉框选择之前的课程/实验/姓名/班级/学号/教师/日期
- 历史填写只保存在本机 `%LOCALAPPDATA%\ReportWriter\cover_history.json`，可一键清除
- **课程封面模板**：可导入老师发的 Word 封面，自动识别字段位置并保留模板字体/表格/版式
- 材料自动入库：DOCX 抽文字 + 抽内嵌图、PDF 抽文字（pypdf）、Markdown 还会**顺着本地图片路径把截图一起收进来**
- 支持直接 Ctrl+V 粘贴截图/文字/文件；也可以输入实验内容文件夹路径，递归导入图片、PDF、DOCX、文本
- **工程文件**：MATLAB / LabVIEW / CAD / Keil / Proteus / Multisim / HDL / 固件 / Arduino 等可识别
- **压缩包**：zip / tar / gz / 7z / rar 自动解包，包内文件逐个入库
- **自动复现（可选）**：MATLAB 批处理运行、串口采集、窗口截图、键鼠操作，真实运行证据自动写进报告
- 老师另外发了报告模板时可单独上传：DSH 会优先按模板的章节、表格和版式写，封面仍使用软件生成的页面
- 运行中和完成后显示本次 token 用量：输入、输出、缓存读/写和总计
- 支持暂停/继续：需要用户操作或补充材料时，可以暂停；补充后继续同一个 DSH 会话完成报告
- 运行结束后自动清理本次 `dsh headless` 会话，避免 DSH 侧栏越积越多“未分组”；可在 `config.json` 关闭
- 每次启动在后台检查 `nuist-stem-lab-report` skill 是否有更新，有更新时在页面顶部提示；可以选择「立即更新」（自动备份旧 skill、失败回滚）或「暂不更新」，不阻塞启动，也不在未确认时覆盖本地 skill
- 报告由真正的 DSH agent 写：它自己加载 skill、读材料、选课程资源、画图插表，写不动会如实写进 `制作说明.md`
- 结束后软件自己调本机 Word 把 DOCX 转成 PDF，然后亮出「打开报告 / 打开 PDF / 打开目录」
- 历史任务可回放：表单、材料清单、完整日志、产物都在，随时能接着改；不要了可以一键删除（连文件夹一起删）
- 一键卸载：`一键卸载.exe` 会停程序、删快捷方式和程序文件，并询问是否一起删除历史任务；不动 DSH、Python、Word，程序目录里的 `skill\` 默认保留

**环境要求**（缺一不可）

| 依赖                                    | 说明                                           |
| ------------------------------------- | -------------------------------------------- |
| Windows 10/11                         | 用到 Edge 应用窗口、Word COM、PowerShell             |
| [DSH](https://github.com/deepseek-ai) | 提供 `dsh` 命令；需已登录 DeepSeek Harness 账号或配置 `DEEPSEEK_API_KEY` |
| skill `nuist-stem-lab-report`         | 提供报告结构、课程资源、模板；已内置在 `skill\nuist-stem-lab-report`       |
| skill `exam-cram-notes`               | 「复习笔记」页使用；已内置在 `skill\exam-cram-notes`，可在 `config.json` 的 `note_skill_root` 改 |
| Python                                | 用 DSH 自带的 runtime 即可（含 python-docx / Pillow） |
| pypdf                                 | 已内置在 `vendor\`，无需联网安装；删掉后安装脚本才会尝试补装 |
| Microsoft Word（可选）                    | 只有「同时导出 PDF」需要；没装也能交付 DOCX                   |

### DSH 鉴权（必须）

ReportWriter 本身不保存 API Key，写报告时由 DSH 负责鉴权。二选一：

1. **推荐：登录 DeepSeek Harness 桌面端**。登录一次后，ReportWriter 会自动检测账号凭据，并用一个临时
   `--patch` 让 `dsh headless` 使用账号路由，不需要 API Key。补丁也会显式启用 `credentials`、
   `authorization`、`deepseek-account` 三个插件，兼容默认没有启用它们的 headless profile。
   如果你自己在 `~/.dsh/profiles/headless/cordis.patch.yml` 里配置了模型路由，ReportWriter 不会覆盖它，
   只额外启用这三个鉴权插件（所以自定义的 `deepseek-account` 路由也能正常拿凭据）。
2. **或者配置 API Key**：在启动 ReportWriter 之前设置环境变量 `DEEPSEEK_API_KEY`；
   也可以直接在界面「开始」区的 **DSH API Key** 栏临时填写（只传给本次 DSH 进程，不写入磁盘或日志）。

两个都没配置时，运行日志会出现：

```text
llm-deepseek: no API key for provider route "deepseek-official"
```

这不是 ReportWriter 的故障，而是 DSH 没有可用的登录凭据。

## 0. 安装

### 方式一：一键安装（推荐）

把仓库下载/解压到任意目录（路径里有中文也没问题），双击 **`一键安装.exe`**
（带 ReportWriter 图标）。它会：

1. 找到可用的 Python 3（优先用 DSH 自带的那个），校验 `python-docx` / `Pillow`
2. 找到 `dsh.cmd`（找不到会让你粘贴路径），并检查程序目录 `skill\` 下的 `nuist-stem-lab-report` / `exam-cram-notes`
3. 检查 `vendor\` 里的 `pypdf`（已内置，通常直接通过；缺失时才尝试联网补装）
4. **选择工作区**：任务、材料和报告存放的根目录，默认 `%LOCALAPPDATA%\ReportWriter\tasks`，
   安装时可以直接输入其他路径；已有历史任务不会自动迁移
5. 按检测结果重写 `config.json`（`python` / `dsh` / `skill_root` / `note_skill_root` 都写成可移植形式）
6. **自检**：现场生成一张 A4 封面预览 + 一份封面 DOCX，确认能跑
7. 在桌面建一个 `ReportWriter` 快捷方式

全程不写注册表、不改系统 PATH、不需要管理员权限。有提醒会以 `!` 开头逐条列出（比如没找到 dsh 时，
封面和材料整理照常可用，只是「开始写报告」会失败）。装完可以直接回车启动。

> 工作区推荐 **C: 盘上的纯英文路径**。选 D: 盘也可以：安装器会给当前用户补工作区的
> FullControl（DSH 沙箱需要 `WRITE_DAC/WRITE_OWNER`），补权限失败时会提示换路径或管理员修复。

> `一键安装.exe`、`ReportWriter.exe`、`一键卸载.exe` 都只是约 34 KB 的启动器，分别调用
> `install.ps1` / `app.py` / `uninstall.ps1`；源码在 `tools/`。它们没有代码签名，首次从网上下载运行时
> Windows SmartScreen 可能提示“未知发布者”，点「更多信息 → 仍要运行」即可。

### 方式二：手动

```powershell
git clone <本仓库地址> ReportWriter
cd ReportWriter
# pypdf 已经内置在 vendor\，不需要再安装。
# 只有在你手动删掉了 vendor\ 时，才需要补装：
# & "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" -m pip install -r requirements.txt --target vendor
```

然后改 `config.json` 里的 `dsh`（你的 dsh.cmd 路径）。两个 skill 默认从程序目录的
`skill\nuist-stem-lab-report` 和 `skill\exam-cram-notes` 读取；`skill_root` / `note_skill_root`
都支持 `%ENV%`、`~` 和相对路径。

## 1. 启动

双击 **`ReportWriter.exe`**（带 ReportWriter 图标）即可。
它会用后台 Python 起一个本机服务，并弹出一个独立的 Edge 应用窗口

- 默认地址：<http://127.0.0.1:8791/>（端口被占用会自动往后顺延）

- 关掉窗口不会停服务；要退干净请点右上角 **退出**，或杀掉 python 进程

命令行启动（调试用）：

```powershell
& "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" app.py
```

## 2. 四步用法

### ① 封面信息

填写 **实验课名称、实验名称、姓名、班级、学号、任课教师**（实验日期默认今天，可改）。

**所有封面字段都是可选的**：

- 姓名 / 班级 / 学号 / 任课教师：留空就**整行不生成**
- 实验日期：清空后日期行也不生成
- 课程名和实验名都留空：标题显示为「实验报告」
- 只填实验名：标题直接使用实验名，不会再重复一行副标题
右边实时预览 A4 封面；点 **生成封面**，软件会在 `tasks\<任务>\封面.docx` 里生成真正的封面页，并在封面之后插入**分节符**，正文一定从第 2 页开始。

**课程封面模板**：把「封面模板」切到 **课程发的模板（导入 DOCX）** → 点 **选择模板…** 导入老师发的
`.docx` 封面。软件会列出模板里的段落/表格，自动识别课程名称、实验名称、姓名、班级、学号、任课教师、实验日期
分别填在哪里；识别不对可在下拉里手动指定，选「不填」则留空。生成时保留模板原有字体、表格和版式，只填值，
末尾补分节符；再次生成会沿用已导入的模板。模板只支持 `.docx`，图片/扫描件/文本框里的字段需要手动映射。

封面从上到下：**红色毛体「南京信息工程大学」校名**（11 cm 宽图片）→ 报告标题（26pt 黑体加粗）→
实验名称（16pt 黑体）→ 有填写的信息行（14pt 宋体，**标签左对齐成一列、值带下划线、下划线等长且右端对齐**）→ 实验日期（12pt 宋体，留空则省略）。

校名默认是**图片素材** `assets\校名.png`：毛体没有可自由分发的字体文件，所以是从学校官方校名标识里裁出字形、
去掉校徽、染成 `#C41E23` 红再放大 3 倍。封面信息第一行的 **封面校名** 可以现场改三样：

| 控件   | 说明                                                                  |
| ---- | ------------------------------------------------------------------- |
| 校名文字 | 留空＝用 `config.json` 的 `school_text`；填了就换成你的学校（配合下面的字体用）              |
| 字体   | `毛体（图片）`＝用素材图；其余是系统字体（华文行楷 / 楷体 / 仿宋 / 黑体 / 宋体 / 微软雅黑 / 华文新魏），按文字排版 |
| 颜色   | 色板里选；毛体素材会按你选的颜色**重新上色**，文字版直接设字体颜色                                 |

改宽度调 `config.json` 的 `school_logo_cm`，换图直接替换 `assets\校名.png`（透明底 PNG，保持宽高比）；
把 `school_logo` 设成空字符串、字体留「毛体」时会退化为华文行楷 24pt 的文字兜底。

标题规则：课程名以「实验」结尾就补「报告」，否则补「实验报告」
（例：`信息安全技术与实践` → `信息安全技术与实践实验报告`）。

**历史填写记录**：每成功生成一次封面，软件会把课程、实验名称、姓名、班级、学号、教师、日期和
校名样式保存到本机 `%LOCALAPPDATA%\ReportWriter\cover_history.json`。下次在封面卡片顶部的
「历史填写」下拉框里选择即可自动填入；旁边的「清除记录」会删除全部历史。

### ② 实验材料

把老师给的东西直接拖进虚线框，或点它选文件：

| 支持                    | 处理方式                          |
| --------------------- | ----------------------------- |
| PDF                   | pypdf 抽文字；页数、无文字层（扫描件）会提示     |
| DOCX                  | python-docx 抽文字 + 抽出内嵌图片      |
| DOC（旧格式）              | 先用本机 Word 另存为 DOCX 再处理        |
| Markdown / TXT / HTML | 抽文字，**并自动跟随文内引用的本地图片**（截图不会丢） |
| PNG / JPG / BMP / GIF | 直接作为截图                        |
| 工程文件                  | MATLAB / LabVIEW / CAD / EDA / Keil / HDL / 固件 / Arduino；文本类抽代码，二进制作为附件，DXF 抽图层/实体摘要 |
| 压缩包                   | zip / tar / tar.gz / 7z / rar 自动解包并逐个入库（rar/7z 需 7-Zip 或 WinRAR） |
| 一段纯文字                 | 粘进下面的文本框，等同材料                 |

也可以：

- 在页面任意位置 **Ctrl+V** 粘贴截图或浏览器能提供的剪贴板文件
- 在「实验内容文件夹路径」里填本地文件夹（例如 `D:\实验二\材料`），点「读取文件夹」；
  会递归读取其中的图片、PDF、DOC/DOCX、Markdown/TXT/HTML、工程文件和压缩包
- 直接从 Explorer 复制文档文件本身时，浏览器通常拿不到文件路径；这种情况请拖入文件或使用文件夹路径

每份材料都会：复制进 `材料/`、抽文本到 `材料/抽取文本/`、图片进 `材料/附件图/`、写进 `材料/材料清单.md`。

**教师模板（可选）**：如果任课老师另外发了实验报告模板，在材料区的「实验报告模板」里上传
DOCX / DOC / DOTX / PDF。软件会把它复制进任务目录并生成大纲；DSH 会优先遵循模板的章节顺序、
表格字段和版式，程序内置的课程模板退居其次。封面仍使用软件生成的第 1 页，模板自带的封面不会被复制；
模板里的示例数据也不会被当作本次实验的实测数据。

### ③ 自动复现（可选）

如果实验需要真实运行软件或连接硬件，可以先在这里跑一遍并采集证据：

- **MATLAB**：选一个 `.m` / `.mlx`，软件用 `matlab -batch` 无界面运行，自动把图窗导出成 PNG
- **LabVIEW / CAD / 通用程序**：自动探测本机软件并打开目标文件，按窗口标题关键词截图
- **串口**：选 COM 口和波特率，连接下位机、发送指令、采集输出到日志
- **Windows 远程控制**：步骤里可以写 `type`、`key ^r`、`click X Y`、`dclick`、`rclick`、`shot`
- 截图、串口/控制台日志、`复现记录.md` 自动落到 `复现/`，并自动入库为「复现」材料；
  写报告时提示词会要求「实验结果」必须以这些真实证据为准

复现步骤 DSL 每行一条，留空则按复现方式自动编排：

```text
launch / wait 秒 / activate / type 文本 / key 组合键
click x y / dclick x y / rclick x y / shot 名称
console / serial_open / serial_send 文本 / serial_read 秒
matlab_batch / kill
```

> ⚠ 自动复现会真实操作本机的鼠标键盘、窗口和串口，运行期间请不要动鼠标键盘；
> 需要本机已登录桌面会话，锁屏/远程桌面断开时可能抓不到窗口。

### ④ 开始

选课程资源（默认「自动识别」，按课程名 + 实验名匹配），点 **🚀 开始写报告**。

「输出文件名」可以留空：留空时由模型自己起名（通常就是 `实验报告.docx`）；填了就用你给的
名字（不用写 `.docx`，路径符 `\ / : * ? " < > |` 会被自动换掉），提示词里会把它写成硬要求，
交付后软件也按这个名字找文件转 PDF。

「DSH 执行权限」默认是 **标准**（`workspace-write`，只允许写任务目录）。如果实验要求直接运行
MATLAB、Octave 等外部程序，选择 **完全访问**；运行前会再确认一次。完全访问会关闭 DSH 的命令沙箱
和审批，模型可以执行任意本机命令，**仅在你信任当前任务时使用**。

**暂停 / 继续**：运行中如果实验需要你手动操作、补充截图或继续提交材料，可以点 **暂停**；
DSH 模型自己发现缺材料时也会输出 `PAUSE: <原因>` 自动暂停。暂停后可以继续拖入材料、粘贴截图或
读取文件夹，然后点 **继续写报告**。软件会用原来的 `--session-id` 继续同一个 DSH 会话，不会从头重写；
暂停期间不会自动清理该会话，完成、结束或删除任务后才清理。手动暂停会中断当前正在执行的步骤，
DSH 会从已保存的会话上下文继续，必要时自动重试被中断的工具调用；模型自己请求的 `PAUSE` 会先自然结束本轮再暂停。

软件会：

1. 生成 `任务说明.md`（含封面、材料清单绝对路径、课程资源、输出要求、真实性约束）；
2. `dsh headless -` 启动一个全新 DSH 会话，把提示词从 stdin 喂进去，cwd 就是任务目录；
3. 实时把 DSH 的 stdout/stderr 打到页面上的黑色日志框；
4. 结束后扫描 `输出/*.docx`，识别最后一行 `DONE: <路径>`，**再由软件自己用本机 Word 把 DOCX 转成 PDF**
   （勾选了「同时导出 PDF」才转；约 10 秒）；
5. 运行区和页面顶部会显示进度条：写作阶段按时间估算，**只有报告文件真正落盘、任务完成后才显示 100%**；
   进度下方实时显示本次 DSH 的 token 用量（输入/输出/缓存读/写/总计）；
6. 亮出 **打开报告 / 打开 PDF / 输出目录** 按钮，记 `运行记录.log`，随时可以点 **中止**。

## 2.5 复习笔记（第二页，全自动）

点顶部导航的 **复习笔记** 切到第二页；原有实验报告页不受影响，两个页面的任务互相独立。

**用法**

1. 填 **课程名称**（必填）、考试类型、考试日期、开卷/闭卷、题型（后四项可选）。
2. 在「课件材料」里拖入或选择 `.pptx` / `.pdf` / `.docx`（必需，支持整个文件夹路径）。
   - 上传时会弹出「设置抽取范围」，**每个 PDF / PPTX 单独一行**填页码范围或幻灯片范围，例如 `1-20,35-40`；
     留空=全部。DOCX 等格式不支持页码范围，按全文抽取。
   - 课件区上方的 **批量预填范围** 只用来预填弹窗里的每个输入框；「读取文件夹」时也用它作为统一范围。
   - 修改范围不会改变已上传文件，需要重新上传才会重新抽取。
   - PPTX 会自动抽取文字，并把内嵌图片收进 `材料/附件图/`；旧版 `.ppt` 会尝试用本机 PowerPoint 转换。
3. 在「章节 / 范围选择」里选中要写的章节（可选）：
   - 上传课件后会自动识别 `第X章`、`Chapter X`、`1 函数`、`一、函数` 等章级标题，勾选即可；
   - 也可以直接填自定义范围，每行一个，支持 `第1-4章`、`1.1-1.4` 等写法；
   - 勾选章节和自定义范围会合并；两者都为空时生成全部章节。
4. 在「往年试卷」里拖入多套试卷（可选）。没有试卷也能写，模型会跳过考频统计，
   改用课件强调程度 + 课时占比估算，并在笔记里明确标注「估算，非统计」。
5. 点 **🚀 开始写笔记**。软件把课件、试卷、考试信息、章节范围和输出要求一次性写进提示词，
   让 DSH 直接加载 `exam-cram-notes` skill 并走完五个阶段，全程不再向你提问。

**产物**（任务目录 `输出/复习笔记/`）

```text
复习笔记/
├── README.md
├── 00-考试分析与考频总览.md
├── 01-第1章-XXX.md
├── 02-第2章-XXX.md
├── ...
├── 99-附录-公式口诀与抱佛脚.md
└── figs/ + figs/src/
```

跑完后结果区还可以导出：

```text
输出/
├── 复习笔记整合版.docx   # 00-考试分析 + 各章笔记 + 99-附录
└── 复习笔记整合版.pdf    # 用本机 Word 转换；没装 Word 时只能导出 DOCX
```

整合版会保留标题层级、表格、图片和列表；公式会转成可读文本（不是 Word 公式对象），
需要在 Word 里进一步排版时可自行调整。

选了章节范围时，只生成范围内的 `NN-第N章-XXX.md`；未选章节不会生成文件，总览里的考频统计、
模块占比和 Top 20 也只统计本次范围。范围信息会存进任务，历史任务重新载入后仍会保留。

运行结束后结果区可以直接打开 `README.md`、考试分析、笔记目录或输出目录。
复习笔记任务和实验报告任务一起出现在「历史任务」里，可随时载入、继续或删除。

> 全自动模式默认只产出 Markdown，不调用 Word 转 DOCX/PDF。若模型自己请求 `PAUSE`，
> 界面会进入暂停状态，补充课件/试卷后可以沿用同一个 DSH 会话继续。

## 3. 目录结构

任务目录默认放在 **`%LOCALAPPDATA%\ReportWriter\tasks\`**（即 `C:\Users\<你>\AppData\Local\ReportWriter\tasks`），
不放在本工程目录下。DSH 的沙箱需要给工作区追加 ACL，当前用户必须对该目录有 `WRITE_DAC/WRITE_OWNER`；
否则会报 `SetNamedSecurityInfoW failed (Win32 5): grantWrite(...)`。

安装时可以把工作区改到其他目录（包括 D: 盘）。安装器会尝试给当前用户补工作区的 FullControl；
补权限失败时会提示换一个目录，或需要以管理员身份修复。手工修改 `work_root` 时也要确保该目录有完全控制权。

## 3.5 设置面板

点右上角 **⚙ 设置**，可以直接在界面里修改 `config.json` 的参数，不需要手动编辑文件：

| 分组 | 可修改项 |
|---|---|
| 运行环境 | `dsh`、`python`、`vendor` |
| Skill | `skill_root`、`note_skill_root` |
| 任务与超时 | `work_root`、`timeout`、`note_timeout`、`replay_timeout`、`dsh_permission_mode`、`cleanup_dsh_session`、`skill_update_check` |
| 启动 | `port`、`open_browser` |
| 封面默认 | `school_logo`、`school_logo_cm`、`school_text`、`school_font`、`school_color` |

保存后会写回 `config.json` 并热加载：

- 路径类配置（dsh / Python / skill / 封面素材）下一次运行立即使用；
- `port` 和 `work_root` 需要重启软件才完全生效（界面会提示）；
- 填错路径或端口时，面板会给出警告或直接拒绝保存。

## 4. config.json

> 推荐直接在界面右上角 **⚙ 设置** 里改；下表是文件字段的完整说明，手工编辑也支持。

| 键                | 说明                                                                       |
| ---------------- | ------------------------------------------------------------------------ |
| `dsh`            | dsh 可执行文件，默认 `D:\dsh\resources\runtime\cli\bin\dsh.cmd`                  |
| `python`         | 打包 Python（python-docx / Pillow / pypdf 装在 `vendor`），默认指向 DSH 自带的 runtime |
| `vendor`         | 额外依赖目录，启动时挂到 `sys.path`（相对路径按本程序目录解析）                                    |
| `skill_root`     | `nuist-stem-lab-report` skill 目录，默认 `skill/nuist-stem-lab-report`（相对程序目录）；支持 `~` 与环境变量 |
| `note_skill_root` | `exam-cram-notes` skill 目录（「复习笔记」页），默认 `skill/exam-cram-notes`；目录里必须有 `SKILL.md` |
| `note_timeout`   | 单次写复习笔记最长秒数（默认 3600 = 1 小时）                                             |
| `work_root`      | 任务/材料/报告根目录；安装时可选择，默认 `%LOCALAPPDATA%\ReportWriter\tasks`                     |
| `timeout`        | 单次写作最长秒数（默认 2700 = 45 分钟，超时自动 taskkill）                                  |
| `replay_timeout` | 单次自动复现最长秒数（默认 900 = 15 分钟）                                                |
| `dsh_permission_mode` | DSH 默认权限：`workspace-write`（安全）或 `danger-full-access`（允许外部程序，风险高）        |
| `cleanup_dsh_session` | 运行后是否删除本次 headless 会话（默认 `true`，避免 DSH 侧栏出现“未分组”）                    |
| `skill_update_check` | 启动时是否检查 skill 仓库更新（默认 `true`；只提示，可选择「立即更新」或「暂不更新」，不自动覆盖本地 skill） |
| `port`           | 首选端口                                                                     |
| `open_browser`   | 启动后是否自动弹 Edge 应用窗口                                                       |
| `school_logo`    | 封面红字校名素材路径，默认 `assets/校名.png`；设空字符串则用文字兜底                                |
| `school_logo_cm` | 校名图片宽度（cm），默认 `11.0`                                                     |
| `school_text`    | 校名默认文字，默认 `南京信息工程大学`（界面「封面校名」留空时用它）                                      |
| `school_font`    | 校名默认字体，默认 `毛体`（＝图片素材）；可填 华文行楷/楷体/仿宋/黑体/宋体/微软雅黑/华文新魏                      |
| `school_color`   | 校名默认颜色，默认 `#C41E23`（界面上的色板会覆盖它）                                          |

## 5. 常见问题

**「图片/PDF 抽不出字」** → 扫描件没有文字层，软件会提示；直接把截图当图片丢进来即可，DSH 能看图。

**「pypdf 安装不上」** → 完整仓库已经把 `pypdf` 内置在 `vendor\`，安装过程不需要联网或 pip。如果仍然报错，
先确认解压时没有漏掉 `vendor\` 目录；再确认所用 Python 是 3.9 及以上（DSH 自带的 runtime 默认就满足）。

**「运行日志显示 no API key / 无 API Key」** → DSH 没有鉴权。打开 DeepSeek Harness 登录账号后重试
（ReportWriter 会自动使用账号路由），或者在启动 ReportWriter 前设置 `DEEPSEEK_API_KEY`，
也可以直接在界面「开始」区的 **DSH API Key** 栏临时填写。
装好后可以重新运行 `一键安装.exe`，它会检查并提示当前鉴权状态。

**「运行日志显示 ACCOUNT_SIGN_IN_REQUIRED」** → 账号路由已经生效，但 DSH 没有可用的正式账号 token
（常见于未完成登录、token 是 mock/开发凭据，或凭据来自本机开发环境）。在 DeepSeek Harness 里
**退出登录后重新登录**，再重开 ReportWriter；也可以直接在界面里填 `DEEPSEEK_API_KEY`。
新版 ReportWriter 会自动识别 mock/失效凭据并在界面上提示，不会再把它们当成“已登录”。

**「MATLAB 启动失败 / File system inconsistency / Exit Status 0x00000001」** → 这是 DSH 默认
`workspace-write` 沙箱拦住了 MATLAB 对安装目录、许可证或 AppData 的访问，不是 MATLAB 安装坏了。
在「开始」区把 **DSH 执行权限** 改为 **完全访问** 后重试（会二次确认，沙箱和命令审批会关闭）。
如果不想放宽沙箱，也可以在 ReportWriter 外手动运行 MATLAB，把真实截图/结果作为材料上传再生成。

**「封面模板识别不到字段」** → 模板需要是文字版 `.docx`；文本框/扫描图片里的字段识别不到，需要在
「字段映射」里手动选择位置，或让老师提供可编辑的文字版模板。

**「自动复现抓不到窗口 / 截图全黑」** → 需要本机已登录桌面会话；锁屏、远程桌面断开或最小化窗口时可能抓不到。
可以用「抓一张屏幕试试」确认桌面截图是否正常。

**「串口列表是空的 / 串口打开失败」** → 串口被其他程序占用（串口助手、烧录工具等），先关闭它们；
也可以点「刷新环境」重新扫描。

**「MATLAB 报预设项文件夹不可写」** → 给 MATLAB 设置一个可写的 `MATLAB_PREFDIR`，或用能正常启动 MATLAB
的账户运行 ReportWriter。

**「导出 PDF」失败** → 需要本机装 Microsoft Word（软件用 COM 转换，Word 必须在沙箱外的软件进程里跑）。没装也能交付 DOCX。

**「整合 PDF 导出失败」** → 和上面的 PDF 导出一样需要本机 Word；没有 Word 时先导出「整合 Word」。
**「指定页码范围后抽不到内容」** → 页码从 1 开始，写法用 `1-20,35-40`；扫描版 PDF 没有文字层，换文字版 PDF 或直接上传截图。

**「导出 PDF 很慢 / 卡住」** → Word COM 需要单独启动 Word、加载插件、重排版面和图片，首次启动往往比后续慢。
本机若装了有道等 Word 插件（`YdWordAddIn` / `YoudaoGetWord64.Connect`），或后台残留了无窗口的
`WINWORD.EXE`，会明显拖慢甚至卡住。可先完全关闭 Word，取消/卸载有道 Word 插件后重试；
任务管理器里有残留 `WINWORD.EXE` 时结束它（确认没有未保存的 Word 文档）。新版导出脚本已关闭
隐藏对话框、拼写/语法检查和链接更新，并记录实际耗时；超时上限为 180 秒。

**「DSH 侧栏多出未分组的会话」** → 每次 ReportWriter 运行都会启动一个独立的 `dsh headless` 会话，
它会出现在 DSH 的会话列表里。新版默认在运行结束后自动删除本次会话；旧版本留下的可以
在 DSH 里手动隐藏/删除。若想保留这些会话用于排查，把 `config.json` 的
`cleanup_dsh_session` 设为 `false`。

**「D: 盘报 grantWrite / Win32 5」** → 当前用户对工作区缺少 `WRITE_DAC/WRITE_OWNER`。
重跑 `一键安装.exe` 并选择该工作区，安装器会自动补 ACL；也可以手动执行：

```powershell
icacls "D:\你的工作区\tasks" /grant "$($env:USERNAME):(OI)(CI)F" /T
```

**「dsh 启动失败 / 秒退」** → 看日志框和 `运行记录.log`；检查 `config.json` 里的 `dsh` 路径，命令行手动跑一次
`& 'D:\dsh\resources\runtime\cli\bin\dsh.cmd' headless -` 验证。

**封面字体不对** → 需要 黑体(simhei)、宋体(simsun)；Windows 一般自带。

**「顶部提示 skill 有新版本」** → 点 **立即更新**：软件会从 GitHub 下载最新 skill，先备份到
`%LOCALAPPDATA%\ReportWriter\skill_backups`，再替换内置 skill；失败会保留/恢复旧版。
点 **暂不更新** 只隐藏本次提示，下次启动还会重新检查。新版本如果新增了课程，软件内置的
课程下拉列表可能需要更新软件后才能看到。

**任务太多** → 打开「历史任务」，每行右边的 **删除** 按钮会把任务连同它的整个文件夹（材料 / 封面 / 输出）一起删掉，
删前有一次确认；也可以直接删 `%LOCALAPPDATA%\ReportWriter\tasks\` 里对应的目录。

## 6. 卸载

双击程序目录里的 **`一键卸载.exe`**。它会：

- 停止正在运行的 ReportWriter
- 删除桌面的 `ReportWriter` 快捷方式
- 删除程序文件（`一键卸载.exe` 自己最后也会清掉）
- 询问是否同时删除 `%LOCALAPPDATA%\ReportWriter`（历史任务、材料、输出报告、Edge 配置）
  - **是**：程序和历史任务一起删除
  - **否**：只删程序，保留历史任务和报告
  - **取消**：不卸载
- 不会动 DSH、Python、Word；程序目录里的 `skill\`（两个内置 skill）默认保留
- 如果程序目录里还有你自己放的其他文件，会保留该目录并提示

卸载脚本源码是 `uninstall.ps1`，`一键卸载.exe` 只是带图标的启动器。

## 7. 声明

- 这是**个人工具**，不是南京信息工程大学官方项目；`assets/校名.png` 取自学校公开的校名标识，仅为排版还原，
  版权归学校所有。若校方介意请自行替换或把 `config.json` 的 `school_logo` 设为空（会退化为华文行楷文字）。
- `vendor/` 内置了 pypdf（BSD-3-Clause）与 typing_extensions（PSF-2.0），用于 PDF 取字和兼容旧版 Python；
  对应许可证保留在各自的 `dist-info/licenses/` 目录中。
- `示例/` 里的报告正文由 AI 生成、插图来自课程实验指导书，**仅作演示**；如需公开发布，建议替换成自制截图。
- 生成内容的事实依据全部来自你提供的实验材料；软件**不会**替你编造实验数据，材料不足时它会如实写进 `制作说明.md`。
- 请遵守所在课程的作业与学术诚信规定，把 AI 当排版与写作助手，别当替考。

## 8. 许可

[MIT](LICENSE) © 2026 ReportWriter Contributors

`skill\` 下内置的 `nuist-stem-lab-report` 与 `exam-cram-notes` 版权与使用条款归各自作者；
如不需要，可直接删除对应目录，并在 `config.json` 里改指其他位置。
