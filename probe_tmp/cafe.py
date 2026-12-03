"""임시: navercafe.fetch 시험."""
from src.sources import navercafe
for j in navercafe.fetch(max_detail=12):
    print("JOB", j.source_id, "|", j.org, "|", j.title[:70], "|", j.deadline, j.extra.get("deadline_time"), "|", j.location, "| imgs", len(j.extra.get("image_urls") or []))
    print("   ", (j.extra.get("site_text") or "")[:500])
