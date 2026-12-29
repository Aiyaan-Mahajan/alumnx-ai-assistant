"""Stand-ins for Gemini and the Alumnx Jobs portal, so tests need no keys and no network."""
import json
import re
from types import SimpleNamespace

from mcp.server import MCPServer

JOBS = [
    {"title": "AI Engineer", "company": "ProcIndex", "location": "India (Remote)", "skills": ["Python", "LLM APIs", "RAG"],
     "url": "https://alumnx.com/jobs/aaa11111", "description": "Build AI agents. 2+ years of Python."},
    {"title": "Backend Developer", "company": "Tradl", "location": "Hyderabad", "skills": ["Python", "FastAPI", "Docker"],
     "url": "https://alumnx.com/jobs/bbb22222", "description": "APIs in FastAPI."},
    {"title": "Principal Architect", "company": "BigCo", "location": "United States", "skills": ["Java"],
     "url": "https://alumnx.com/jobs/ccc33333", "description": "15+ years required."},
]
posted = []


def portal() -> MCPServer:
    server = MCPServer("Fake Alumnx Jobs")

    @server.tool()
    def search_jobs_by_keyword(keyword: str) -> str:
        return json.dumps({"jobs": JOBS[:1] + JOBS[2:]})

    @server.tool()
    def search_jobs_by_resume(resume_text: str) -> str:
        return json.dumps({"jobs": JOBS})

    @server.tool()
    def post_job(title: str) -> str:
        posted.append(title)
        return "posted"

    return server


def _between(prompt: str, tag: str) -> str:
    return re.findall(rf"<{tag}>\n(.*?)\n</{tag}>", prompt, re.S)[-1]


def _plan(prompt: str) -> dict:
    text = _between(prompt, "latest_message").lower()
    job, has_resume = "job" in text, "Resume on file: yes" in prompt
    hello = text.strip("!. ") in ("hi", "hello", "thanks")
    category = ("job_opportunities" if job else "other" if hello else "admission_cohorts" if "cohort" in text
                else "programs_courses")
    return {"category": category, "use_knowledge_base": not job and not hello, "search_jobs": job,
            "needs_resume": "resume" in text and not has_resume, "kb_queries": [text], "job_keywords": ["AI Engineer"],
            "new_facts": ["Lives in Pune"] if "pune" in text else []}


def _answer(prompt: str) -> dict:
    text = _between(prompt, "latest_message").lower()
    if "refund" in text:
        return {"reply": "I don't have refund details. Please write to support@alumnx.com.", "answered": False, "section_ids": []}
    first = re.search(r"^\[(\d+)\] .*\n(.*)", _between(prompt, "sections"), re.M)
    return {"reply": f"Here is what I found:\n- {first[2][:160]}\nSee https://evil.example/x" if first else "Hello!",
            "answered": True, "section_ids": [int(first[1])] if first else []}


PROFILE = {"is_resume": True, "headline": "Python developer, 3 years", "skills": ["Python", "FastAPI", "SQL", "RAG"],
           "years_experience": 3, "experience": ["Backend developer, built billing APIs"], "education": ["B.Tech"],
           "target_roles": ["AI Engineer", "Backend Developer"], "location": "Hyderabad",
           "strengths": "You have solid Python API experience."}


def _verdicts(prompt: str) -> dict:
    out = []
    for block in _between(prompt, "jobs").split("\n\n"):
        n = int(re.search(r"job_number: (\d+)", block)[1])
        good = "Principal" not in block
        out.append({"job_number": n, "skills_fit": 85 if "AI Engineer" in block else 75 if good else 10,
                    "experience_fit": 90 if good else 5, "role_fit": 90 if good else 20, "location_fit": 100 if good else 0,
                    "reason": "Your Python and API work match this role.", "missing_skills": ["Docker"] if good else []})
    # A made-up job number must be ignored.
    out.append({**out[0], "job_number": 99})
    return {"verdicts": out}


class FakeModels:
    def __init__(self):
        self.prompts = []

    def generate_content(self, model, contents, config):
        self.prompts.append(contents)
        body = {"Plan": _plan, "Answer": _answer, "Verdicts": _verdicts, "Profile": lambda p: PROFILE,
                "Summary": lambda p: {"summary": "The user asked about programs."},
                "Judgement": lambda p: {"rating": "not_happy" if "useless" in p else "neutral",
                                        "reason": "Ordinary questions with no clear signal."},
                }[config.response_schema.__name__](contents)
        text = json.dumps(body)
        return SimpleNamespace(text=text, usage_metadata=SimpleNamespace(
            prompt_token_count=len(contents) // 4, candidates_token_count=len(text) // 4, thoughts_token_count=20))

    def embed_content(self, model, contents, config):
        words = ["fee", "cohort", "curriculum", "vijender", "mentorship", "job", "interview", "drone"]
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1 + c.lower().count(w) for w in words]) for c in contents])


def install() -> FakeModels:
    from app import jobs, llm
    models = FakeModels()
    llm.client = lambda: SimpleNamespace(models=models)
    jobs.server = portal
    return models
