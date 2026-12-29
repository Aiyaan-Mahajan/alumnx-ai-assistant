import io

import pytest
from docx import Document
from reportlab.pdfgen import canvas

from app import jobs, resume
from app.agent import kb, remove_unknown_links

EXPECTED = [  # question, heading that must be in the top 6 by keywords alone
    ("What is the fee for the accelerator with placement support?", "3. Our programs and curriculum"),
    ("When does the next cohort start?", "3.1 AI FDE Accelerator"),
    ("What is taught in week 4 RAG?", "Curriculum, week by week"),
    ("Who is the founder Vijender Pochampally?", "2. About Vijender"),
    ("How many leaders per mentorship cohort?", "3.2 Personalised AI Mentorship"),
    ("office address and phone", "Contact"),
    ("success stories of alumni placed at Tradl", "5.6 Success stories"),
    ("difference between ML engineer and AI engineer", "4.1 Know the roles"),
    ("prizes in the talent hunt", "6. FDE Talent Hunt"),
    ("how should I prepare for interviews", "4.6 Interview preparation"),
]


@pytest.mark.parametrize("question,heading", EXPECTED)
def test_keyword_search_finds_the_right_section(question, heading):
    scores = kb.keyword_scores(question)
    top = sorted(scores, key=scores.get, reverse=True)[:6]
    assert any(heading in kb.sections[i].title for i in top), [kb.sections[i].title for i in top]


def test_invented_links_are_removed():
    text = remove_unknown_links("Go to https://alumnx.com/blog or https://fake.example/apply or alumnx.com/secret", kb.source)
    assert "alumnx.com/blog" in text and "fake.example" not in text and "secret" not in text


def pdf(lines):
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer)
    for i, line in enumerate(lines):
        c.drawString(50, 800 - 15 * i, line)
    c.save()
    return buffer.getvalue()


RESUME = ["Asha Example", "asha@example.com  +91 98765 43210  linkedin.com/in/asha", "Hyderabad, Telangana 500084",
          "Backend developer 2019 - 2023, Python and FastAPI", "Improved throughput from 100000 to 250000 rows",
          "B.Tech, Computer Science, 2015 - 2019, CGPA 8.4"]


def test_contact_details_are_removed_but_work_history_stays():
    text = resume.redact(resume.extract_text("cv.pdf", pdf(RESUME)))
    for secret in ("asha@", "98765", "linkedin", "500084"):
        assert secret not in text
    for fact in ("2019 - 2023", "2015 - 2019", "FastAPI", "100000 to 250000", "8.4"):
        assert fact in text


def test_docx_tables_are_read():
    doc = Document()
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Skills", "Python, Kubernetes, " + "x" * 100
    buffer = io.BytesIO()
    doc.save(buffer)
    assert "Kubernetes" in resume.extract_text("cv.docx", buffer.getvalue())


@pytest.mark.parametrize("name,data", [("a.exe", b"MZ"), ("a.pdf", b"not a pdf"), ("a.pdf", b"%PDF-1.4 broken"),
                                       ("a.docx", b"PKbroken"), ("a.doc", b"x"), ("scan.pdf", pdf([""])),
                                       ("big.pdf", b"%PDF" + b"0" * 6_000_000)])
def test_bad_files_give_a_friendly_error(name, data):
    with pytest.raises(resume.ResumeError):
        resume.extract_text(name, data)


def test_job_layouts():
    a = jobs.parse_jobs({"result": [{"jobTitle": "Dev", "company": {"name": "X"}, "jobUrl": "https://a.b/1"}]}, [])
    b = jobs.parse_jobs({"result": '{"jobs": [{"title": "Dev", "link": "https://a.b/1"}]}'}, [])
    c = jobs.parse_jobs(None, ["Found 2 jobs\n\n1. **Dev**\nCompany: X\nLocation: Pune\nLink: https://a.b/1\n\n"
                               "2. **Data Scientist**\nCompany: Y\nhttps://a.b/2"])
    assert [j.url for j in a + b] == ["https://a.b/1"] * 2 and a[0].company == "X"
    assert [(j.title, j.company, j.url) for j in c] == [("Dev", "X", "https://a.b/1"), ("Data Scientist", "Y", "https://a.b/2")]
    assert jobs.parse_jobs(None, ['{"title": "Bad", "url": "javascript:alert(1)"}']) == []


def test_arguments_follow_the_tool_schema():
    schema = {"properties": {"skills": {"type": "array"}, "limit": {"type": "integer"}}, "required": ["skills"]}
    assert jobs.build_arguments(schema, "text", ["Python"]) == {"skills": ["Python"]}
    assert jobs.build_arguments({"properties": {"resume": {"type": "string"}}}, "text", ["Python"]) == {"resume": "text"}


def test_post_job_can_never_be_called(models):
    from tests import fakes
    with pytest.raises(jobs.JobsError):
        jobs.call_portal([("post_job", "x", [])])
    assert fakes.posted == []
