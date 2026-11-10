#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_office.py — 从 .pptx / .docx 中抽取文本，输出结构化 Markdown。

只依赖 Python 标准库（zipfile + xml.etree），不需要 python-pptx / python-docx。
适用于"把老师的课件快速变成可读的大纲"，不追求还原排版。

用法:
    python extract_office.py <文件或目录> [更多路径 ...] [-o 输出.md] [--titles-only] [--include-hidden]

示例:
    python extract_office.py ./课件 -o _work/课件大纲.md
    python extract_office.py ./课件 --titles-only
    python extract_office.py 第1章.pptx 第2章.docx -o _work/all.md

说明:
    - .pptx 按幻灯片顺序输出，标题优先取 title/ctrTitle 占位符，取不到时用第一段文字。
    - 默认跳过隐藏页（show="0"）；需要保留时加 --include-hidden。
    - .docx 按段落顺序输出，Heading 样式的段落转成 Markdown 标题。
    - .ppt / .doc（旧版二进制格式）无法解析，请先另存为 .pptx / .docx。
    - .pdf / .txt / .md 不在本脚本处理范围，直接用 Read 工具读取。
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

SUPPORTED = {".pptx", ".docx"}
CONVERTIBLE = {".ppt", ".doc"}
READ_DIRECTLY = {".pdf", ".txt", ".md", ".markdown", ".rtf", ".odt", ".wps"}

_HEADING_RE = re.compile(r"(?:heading|标题)\s*([1-9])", re.IGNORECASE)
_SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")


# --------------------------------------------------------------------------- #
# 通用工具
# --------------------------------------------------------------------------- #

def _local(tag: str) -> str:
    """去掉 XML 命名空间，返回本地标签名。"""
    return tag.rsplit("}", 1)[-1]


def _paragraphs(elem) -> list[str]:
    """按文档顺序收集所有段落（a:p / w:p）的文本。"""
    lines: list[str] = []
    for p in elem.iter():
        if _local(p.tag) != "p":
            continue
        text = "".join(
            node.text or ""
            for node in p.iter()
            if _local(node.tag) == "t"
        ).strip()
        if text:
            lines.append(text)
    return lines


def _slide_number(name: str) -> int:
    match = _SLIDE_RE.match(name)
    return int(match.group(1)) if match else 0


# --------------------------------------------------------------------------- #
# PPTX
# --------------------------------------------------------------------------- #

def _slide_title(root) -> str | None:
    """优先读取标题占位符，其次退回第一段文字。"""
    for shape in root.iter():
        if _local(shape.tag) != "sp":
            continue
        ph_type = None
        for ph in shape.iter():
            if _local(ph.tag) == "ph":
                ph_type = ph.get("type")
                break
        if ph_type in ("title", "ctrTitle"):
            text = " ".join(_paragraphs(shape)).strip()
            if text:
                return text

    # 很多课件用普通文本框当标题，退化处理
    lines = _paragraphs(root)
    if lines and len(lines[0]) <= 80:
        return lines[0]
    return None


def _parse_slide(data: bytes) -> tuple[str | None, list[str], bool]:
    root = ET.fromstring(data)
    is_hidden = root.get("show") == "0"
    title = _slide_title(root)
    lines = _paragraphs(root)
    if title and lines and lines[0] == title:
        lines = lines[1:]
    return title, lines, is_hidden


def read_pptx(path: Path) -> list[tuple[int, str | None, list[str], bool]]:
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if _SLIDE_RE.match(n)]
        names.sort(key=_slide_number)
        if not names:
            raise ValueError("压缩包内没有幻灯片，可能不是有效的 .pptx 文件")

        slides = []
        for name in names:
            number = _slide_number(name)
            with archive.open(name) as handle:
                title, lines, hidden = _parse_slide(handle.read())
            slides.append((number, title, lines, hidden))
        return slides


def format_pptx(path: Path, slides, titles_only: bool, skip_hidden: bool) -> str:
    out = [f"# 课件：{path.name}", ""]
    for number, title, lines, hidden in slides:
        if hidden and skip_hidden:
            continue
        label = title or "（无标题）"
        if hidden:
            label = f"[隐藏] {label}"
        if titles_only:
            out.append(f"- [{number}] {label}")
            continue
        out.append(f"## [{number}] {label}")
        out.append("")
        if lines:
            out.extend(f"- {line}" for line in lines)
        else:
            out.append("- （无文本，可能是图片、图表或公式截图）")
        out.append("")
    out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# DOCX
# --------------------------------------------------------------------------- #

def read_docx(path: Path) -> list[tuple[int, bool, str]]:
    with zipfile.ZipFile(path) as archive:
        data = archive.read("word/document.xml")
    root = ET.fromstring(data)

    paragraphs = []
    for p in root.iter(W_NS + "p"):
        style_el = p.find(f"{W_NS}pPr/{W_NS}pStyle")
        style = style_el.get(W_NS + "val", "") if style_el is not None else ""

        text = "".join(t.text or "" for t in p.iter(W_NS + "t")).strip()
        if not text:
            continue

        level = 0
        if style:
            match = _HEADING_RE.search(style)
            if match:
                level = int(match.group(1))
            elif style.lower() in ("title", "标题"):
                level = 1

        is_list = (
            p.find(f"{W_NS}pPr/{W_NS}numPr") is not None
            or "list" in style.lower()
        )
        paragraphs.append((level, is_list, text))
    return paragraphs


def format_docx(path: Path, paragraphs, titles_only: bool) -> str:
    out = [f"# 文档：{path.name}", ""]
    for level, is_list, text in paragraphs:
        if level:
            # --titles-only 保留所有 Heading 级别，方便直接生成多级目录
            out.append(f"{'#' * (level + 1)} {text}")
        elif titles_only:
            continue
        else:
            out.append(f"- {text}" if is_list else text)
        out.append("")
    out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #

def iter_inputs(raw_paths: list[str]):
    for raw in raw_paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file() and child.suffix.lower() in (
                    SUPPORTED | CONVERTIBLE | READ_DIRECTLY
                ):
                    yield child
        elif path.is_file():
            yield path
        else:
            print(f"[警告] 路径不存在：{path}", file=sys.stderr)


def _has_magic(path: Path, magic: bytes) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(len(magic)) == magic
    except OSError:
        return False


OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def convert(path: Path, titles_only: bool, include_hidden: bool) -> str:
    suffix = path.suffix.lower()

    if suffix in SUPPORTED:
        if not _has_magic(path, b"PK"):
            return (
                f"> [错误] {path.name} 不是有效的 Office 压缩包，"
                "可能是占位文件或已损坏。\n"
            )
        if suffix == ".pptx":
            return format_pptx(
                path, read_pptx(path), titles_only, skip_hidden=not include_hidden
            )
        return format_docx(path, read_docx(path), titles_only)

    if suffix in CONVERTIBLE:
        if not _has_magic(path, OLE_MAGIC):
            return (
                f"> [错误] {path.name} 不是有效的旧版 Office 文件，"
                "可能是占位文件或已损坏。\n"
            )
        target = "pptx" if suffix == ".ppt" else "docx"
        return (
            f"> [跳过] {path.name} 是旧版二进制格式，无法直接解析。\n"
            f"> 请用 Office 另存为 .{target}，或运行：\n"
            f"> `soffice --headless --convert-to {target} \"{path}\" --outdir _work/`\n"
        )

    if suffix == ".pdf":
        if not _has_magic(path, b"%PDF"):
            return f"> [错误] {path.name} 不是有效的 PDF，可能是占位文件或已损坏。\n"
        return (
            f"> [跳过] {path.name} 是 PDF，请直接用 Read 工具读取（支持按页读）。\n"
            f"> 扫描版 PDF 没有文字层，需要先 OCR。\n"
        )

    if suffix in READ_DIRECTLY:
        return (
            f"> [跳过] {path.name} 是文本类文件，请直接用 Read 工具读取。\n"
        )

    return f"> [跳过] 不支持的文件类型：{path.name}\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="从 .pptx / .docx 抽取文本，输出 Markdown 大纲。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("paths", nargs="+", help="课件文件或文件夹，可传多个")
    parser.add_argument("-o", "--output", help="输出文件路径；不填则打印到终端")
    parser.add_argument(
        "--titles-only",
        action="store_true",
        help="只输出标题，用于快速生成目录大纲",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="保留 PPT 中的隐藏页（默认跳过）",
    )
    args = parser.parse_args()

    blocks: list[str] = []
    for path in iter_inputs(args.paths):
        try:
            blocks.append(convert(path, args.titles_only, args.include_hidden))
        except zipfile.BadZipFile:
            blocks.append(f"> [错误] {path.name} 不是有效的 Office 文件（可能已损坏或被加密）。\n")
        except ET.ParseError as exc:
            blocks.append(f"> [错误] {path.name} 的 XML 解析失败：{exc}\n")
        except Exception as exc:  # noqa: BLE001 - 兜底，避免整个批处理中断
            blocks.append(f"> [错误] 处理 {path.name} 时出错：{exc}\n")

    if not blocks:
        print("[提示] 没有找到可处理的文件。", file=sys.stderr)
        return 1

    text = "\n".join(blocks)

    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
        print(f"已写入：{output}")
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
