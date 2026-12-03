"""임시: navercafe.fetch 시험."""
from src.sources import navercafe
for j in navercafe.fetch(max_detail=8):
    print("JOB", j.source_id, "|", j.org, "|", j.title[:60], "|", j.deadline, "|", j.location, "| url", j.url)
    print("    ORIGIN", (j.extra.get("origin_text") or "")[:400])
