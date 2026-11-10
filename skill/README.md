# ReportWriter skills

两个 skill 统一放在这里，由 `config.json` 指向：

| 目录 | 用途 | config 键 |
|---|---|---|
| `nuist-stem-lab-report/` | 实验报告：课程结构、课程资源、模板 | `skill_root` |
| `exam-cram-notes/` | 复习笔记：课件大纲、考频分析、逐章笔记 | `note_skill_root` |

默认配置（相对程序目录）：

```json
"skill_root": "skill/nuist-stem-lab-report",
"note_skill_root": "skill/exam-cram-notes"
```

更新 skill 时，直接替换对应目录即可；目录里必须保留 `SKILL.md`。
