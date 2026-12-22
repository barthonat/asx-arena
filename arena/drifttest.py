"""How much of a news jump's follow-through happens in the first 2 days? Plus NEXTDC around Oct 2026."""
import json
import numpy as np
from . import config, signals, data

def main():
    md = data.build_market_data(first_run=False, period="10y", shorts_backfill_days=10, with_announcements=False, with_macro=False)
    F = signals.Features(md)
    P = signals.params_for("earnings")
    C, L, B, N = F.C, F.L, F.B, len(F.dates)
    start = max(config.MIN_HISTORY, 260)
    lp, _ = F.events(P["jump"], P["vol_mult"])
    rows = []
    with np.errstate(invalid="ignore", divide="ignore"):
        ev = (F.ex1 >= P["jump"]) & (F.vol_ratio >= P["vol_mult"])
    for i, j in zip(*np.where(ev)):
        if i < start or i + 40 >= N or np.isnan(C[i, j]) or np.isnan(C[i + 40, j]): continue
        x = lambda a, b: C[b, j] / C[a, j] - B[b] / B[a]
        held2 = np.nanmin(C[i:i + 3, j]) >= L[i, j]
        rows.append((x(i, i + 1), x(i, i + 2), x(i, i + 10), x(i, i + 40), x(i + 2, i + 40), held2, x(i + 1, i + 2)))
    a = np.array(rows, dtype=float)
    h = a[:, 5] == 1
    def s(v): v = v[~np.isnan(v)]; return {"mean": round(float(v.mean()) * 100, 2), "median": round(float(np.median(v)) * 100, 2), "n": int(len(v)),
                                             "pct_pos": round(float((v > 0).mean()) * 100, 1)}
    out = {"events": len(a),
           "all": {"d0_d1": s(a[:, 0]), "d0_d2": s(a[:, 1]), "d0_d10": s(a[:, 2]), "d0_d40": s(a[:, 3])},
           "held2": {"share": round(float(h.mean()) * 100, 1), "d0_d2": s(a[h, 1]), "d2_d40": s(a[h, 4]), "d0_d40": s(a[h, 3])},
           "failed2": {"d0_d40": s(a[~h, 3]), "d0_d2": s(a[~h, 1])}}
    j = F.col.get("NXT.AX")
    if j is not None:
        k0 = int(F.dates.searchsorted(np.datetime64("2026-09-20")))
        out["nxt"] = [{"d": str(F.dates[k].date()), "c": round(float(C[k, j]), 2), "chg": round(float(C[k, j] / C[k - 1, j] - 1) * 100, 1),
                       "ex": round(float(F.ex1[k, j]) * 100, 1), "vol": round(float(F.vol_ratio[k, j]), 1)} for k in range(k0, N)]
    print("RESULT", json.dumps(out))

if __name__ == "__main__":
    main()
