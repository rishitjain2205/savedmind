"""Turn a run_bench.py report into a Markdown table plus totals."""
import json, sys, statistics as stt

r = json.load(open(sys.argv[1]))
rows, done = [], []
for d in r["details"]:
    if d.get("status") != "done":
        rows.append(f"| {d['id']} | {d.get('status')} | | | | | | {d.get('reason','')[:70]} |")
        continue
    u = d["usage"]; done.append(d)
    res = f"{d.get('width')}x{d.get('height')}" if d.get("width") else "photo"
    rows.append(f"| {d['id']} | {d.get('title','')[:48]} | {d.get('duration') or 0:.0f}s | {res} {d.get('size_mb')}MB "
                f"| {d['frames']} | {u['tokens_in']:,} / {u['tokens_out']:,} | ${u['cost_usd']:.3f} | {d.get('total_s')}s |")
print("| id | what Claude saw | length | download | frames | tokens in / out | API-equiv | time |")
print("|---|---|---|---|---|---|---|---|")
print("\n".join(rows))
if done:
    ti = [d["usage"]["tokens_in"] for d in done]; to = [d["usage"]["tokens_out"] for d in done]
    c = [d["usage"]["cost_usd"] for d in done]; fr = [d["frames"] for d in done]
    print(f"\n{len(done)}/{len(r['details'])} understood. Per reel: median {stt.median(ti):,.0f} in / "
          f"{stt.median(to):,.0f} out tokens, mean ${stt.mean(c):.3f} API-equivalent, "
          f"median {stt.median(fr)} frames. Total ${sum(c):.2f}. Model {r['model']}.")
    lims = [d.get("limits") for d in done if d.get("limits")]
    if lims: print("usage windows first/last:", lims[0], lims[-1])
