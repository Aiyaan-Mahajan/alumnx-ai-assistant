"""Check your Alumnx Jobs link: python -m scripts.check_jobs "AI Engineer"
Prints the tools and the jobs our parser understood. Never prints the link itself."""
import sys

import anyio
from mcp import Client

from app import jobs


async def tools():
    async with Client(jobs.server(), read_timeout_seconds=25) as client:
        for tool in (await client.list_tools()).tools:
            print(f"- {tool.name}{'' if tool.name in jobs.ALLOWED_TOOLS else ' (blocked by our allow-list)'}: "
                  f"{list(tool.input_schema.get('properties', {}))}")

keyword = sys.argv[1] if len(sys.argv) > 1 else "AI Engineer"
try:
    anyio.run(tools)
    for name, text in (("search_jobs_by_keyword", keyword), ("search_jobs_by_resume", "Python developer, 3 years. Skills: Python, FastAPI, RAG")):
        found = jobs.call_portal([(name, text, ["Python", "FastAPI", "RAG"])])[0]
        print(f"\n{name}: {len(found)} jobs understood")
        for job in found[:3]:
            print(f"  {job.title} | {job.company} | {job.location} | {job.url}")
except Exception as e:
    sys.exit(f"Could not reach the portal ({type(e).__name__}). Check ALUMNX_MCP_URL.")
