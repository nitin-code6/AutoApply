"""Reading a resume in the app: a Word file becomes safe HTML (headings, bold, bullet lists, tables; markup in the
text is shown as text), a PDF is served inline and may only be framed by this site, and other names are refused."""
import io
import unittest
import zipfile

from fastapi import HTTPException

from jobbot.api.routes import resumes
from jobbot.core import config, docview
from tests.helpers import temp_db

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def make_docx(body: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


def para(text, style="", bold=False, num=False):
    pstyle = '<w:pStyle w:val="%s"/>' % style if style else ""
    ppr = "<w:pPr>" + pstyle + ("<w:numPr/>" if num else "") + "</w:pPr>" if style or num else ""
    rpr = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return f"<w:p>{ppr}<w:r>{rpr}<w:t>{text}</w:t></w:r></w:p>"


class ResumeViewTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()

    def test_word_resume_as_html(self):
        body = (para("Asha K", "Title") + para("Experience", "Heading1") + para("Data Analyst Intern", bold=True)
                + para("Built a sales dashboard", num=True) + para("Cut report time by 30%", num=True)
                + para("&lt;script&gt;alert(1)&lt;/script&gt;")
                + "<w:tbl><w:tr><w:tc>" + para("SQL") + "</w:tc><w:tc>" + para("Excel") + "</w:tc></w:tr></w:tbl>")
        f = config.RESUME_DIR / "Asha.docx"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(make_docx(body))
        out = resumes.view_resume("Asha.docx")
        html = out["html"]
        self.assertIn("<h1>Asha K</h1>", html)
        self.assertIn("<h2>Experience</h2>", html)
        self.assertIn("<p><b>Data Analyst Intern</b></p>", html)
        self.assertIn("<ul>\n<li>Built a sales dashboard</li>\n<li>Cut report time by 30%</li>\n</ul>", html)
        self.assertIn("<table><tr><td>SQL</td><td>Excel</td></tr></table>", html)
        self.assertNotIn("<script>", html)                       # text that looks like markup stays text
        self.assertIn("&lt;script&gt;", html)

    def test_pdf_is_shown_inline_and_framed_only_by_this_site(self):
        f = config.RESUME_DIR / "Asha.pdf"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"%PDF-1.4 test")
        r = resumes.view_resume("Asha.pdf")
        self.assertEqual(r.media_type, "application/pdf")
        self.assertTrue(r.headers["content-disposition"].startswith("inline"))
        self.assertIn("frame-ancestors 'self'", r.headers["content-security-policy"])
        self.assertEqual(r.headers["x-frame-options"], "SAMEORIGIN")

    def test_unknown_or_broken_files(self):
        for name in ("../secrets.enc", "nope.docx"):
            with self.assertRaises(HTTPException):
                resumes.view_resume(name)
        f = config.RESUME_DIR / "Broken.docx"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"not a zip")
        with self.assertRaises(HTTPException) as e:
            resumes.view_resume("Broken.docx")
        self.assertEqual(e.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
