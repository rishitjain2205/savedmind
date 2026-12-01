"""Benchmark: process a list of reel links end to end and write a JSON report."""
import json, sys, time
from savedmind import config, pipeline
from savedmind.store import Store

urls = [l.strip() for l in open(sys.argv[1]) if l.strip()]
out = sys.argv[2]
s = config.load(); s.ensure_dirs()
if len(sys.argv) > 3:
    s.model = sys.argv[3]
st = Store(s.db_path)
st.add_saved([pipeline.entry_for_url(u) for u in urls])
details = []
t0 = time.time()
for item in st.queued():
    print("->", item["url"], flush=True)
    try:
        d = pipeline.process_item(item, s, st)
    except Exception as e:
        d = {"id": item["id"], "status": "error", "reason": repr(e)[:300]}
    details.append(d)
    print("   ", json.dumps({k: d.get(k) for k in ("status","title","frames","duration","width","height","size_mb","usage","limits","reason","total_s")}, default=str), flush=True)
    json.dump({"model": s.model, "details": details, "wall_s": round(time.time()-t0,1)}, open(out, "w"), indent=1, default=str)
    time.sleep(3)
print("DONE", round(time.time()-t0,1))
