"""A Word resume as safe, readable HTML for the in-app viewer: headings, paragraphs, bold and italic text, bullet lists
and tables. Read straight from the .docx XML; every piece of text is escaped, nothing from the file is trusted as markup."""
import html
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_XML = 8 * 1024 * 1024  # a resume's document.xml is far smaller; refuse anything absurd


def _run_text(run) -> str:
    parts = []
    for node in run:
        if node.tag == W + "t":
            parts.append(html.escape(node.text or ""))
        elif node.tag == W + "tab":
            parts.append("&emsp;")
        elif node.tag in (W + "br", W + "cr"):
            parts.append("<br>")
    text = "".join(parts)
    if not text:
        return ""
    props = run.find(W + "rPr")
    if props is not None:
        if props.find(W + "b") is not None and props.find(W + "b").get(W + "val") not in ("0", "false"):
            text = f"<b>{text}</b>"
        if props.find(W + "i") is not None and props.find(W + "i").get(W + "val") not in ("0", "false"):
            text = f"<i>{text}</i>"
    return text


def _paragraph(p) -> tuple[str, str]:
    """(kind, inner html): kind is h1, h2, h3, li or p."""
    inner = "".join(_run_text(r) for r in p.iter(W + "r"))
    props = p.find(W + "pPr")
    style = ""
    is_list = False
    if props is not None:
        st = props.find(W + "pStyle")
        style = (st.get(W + "val") or "") if st is not None else ""
        is_list = props.find(W + "numPr") is not None
    s = style.lower()
    if s == "title":
        return "h1", inner
    if s.startswith("heading1") or s == "heading 1":
        return "h2", inner
    if s.startswith("heading"):
        return "h3", inner
    if is_list or "list" in s:
        return "li", inner
    return "p", inner


def docx_html(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > MAX_XML:
            raise ValueError("This document is too large to show.")
        root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(W + "body")
    out, in_list = [], False
    for node in list(body) if body is not None else []:
        if node.tag == W + "p":
            kind, inner = _paragraph(node)
            if kind == "li":
                if not in_list:
                    out.append("<ul>")
                    in_list = True
                out.append(f"<li>{inner}</li>")
                continue
            if in_list:
                out.append("</ul>")
                in_list = False
            if inner.strip():
                out.append(f"<{kind}>{inner}</{kind}>")
        elif node.tag == W + "tbl":
            if in_list:
                out.append("</ul>")
                in_list = False
            rows = []
            for tr in node.iter(W + "tr"):
                cells = []
                for tc in tr.findall(W + "tc"):
                    text = "<br>".join(i for i in ("".join(_run_text(r) for r in p.iter(W + "r")) for p in tc.iter(W + "p")) if i)
                    cells.append(f"<td>{text}</td>")
                rows.append("<tr>" + "".join(cells) + "</tr>")
            out.append("<table>" + "".join(rows) + "</table>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)
