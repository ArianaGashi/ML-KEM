#!/usr/bin/env python3
"""Statistical analysis of the extended ML-KEM experiments (Python standard library only).

    python3 analysis/analyze.py results/raw/<session> [--out results/analysis/<session>]

Inputs (written by scripts/run-experiments.sh):
    backend/backend_<tfm>_run<k>.json + .csv.gz        backend micro-benchmarks
    e2e/<tfm>/run<k>/ML-KEM-<lvl>.raw.csv.gz + metrics  sequential end-to-end HTTPS (k6 raw samples)
    browser/**/browser_<tfm>_run<k>_ML-KEM-<lvl>.csv    sequential end-to-end HTTPS from the Angular benchmark tab
    load/<tfm>/ML-KEM-<lvl>/vus<N>/run<k>/summary.json + metrics.csv + timing.json   concurrency (k6 summaries)

Statistical unit for inference is the independent run (a fresh process); iterations/requests inside a run are
not treated as independent replicates. Pooled per-iteration statistics are reported descriptively only.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import datetime as dt
import gzip
import itertools
import json
import math
import re
import statistics
from array import array
from collections import defaultdict
from pathlib import Path

PRACTICAL_THRESHOLD = 0.05  # |relative difference| >= 5 % of the median is considered practically relevant (pre-registered)
RUNTIME_ORDER = ["net9.0", "net10.0", "net11.0"]
LEVEL_ORDER = ["ML-KEM-512", "ML-KEM-768", "ML-KEM-1024"]
OP_ORDER = ["keygen", "encaps", "decaps", "encrypt", "decrypt", "dkcheck"]


# ----------------------------------------------------------------------------------------------------------------------
# Statistics
# ----------------------------------------------------------------------------------------------------------------------
def percentile(sorted_vals, p):
    """Linear interpolation between closest ranks (numpy default / Hyndman-Fan type 7)."""
    if not sorted_vals:
        return math.nan
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = p / 100 * (len(sorted_vals) - 1)
    lo, hi = math.floor(rank), math.ceil(rank)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (rank - lo)


def describe(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return {"n": 0}
    mean = math.fsum(vals) / n
    var = math.fsum((v - mean) ** 2 for v in vals) / (n - 1) if n > 1 else 0.0
    sd = math.sqrt(var)
    return {
        "n": n, "mean": mean, "median": percentile(vals, 50), "sd": sd, "variance": var,
        "cv": sd / mean if mean else math.nan, "min": vals[0], "max": vals[-1],
        "p50": percentile(vals, 50), "p95": percentile(vals, 95), "p99": percentile(vals, 99), "p999": percentile(vals, 99.9),
    }


def _betacf(a, b, x):
    tiny, eps = 1e-300, 3e-16
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c; c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c; c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < eps:
            break
    return h


def betainc(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbeta) * _betacf(a, b, x) / a
    return 1 - math.exp(lbeta) * _betacf(b, a, 1 - x) / b


def t_sf_two_sided(t, df):
    return betainc(df / 2, 0.5, df / (df + t * t))


def t_critical(df, alpha=0.05):
    lo, hi = 0.0, 1000.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_sf_two_sided(mid, df) > alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def ci95(values):
    n = len(values)
    if n < 2:
        return (math.nan, math.nan)
    m = statistics.fmean(values)
    half = t_critical(n - 1) * statistics.stdev(values) / math.sqrt(n)
    return (m - half, m + half)


def welch(a, b):
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return math.nan, math.nan, math.nan
    va, vb = statistics.variance(a) / na, statistics.variance(b) / nb
    if va + vb == 0:
        return math.nan, math.nan, math.nan
    t = (statistics.fmean(a) - statistics.fmean(b)) / math.sqrt(va + vb)
    df = (va + vb) ** 2 / ((va ** 2) / (na - 1) + (vb ** 2) / (nb - 1))
    return t, df, t_sf_two_sided(abs(t), df)


def hedges_g(a, b):
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return math.nan
    sp = math.sqrt(((na - 1) * statistics.variance(a) + (nb - 1) * statistics.variance(b)) / (na + nb - 2))
    if sp == 0:
        return math.nan
    j = 1 - 3 / (4 * (na + nb) - 9)
    return j * (statistics.fmean(a) - statistics.fmean(b)) / sp


def mann_whitney(a, b):
    """Two-sided Mann-Whitney U. Exact permutation distribution for small samples, normal approximation otherwise."""
    na, nb = len(a), len(b)
    if na == 0 or nb == 0:
        return math.nan, math.nan
    u = sum(1.0 if x > y else 0.5 if x == y else 0.0 for x in a for y in b)
    if na + nb <= 16:
        pooled = list(a) + list(b)
        count = total = 0
        mu = na * nb / 2
        obs = abs(u - mu)
        for idx in itertools.combinations(range(na + nb), na):
            s = set(idx)
            xa = [pooled[i] for i in idx]
            xb = [pooled[i] for i in range(na + nb) if i not in s]
            uu = sum(1.0 if x > y else 0.5 if x == y else 0.0 for x in xa for y in xb)
            total += 1
            count += abs(uu - mu) >= obs - 1e-12
        return u, count / total
    mu, sigma = na * nb / 2, math.sqrt(na * nb * (na + nb + 1) / 12)
    z = (abs(u - mu) - 0.5) / sigma
    return u, math.erfc(z / math.sqrt(2))


def cliffs_delta(a, b):
    """P(a > b) - P(a < b), computed in O(n log n)."""
    sb = sorted(b)
    nb = len(sb)
    if not a or not nb:
        return math.nan
    greater = less = 0
    for x in a:
        greater += bisect.bisect_left(sb, x)
        less += nb - bisect.bisect_right(sb, x)
    return (greater - less) / (len(a) * nb)


def holm(pvalues):
    idx = [i for i, p in enumerate(pvalues) if not math.isnan(p)]
    order = sorted(idx, key=lambda i: pvalues[i])
    adjusted = [math.nan] * len(pvalues)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(order) - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted


# ----------------------------------------------------------------------------------------------------------------------
# Output helpers
# ----------------------------------------------------------------------------------------------------------------------
def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k)) for k in keys})


def fmt(v):
    if isinstance(v, float):
        return "" if math.isnan(v) else f"{v:.6g}"
    return v


def sort_key(*fields):
    def key(r):
        out = []
        for f in fields:
            v = r.get(f)
            for order in (RUNTIME_ORDER, LEVEL_ORDER, OP_ORDER):
                if v in order:
                    v = order.index(v)
                    break
            out.append(v if isinstance(v, (int, float)) else str(v))
        return out
    return key


def tex_escape(s):
    # Escape _ and % unless already escaped (headers may contain "\\%").
    return re.sub(r"(?<!\\)([_%])", r"\\\1", str(s))


def latex_table(path, caption, label, columns, rows, wide=False):
    """columns: list of (header, key, format). wide=True spans both columns (table*)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    env = "table*" if wide else "table"
    lines = [rf"\begin{{{env}}}[!t]", r"\centering", rf"\caption{{{caption}}}", rf"\label{{{label}}}",
             r"\footnotesize", r"\setlength{\tabcolsep}{3pt}",
             r"\begin{tabular}{" + "l" * 1 + "r" * (len(columns) - 1) + "}", r"\hline",
             " & ".join(tex_escape(c[0]) for c in columns) + r" \\", r"\hline"]
    for r in rows:
        cells = []
        for _, key, f in columns:
            v = r.get(key) if isinstance(key, str) else key(r)
            cells.append(tex_escape(v) if isinstance(v, str) else ("--" if v is None or (isinstance(v, float) and math.isnan(v)) else format(v, f)))
        lines.append(" & ".join(cells) + r" \\")
    lines += [r"\hline", r"\end{tabular}", rf"\end{{{env}}}", ""]
    path.write_text("\n".join(lines))


def pgf_lines(path, title, xlabel, ylabel, series, xmode=None, ymode=None, legend_pos="north west"):
    """series: list of (legend, [(x, y, yerr)])."""
    path.parent.mkdir(parents=True, exist_ok=True)
    opts = [f"title={{{title}}}", f"xlabel={{{xlabel}}}", f"ylabel={{{ylabel}}}", "width=\\columnwidth", "height=5.2cm",
            "grid=major", "grid style={gray!25}", f"legend pos={legend_pos}", "legend style={font=\\scriptsize}",
            "tick label style={font=\\scriptsize}", "label style={font=\\small}", "title style={font=\\small}"]
    if xmode:
        opts.append(f"xmode={xmode}")
    if ymode:
        opts.append(f"ymode={ymode}")
    xs = sorted({p[0] for _, pts in series for p in pts})
    if xmode == "log":
        opts.append("xtick={" + ",".join(str(x) for x in xs) + "}")
        opts.append("xticklabels={" + ",".join(str(x) for x in xs) + "}")
    lines = [r"\begin{tikzpicture}", r"\begin{axis}[" + ", ".join(opts) + "]"]
    for name, pts in series:
        lines.append(r"\addplot+[mark size=1.5pt, error bars/.cd, y dir=both, y explicit] table[x=x, y=y, y error=e] {")
        lines.append("x y e")
        for x, y, e in pts:
            lines.append(f"{x} {y:.6g} {0 if e is None or math.isnan(e) else e:.6g}")
        lines.append("};")
        lines.append(rf"\addlegendentry{{{tex_escape(name)}}}")
    lines += [r"\end{axis}", r"\end{tikzpicture}", ""]
    path.write_text("\n".join(lines))


def pgf_bars(path, title, ylabel, categories, series, ymin=0):
    """Grouped bar chart. categories: x labels; series: list of (legend, [(value, err)] aligned with categories)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cats = ",".join(tex_escape(c) for c in categories)
    lines = [r"\begin{tikzpicture}", r"\begin{axis}[ybar, bar width=5pt, width=\columnwidth, height=5.2cm, "
             rf"title={{{title}}}, ylabel={{{ylabel}}}, symbolic x coords={{{cats}}}, xtick=data, ymin={ymin}, "
             r"x tick label style={rotate=30, anchor=east, font=\scriptsize}, tick label style={font=\scriptsize}, "
             r"legend style={font=\scriptsize, at={(0.5,1.02)}, anchor=south, legend columns=-1}, enlarge x limits=0.08, "
             r"grid=major, grid style={gray!25}, label style={font=\small}, title style={font=\small, yshift=12pt}]"]
    for name, vals in series:
        coords = " ".join(f"({tex_escape(c)},{v:.6g}) +- (0,{0 if e is None or math.isnan(e) else e:.6g})"
                          for c, (v, e) in zip(categories, vals) if v is not None and not math.isnan(v))
        lines.append(rf"\addplot+[error bars/.cd, y dir=both, y explicit] coordinates {{{coords}}};")
        lines.append(rf"\addlegendentry{{{tex_escape(name)}}}")
    lines += [r"\end{axis}", r"\end{tikzpicture}", ""]
    path.write_text("\n".join(lines))


# ----------------------------------------------------------------------------------------------------------------------
# Backend micro-benchmarks
# ----------------------------------------------------------------------------------------------------------------------
def analyze_backend(raw_dir, out):
    files = sorted((raw_dir / "backend").glob("backend_*_run*.json"))
    if not files:
        return None
    samples = defaultdict(dict)       # (runtime, level, op) -> {run: array(ms)}
    meta = defaultdict(dict)          # (runtime, level, op) -> {run: result json}
    envs = {}
    for jf in files:
        summary = json.loads(jf.read_text())
        runtime = re.match(r"backend_(net[\d.]+)_run", jf.name).group(1)
        run = summary["run"]
        envs.setdefault(runtime, summary["environment"])
        for r in summary["results"]:
            meta[(runtime, r["level"], r["operation"])][run] = r
        with gzip.open(jf.with_name(summary["rawFile"]), "rt") as f:
            reader = csv.reader(f)
            next(reader)
            for rt, _, level, op, _, ns in reader:
                key = (rt, level, op)
                if run not in samples[key]:
                    samples[key][run] = array("d")
                samples[key][run].append(float(ns) / 1e6)

    rows = []
    for key in sorted(samples, key=lambda k: sort_key("r", "l", "o")({"r": k[0], "l": k[1], "o": k[2]})):
        runtime, level, op = key
        runs = samples[key]
        pooled = describe([v for a in runs.values() for v in a])
        run_means = [statistics.fmean(a) for a in runs.values()]
        run_medians = [statistics.median(a) for a in runs.values()]
        run_p99 = [percentile(sorted(a), 99) for a in runs.values()]
        lo, hi = ci95(run_means)
        mlo, mhi = ci95(run_medians)
        m = list(meta[key].values())
        rows.append({
            "runtime": runtime, "level": level, "operation": op, "runs": len(runs), "n_pooled": pooled["n"],
            "mean_ms": statistics.fmean(run_means), "mean_ci95_lo": lo, "mean_ci95_hi": hi,
            "median_ms": statistics.fmean(run_medians), "median_ci95_lo": mlo, "median_ci95_hi": mhi,
            "sd_between_runs_ms": statistics.stdev(run_means) if len(run_means) > 1 else math.nan,
            "pooled_sd_ms": pooled["sd"], "pooled_variance_ms2": pooled["variance"], "pooled_cv": pooled["cv"],
            "pooled_min_ms": pooled["min"], "pooled_max_ms": pooled["max"],
            "pooled_p50_ms": pooled["p50"], "pooled_p95_ms": pooled["p95"], "pooled_p99_ms": pooled["p99"],
            "pooled_p999_ms": pooled["p999"], "p99_mean_of_runs_ms": statistics.fmean(run_p99),
            "throughput_ops_per_s": statistics.fmean(x["throughputOpsPerSec"] for x in m),
            "allocated_bytes_per_op": statistics.fmean(x["allocatedBytesPerOp"] for x in m),
            "gen0_per_10k_ops": statistics.fmean(x["gc"]["gen0"] / x["n"] * 1e4 for x in m),
            "gen1_per_10k_ops": statistics.fmean(x["gc"]["gen1"] / x["n"] * 1e4 for x in m),
            "gen2_per_10k_ops": statistics.fmean(x["gc"]["gen2"] / x["n"] * 1e4 for x in m),
            "gc_pause_ms_per_10k_ops": statistics.fmean(x["gc"]["pauseMs"] / x["n"] * 1e4 for x in m),
            "_run_means": run_means, "_run_medians": run_medians, "_pooled": [v for a in runs.values() for v in a],
        })
    public = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    write_csv(out / "backend_summary.csv", public)

    # Runtime comparisons (run-level inference, Holm-corrected across the family).
    by = {(r["runtime"], r["level"], r["operation"]): r for r in rows}
    comps = []
    for level in LEVEL_ORDER:
        for op in OP_ORDER:
            for a, b in (("net9.0", "net11.0"), ("net10.0", "net11.0"), ("net9.0", "net10.0")):
                ra, rb = by.get((a, level, op)), by.get((b, level, op))
                if not ra or not rb:
                    continue
                t, df, p = welch(ra["_run_means"], rb["_run_means"])
                _, pmw = mann_whitney(ra["_run_medians"], rb["_run_medians"])
                rel = rb["median_ms"] / ra["median_ms"] - 1  # change relative to the baseline (pre-registered definition)
                comps.append({
                    "level": level, "operation": op, "baseline": a, "candidate": b,
                    "baseline_median_ms": ra["median_ms"], "candidate_median_ms": rb["median_ms"],
                    "speedup_median": ra["median_ms"] / rb["median_ms"], "speedup_mean": ra["mean_ms"] / rb["mean_ms"],
                    "relative_change_pct": (rb["median_ms"] / ra["median_ms"] - 1) * 100,
                    "welch_t": t, "welch_df": df, "welch_p": p, "mannwhitney_p": pmw,
                    "hedges_g": hedges_g(ra["_run_means"], rb["_run_means"]),
                    "cliffs_delta_pooled": cliffs_delta(ra["_pooled"], rb["_pooled"]),
                    "practically_relevant": abs(rel) >= PRACTICAL_THRESHOLD,
                    "alloc_bytes_change_pct": (rb["allocated_bytes_per_op"] / ra["allocated_bytes_per_op"] - 1) * 100,
                })
    for name in ("welch_p", "mannwhitney_p"):
        for c, adj in zip(comps, holm([c[name] for c in comps])):
            c[name + "_holm"] = adj
    for c in comps:
        c["statistically_significant"] = (not math.isnan(c["welch_p_holm"])) and c["welch_p_holm"] < 0.05
    write_csv(out / "backend_runtime_comparisons.csv", comps)

    # Tables and figures
    latex_table(out / "tables" / "backend.tex",
                "Backend ML-KEM execution time on Apple M4 (macOS, ARM64): mean of per-run medians and means [95\\% CI over runs], pooled P99.",
                "tab:backend", [("Runtime", "runtime", ""), ("Variant", "level", ""), ("Operation", "operation", ""),
                                ("Median (ms)", "median_ms", ".4f"),
                                ("Mean (ms)", lambda r: f"{r['mean_ms']:.4f} [{r['mean_ci95_lo']:.4f}, {r['mean_ci95_hi']:.4f}]", ""),
                                ("P99 (ms)", "pooled_p99_ms", ".4f"), ("Alloc (B/op)", "allocated_bytes_per_op", ".0f")],
                [r for r in public if r["operation"] in ("keygen", "encaps", "decaps")])
    for op in OP_ORDER:
        series = []
        for rt in RUNTIME_ORDER:
            vals = []
            for level in LEVEL_ORDER:
                r = by.get((rt, level, op))
                vals.append((r["median_ms"] * 1000, (r["median_ci95_hi"] - r["median_ms"]) * 1000) if r else (math.nan, None))
            if any(not math.isnan(v) for v, _ in vals):
                series.append((rt, vals))
        if series:
            pgf_bars(out / "figures" / f"backend_{op}.tex", f"Backend {op} (median, 95\\% CI)", r"Time ($\mu$s)", LEVEL_ORDER, series)
    return {"rows": public, "comparisons": comps, "environments": envs, "_by": by}


# ----------------------------------------------------------------------------------------------------------------------
# Sequential end-to-end (k6 raw samples)
# ----------------------------------------------------------------------------------------------------------------------
def read_k6_raw(path):
    """Return per-request dicts for phase=measure, joined on the 'req' metadata key."""
    reqs = defaultdict(dict)
    with gzip.open(path, "rt", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = row["metric_name"]
            if name not in ("http_req_duration", "http_req_failed", "srv_total", "srv_svc", "srv_kem",
                            "http_req_waiting", "http_req_tls_handshaking", "http_req_connecting", "http_req_sending",
                            "http_req_receiving"):
                continue
            tags = dict(kv.split("=", 1) for kv in row.get("extra_tags", "").split("&") if "=" in kv)
            if tags.get("phase") != "measure":
                continue
            md = dict(kv.split("=", 1) for kv in row.get("metadata", "").split("&") if "=" in kv)
            req = md.get("req")
            if req is None:
                continue
            reqs[req][name] = float(row["metric_value"])
            if name == "http_req_duration":
                reqs[req]["proto"] = f'{row.get("proto", "")} {row.get("tls_version", "")}'.strip()
    return [r for r in reqs.values() if "http_req_duration" in r]


def read_browser_csv(path):
    """Per-request dicts (phase=measure) from the Angular benchmark tab, normalised to the k6 field names."""
    reqs = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            if r["phase"] != "measure":
                continue
            req = {"http_req_duration": float(r["client_ms"]), "http_req_failed": 0.0 if r["status"] == "200" else 1.0,
                   "proto": "browser"}
            for src, dst in (("srv_total_ms", "srv_total"), ("srv_svc_ms", "srv_svc"), ("srv_kem_ms", "srv_kem")):
                if r[src]:
                    req[dst] = float(r[src])
            reqs.append(req)
    return reqs


def run_stats(reqs):
    dur = [r["http_req_duration"] for r in reqs]
    ok = [r for r in reqs if all(k in r for k in ("srv_total", "srv_svc", "srv_kem"))]
    mean = lambda xs: statistics.fmean(xs) if xs else math.nan
    stats = describe(dur)
    share = sorted(r["srv_kem"] / r["http_req_duration"] * 100 for r in ok if r["http_req_duration"] > 0)
    return {
        "describe": stats, "durations": dur,
        "client_and_network_ms": mean([r["http_req_duration"] - r["srv_total"] for r in ok]),
        "framework_ms": mean([r["srv_total"] - r["srv_svc"] for r in ok]),
        "service_non_kem_ms": mean([r["srv_svc"] - r["srv_kem"] for r in ok]),
        "kem_ms": mean([r["srv_kem"] for r in ok]),
        "server_total_ms": mean([r["srv_total"] for r in ok]),
        "kem_share_of_mean_pct": mean([r["srv_kem"] for r in ok]) / stats["mean"] * 100 if ok else math.nan,
        "kem_share_median_pct": percentile(share, 50), "kem_share_p95_pct": percentile(share, 95),
        "error_rate": mean([r.get("http_req_failed", 0.0) for r in reqs]),
        "tls_handshakes": sum(1 for r in reqs if r.get("http_req_tls_handshaking", 0) > 0),
        "proto": ",".join(sorted({r.get("proto", "") for r in reqs})),
    }


def analyze_e2e(raw_dir, out):
    """Sequential E2E measured by k6 (headless client)."""
    per_run = defaultdict(dict)  # (runtime, level) -> {run: stats}
    for f in sorted((raw_dir / "e2e").glob("*/run*/ML-KEM-*.raw.csv.gz")):
        per_run[(f.parts[-3], f.name.split(".raw")[0])][int(f.parts[-2][3:])] = run_stats(read_k6_raw(f))
    return aggregate_e2e(per_run, out, "e2e", "k6, keep-alive, loopback")


def analyze_browser(raw_dir, out):
    """Sequential E2E measured in the browser by the Angular benchmark tab (replicates the original method)."""
    per_run = defaultdict(dict)
    for f in sorted((raw_dir / "browser").rglob("browser_*_run*_ML-KEM-*.csv")):
        m = re.match(r"browser_(net[\d.]+)_run(\d+)_(ML-KEM-\d+)\.csv", f.name)
        per_run[(m.group(1), m.group(3))][int(m.group(2))] = run_stats(read_browser_csv(f))
    return aggregate_e2e(per_run, out, "browser", "Angular in the browser, performance.now()")


def aggregate_e2e(per_run, out, name, client):
    if not per_run:
        return None
    rows = []
    for (runtime, level), runs in sorted(per_run.items(), key=lambda kv: sort_key("r", "l")({"r": kv[0][0], "l": kv[0][1]})):
        rv = list(runs.values())
        means = [x["describe"]["mean"] for x in rv]
        medians = [x["describe"]["median"] for x in rv]
        pooled = describe([d for x in rv for d in x["durations"]])
        lo, hi = ci95(means)
        row = {"runtime": runtime, "level": level, "runs": len(rv), "n_pooled": pooled["n"],
               "mean_ms": statistics.fmean(means), "mean_ci95_lo": lo, "mean_ci95_hi": hi,
               "median_ms": statistics.fmean(medians), "pooled_sd_ms": pooled["sd"], "pooled_cv": pooled["cv"],
               "pooled_min_ms": pooled["min"], "pooled_max_ms": pooled["max"], "pooled_p95_ms": pooled["p95"],
               "pooled_p99_ms": pooled["p99"], "pooled_p999_ms": pooled["p999"],
               "p95_mean_of_runs_ms": statistics.fmean(x["describe"]["p95"] for x in rv),
               "p99_mean_of_runs_ms": statistics.fmean(x["describe"]["p99"] for x in rv)}
        for k in ("client_and_network_ms", "framework_ms", "service_non_kem_ms", "kem_ms", "server_total_ms",
                  "kem_share_of_mean_pct", "kem_share_median_pct", "kem_share_p95_pct", "error_rate"):
            vals = [x[k] for x in rv]
            row[k] = statistics.fmean(vals)
            if k == "kem_share_of_mean_pct":
                row["kem_share_ci95_lo"], row["kem_share_ci95_hi"] = ci95(vals)
        row["tls_handshakes_per_run"] = statistics.fmean(x["tls_handshakes"] for x in rv)
        row["protocols"] = ",".join(sorted({x["proto"] for x in rv}))
        row["_means"] = means
        row["_pooled"] = [d for x in rv for d in x["durations"]]
        rows.append(row)
    public = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    write_csv(out / f"{name}_summary.csv", public)

    by = {(r["runtime"], r["level"]): r for r in rows}
    comps = []
    for level in LEVEL_ORDER:
        for a, b in (("net9.0", "net11.0"), ("net10.0", "net11.0"), ("net9.0", "net10.0")):
            ra, rb = by.get((a, level)), by.get((b, level))
            if not ra or not rb:
                continue
            t, df, p = welch(ra["_means"], rb["_means"])
            rel = rb["median_ms"] / ra["median_ms"] - 1  # pre-registered: change of the median relative to the baseline
            comps.append({"level": level, "baseline": a, "candidate": b,
                          "baseline_median_ms": ra["median_ms"], "candidate_median_ms": rb["median_ms"],
                          "baseline_mean_ms": ra["mean_ms"], "candidate_mean_ms": rb["mean_ms"],
                          "relative_change_pct": rel * 100,
                          "relative_change_mean_pct": (rb["mean_ms"] / ra["mean_ms"] - 1) * 100, "welch_p": p,
                          "hedges_g": hedges_g(ra["_means"], rb["_means"]),
                          "cliffs_delta_pooled": cliffs_delta(ra["_pooled"], rb["_pooled"]),
                          "practically_relevant": abs(rel) >= PRACTICAL_THRESHOLD})
    for c, adj in zip(comps, holm([c["welch_p"] for c in comps])):
        c["welch_p_holm"] = adj
        c["statistically_significant"] = (not math.isnan(adj)) and adj < 0.05
    write_csv(out / f"{name}_runtime_comparisons.csv", comps)

    latex_table(out / "tables" / f"{name}.tex",
                f"Sequential end-to-end HTTPS latency ({client}) and ML-KEM encapsulation share.",
                f"tab:{name}", [("Runtime", "runtime", ""), ("Variant", "level", ""),
                            ("Mean (ms) [95\\% CI]", lambda r: f"{r['mean_ms']:.3f} [{r['mean_ci95_lo']:.3f}, {r['mean_ci95_hi']:.3f}]", ""),
                            ("Median", "median_ms", ".3f"), ("P95", "pooled_p95_ms", ".3f"), ("P99", "pooled_p99_ms", ".3f"),
                            ("KEM (ms)", "kem_ms", ".4f"), ("KEM share (\\%)", "kem_share_of_mean_pct", ".2f")], public, wide=True)
    latex_table(out / "tables" / f"{name}_decomposition.tex",
                f"Decomposition of mean end-to-end latency (ms) from Server-Timing ({client}).", f"tab:{name}-decomp",
                [("Runtime", "runtime", ""), ("Variant", "level", ""), ("Client+net+TLS", "client_and_network_ms", ".3f"),
                 ("Framework", "framework_ms", ".3f"), ("Service (non-KEM)", "service_non_kem_ms", ".4f"),
                 ("ML-KEM encaps", "kem_ms", ".4f"), ("Total", "mean_ms", ".3f")], public, wide=True)
    series = [(rt, [(by[(rt, l)]["mean_ms"], by[(rt, l)]["mean_ci95_hi"] - by[(rt, l)]["mean_ms"]) if (rt, l) in by else (math.nan, None)
                    for l in LEVEL_ORDER]) for rt in RUNTIME_ORDER if any((rt, l) in by for l in LEVEL_ORDER)]
    pgf_bars(out / "figures" / f"{name}_latency.tex", f"Sequential E2E latency, {name} (mean, 95\\% CI)", "Latency (ms)", LEVEL_ORDER, series)
    return {"rows": public, "comparisons": comps}


# ----------------------------------------------------------------------------------------------------------------------
# Concurrency (k6 phase-tagged summaries + runtime metrics)
# ----------------------------------------------------------------------------------------------------------------------
def metric(summary, name):
    return summary["k6"]["metrics"].get(name, {}).get("values", {})


def window_metrics(metrics_csv, timing_json, ctx):
    if not metrics_csv.exists() or not timing_json.exists():
        return {}
    timing = json.loads(timing_json.read_text())
    secs = lambda d: int(d[:-1]) * (60 if d.endswith("m") else 1)
    start = timing["k6StartEpoch"] + secs(ctx["warmup"]) + 2 + 5
    end = start + ctx["measureSeconds"]
    rows = []
    with metrics_csv.open() as f:
        for r in csv.DictReader(f):
            t = dt.datetime.fromisoformat(r["utc"].replace("Z", "+00:00")).timestamp()
            if start <= t <= end:
                rows.append({k: float(v) for k, v in r.items() if k != "utc"})
    if len(rows) < 2:
        return {}
    first, last = rows[0], rows[-1]
    span = last["elapsed_s"] - first["elapsed_s"]
    return {
        "cpu_pct_one_core_mean": statistics.fmean(r["cpu_pct_one_core"] for r in rows[1:]),
        "cpu_pct_all_cores_mean": statistics.fmean(r["cpu_pct_all_cores"] for r in rows[1:]),
        "cpu_pct_all_cores_max": max(r["cpu_pct_all_cores"] for r in rows[1:]),
        "working_set_mb_max": max(r["working_set_mb"] for r in rows),
        "gc_heap_mb_max": max(r["gc_heap_mb"] for r in rows),
        "gen0_per_s": (last["gen0"] - first["gen0"]) / span, "gen1_per_s": (last["gen1"] - first["gen1"]) / span,
        "gen2_per_s": (last["gen2"] - first["gen2"]) / span,
        "gc_pause_pct": (last["gc_pause_ms_total"] - first["gc_pause_ms_total"]) / (span * 1000) * 100,
        "allocated_mb_per_s": (last["allocated_mb_total"] - first["allocated_mb_total"]) / span,
        "threadpool_threads_max": max(r["threadpool_threads"] for r in rows),
        "threadpool_pending_max": max(r["threadpool_pending"] for r in rows),
        "lock_contentions_per_s": (last["lock_contentions"] - first["lock_contentions"]) / span,
    }


def analyze_load(raw_dir, out):
    files = sorted((raw_dir / "load").glob("*/ML-KEM-*/vus*/run*/summary.json"))
    if not files:
        return None
    groups = defaultdict(list)
    for f in files:
        s = json.loads(f.read_text())
        ctx = s["context"]
        d = metric(s, "http_req_duration{phase:measure}")
        reqs = metric(s, "http_reqs{phase:measure}").get("count", 0)
        rec = {
            "throughput_rps": reqs / ctx["measureSeconds"], "requests": reqs,
            "error_rate": metric(s, "http_req_failed{phase:measure}").get("rate", math.nan),
            "mean_ms": d.get("avg", math.nan), "median_ms": d.get("med", math.nan), "min_ms": d.get("min", math.nan),
            "max_ms": d.get("max", math.nan), "p95_ms": d.get("p(95)", math.nan), "p99_ms": d.get("p(99)", math.nan),
            "p999_ms": d.get("p(99.9)", math.nan),
            "kem_ms": metric(s, "srv_kem{phase:measure}").get("avg", math.nan),
            "server_total_ms": metric(s, "srv_total{phase:measure}").get("avg", math.nan),
            "kem_share_median_pct": metric(s, "kem_share_pct{phase:measure}").get("med", math.nan),
            "kem_share_p95_pct": metric(s, "kem_share_pct{phase:measure}").get("p(95)", math.nan),
        }
        rec["kem_share_of_mean_pct"] = rec["kem_ms"] / rec["mean_ms"] * 100 if rec["mean_ms"] else math.nan
        rec["success_rps"] = rec["throughput_rps"] * (1 - (rec["error_rate"] if not math.isnan(rec["error_rate"]) else 0))
        wm = window_metrics(f.with_name("metrics.csv"), f.with_name("timing.json"), ctx)
        rec.update(wm)
        if wm and rec["throughput_rps"]:
            rec["allocated_bytes_per_request"] = wm["allocated_mb_per_s"] * 1024 * 1024 / rec["throughput_rps"]
        groups[(ctx["runtime"], ctx["level"].replace("MLKem", "ML-KEM-"), ctx["vus"])].append(rec)

    rows = []
    for (runtime, level, vus), recs in sorted(groups.items(), key=lambda kv: sort_key("r", "l", "v")({"r": kv[0][0], "l": kv[0][1], "v": kv[0][2]})):
        row = {"runtime": runtime, "level": level, "vus": vus, "runs": len(recs)}
        for k in sorted({k for r in recs for k in r}):
            vals = [r[k] for r in recs if k in r and not (isinstance(r[k], float) and math.isnan(r[k]))]
            if not vals:
                continue
            row[k] = statistics.fmean(vals)
            if k in ("throughput_rps", "mean_ms", "p95_ms", "p99_ms", "kem_share_of_mean_pct", "cpu_pct_all_cores_mean"):
                row[k + "_ci95_lo"], row[k + "_ci95_hi"] = ci95(vals)
        rows.append(row)
    write_csv(out / "load_summary.csv", rows)

    # Saturation: smallest concurrency level after which throughput grows by < 10 % while P95 latency keeps rising.
    sat = []
    by_series = defaultdict(list)
    for r in rows:
        by_series[(r["runtime"], r["level"])].append(r)
    for (runtime, level), rs in by_series.items():
        rs.sort(key=lambda r: r["vus"])
        peak = max(rs, key=lambda r: r["throughput_rps"])
        knee = next((b["vus"] for a, b in zip(rs, rs[1:])
                     if b["throughput_rps"] < a["throughput_rps"] * 1.10 and b["p95_ms"] > a["p95_ms"]), None)
        sat.append({"runtime": runtime, "level": level, "peak_throughput_rps": peak["throughput_rps"], "peak_at_vus": peak["vus"],
                    "saturation_vus": knee, "p95_at_peak_ms": peak["p95_ms"],
                    "cpu_all_cores_at_peak_pct": peak.get("cpu_pct_all_cores_mean", math.nan)})
    write_csv(out / "load_saturation.csv", sorted(sat, key=sort_key("runtime", "level")))

    latex_table(out / "tables" / "load.tex", "Concurrent workload (closed model): throughput, latency, error rate and process CPU.",
                "tab:load", [("Runtime", "runtime", ""), ("Variant", "level", ""), ("VUs", lambda r: str(r["vus"]), ""),
                             ("Req/s", "throughput_rps", ".0f"), ("Mean (ms)", "mean_ms", ".2f"), ("P95", "p95_ms", ".2f"),
                             ("P99", "p99_ms", ".2f"), ("P99.9", "p999_ms", ".2f"), ("Err (\\%)", lambda r: r.get("error_rate", math.nan) * 100, ".2f"),
                             ("CPU (\\%)", lambda r: r.get("cpu_pct_all_cores_mean", math.nan), ".1f"),
                             ("KEM share (\\%)", "kem_share_of_mean_pct", ".2f")], rows)

    def series(key, err_key=None, filt=lambda r: True, label=lambda r: r["runtime"]):
        out_series = defaultdict(list)
        for r in rows:
            if filt(r) and key in r:
                e = (r[err_key + "_ci95_hi"] - r[key]) if err_key and err_key + "_ci95_hi" in r else None
                out_series[label(r)].append((r["vus"], r[key], e))
        return [(k, sorted(v)) for k, v in sorted(out_series.items(), key=lambda kv: sort_key("x")({"x": kv[0]}))]

    for level in LEVEL_ORDER:
        tag = level.replace("ML-KEM-", "")
        f = lambda r, level=level: r["level"] == level
        if not any(f(r) for r in rows):
            continue
        pgf_lines(out / "figures" / f"load_throughput_{tag}.tex", f"Throughput, {level}", "Concurrent clients (VUs)", "Requests/s",
                  series("throughput_rps", "throughput_rps", f), xmode="log")
        pgf_lines(out / "figures" / f"load_p95_{tag}.tex", f"P95 latency, {level}", "Concurrent clients (VUs)", "P95 latency (ms)",
                  series("p95_ms", "p95_ms", f), xmode="log", ymode="log")
        pgf_lines(out / "figures" / f"load_kem_share_{tag}.tex", f"ML-KEM share of latency, {level}", "Concurrent clients (VUs)",
                  "Encapsulation share (\\%)", series("kem_share_of_mean_pct", "kem_share_of_mean_pct", f), xmode="log", legend_pos="north east")
        pgf_lines(out / "figures" / f"load_cpu_{tag}.tex", f"Server process CPU, {level}", "Concurrent clients (VUs)",
                  "CPU (\\% of all cores)", series("cpu_pct_all_cores_mean", "cpu_pct_all_cores_mean", f), xmode="log")
    return {"rows": rows, "saturation": sat}


# ----------------------------------------------------------------------------------------------------------------------
# Compact tables for the two-column paper (generated from the same results; no manual transcription)
# ----------------------------------------------------------------------------------------------------------------------
RT_SHORT = {"net9.0": ".NET 9", "net10.0": ".NET 10", "net11.0": ".NET 11"}
LV_SHORT = {"ML-KEM-512": "512", "ML-KEM-768": "768", "ML-KEM-1024": "1024"}


def write_tex(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def num(v, f):
    return "--" if v is None or (isinstance(v, float) and math.isnan(v)) else format(v, f)


def paper_tables(backend, load, out):
    t = out / "tables"
    if backend:
        by = backend["_by"]
        # 1. Backend medians and P99 per runtime (microseconds).
        lines = [r"\begin{table*}[!t]", r"\centering",
                 r"\caption{Backend execution time on Apple M4 (\textmu s): mean of the five per-run medians and pooled P99 "
                 r"(5 runs $\times$ 10{,}000 iterations per cell). \emph{encrypt}/\emph{decrypt} are the full service calls; "
                 r"\emph{dkcheck} is the FIPS~203 Section~7.3 input check included in \emph{decaps} and \emph{decrypt}.}",
                 r"\label{tab:paper-backend}", r"\footnotesize", r"\setlength{\tabcolsep}{4pt}",
                 r"\begin{tabular}{llrrrrrrr}", r"\hline",
                 r" & & \multicolumn{3}{c}{Median} & \multicolumn{3}{c}{P99} & \\",
                 r"Operation & Set & .NET 9 & .NET 10 & .NET 11 & .NET 9 & .NET 10 & .NET 11 & B/op (.NET 11) \\", r"\hline"]
        for op in OP_ORDER:
            for lv in LEVEL_ORDER:
                rs = [by.get((rt, lv, op)) for rt in RUNTIME_ORDER]
                if not any(rs):
                    continue
                cells = [op if lv == LEVEL_ORDER[0] else "", LV_SHORT[lv]]
                cells += [num(r["median_ms"] * 1000 if r else None, ".1f") for r in rs]
                cells += [num(r["pooled_p99_ms"] * 1000 if r else None, ".1f") for r in rs]
                cells.append(num(rs[2]["allocated_bytes_per_op"] if rs[2] else None, ".0f"))
                lines.append(" & ".join(cells) + r" \\")
            lines.append(r"\hline" if op == OP_ORDER[-1] else r"\hline" if False else r"[2pt]")
        lines[-1] = r"\hline"
        lines = [l if l != "[2pt]" else r"\noalign{\smallskip}" for l in lines]
        lines += [r"\end{tabular}", r"\end{table*}"]
        write_tex(t / "paper_backend.tex", lines)

        # 2. Runtime comparisons: relative change of the median, Holm-adjusted Welch p.
        comps = {(c["level"], c["operation"], c["baseline"], c["candidate"]): c for c in backend["comparisons"]}
        pairs = [("net9.0", "net10.0"), ("net10.0", "net11.0"), ("net9.0", "net11.0")]
        lines = [r"\begin{table}[!t]", r"\centering",
                 r"\caption{Runtime comparison of backend medians: relative change (\%) and Holm-adjusted Welch $p$ over "
                 rf"the five run means ({len(backend['comparisons'])} comparisons in the Holm family). Bold: $|\Delta| \ge 5\%$ and $p_{{\mathrm{{Holm}}}} < 0.05$.}}",
                 r"\label{tab:paper-runtime}", r"\footnotesize", r"\setlength{\tabcolsep}{2.5pt}",
                 r"\begin{tabular}{llrrrrrr}", r"\hline",
                 r" & & \multicolumn{2}{c}{9 $\rightarrow$ 10} & \multicolumn{2}{c}{10 $\rightarrow$ 11} & \multicolumn{2}{c}{9 $\rightarrow$ 11} \\",
                 r"Op. & Set & $\Delta$\% & $p$ & $\Delta$\% & $p$ & $\Delta$\% & $p$ \\", r"\hline"]
        for op in [o for o in OP_ORDER if o != "dkcheck"]:
            for lv in LEVEL_ORDER:
                cells = [op if lv == LEVEL_ORDER[0] else "", LV_SHORT[lv]]
                for a, b in pairs:
                    c = comps.get((lv, op, a, b))
                    if not c:
                        cells += ["--", "--"]
                        continue
                    d = f"{c['relative_change_pct']:+.1f}"
                    pv = c["welch_p_holm"]
                    ps = "--" if math.isnan(pv) else ("$<$0.001" if pv < 0.001 else f"{pv:.3f}" if pv < 0.995 else "1")
                    if c["practically_relevant"] and c["statistically_significant"]:
                        d, ps = rf"\textbf{{{d}}}", rf"\textbf{{{ps}}}"
                    cells += [d, ps]
                lines.append(" & ".join(cells) + r" \\")
        lines += [r"\hline", r"\end{tabular}", r"\end{table}"]
        write_tex(t / "paper_runtime.tex", lines)

        # 3. Garbage collection in the backend loop (encapsulation and full decrypt).
        lines = [r"\begin{table}[!t]", r"\centering",
                 r"\caption{Garbage collection during the backend loop (server GC, default settings): gen0 collections and "
                 r"total GC pause per 10{,}000 operations, and pooled P99, mean over five runs.}",
                 r"\label{tab:paper-gc}", r"\footnotesize", r"\setlength{\tabcolsep}{3pt}",
                 r"\begin{tabular}{llrrrr}", r"\hline",
                 r"Op. / set & Runtime & gen0 & Pause (ms) & P99 (\textmu s) & Median (\textmu s) \\", r"\hline"]
        for op in ("encaps", "decrypt"):
            for lv in LEVEL_ORDER:
                for rt in RUNTIME_ORDER:
                    r = by.get((rt, lv, op))
                    if not r:
                        continue
                    lines.append(" & ".join([f"{op} {LV_SHORT[lv]}" if rt == RUNTIME_ORDER[0] else "", RT_SHORT[rt],
                                             num(r["gen0_per_10k_ops"], ".1f"), num(r["gc_pause_ms_per_10k_ops"], ".2f"),
                                             num(r["pooled_p99_ms"] * 1000, ".1f"), num(r["median_ms"] * 1000, ".1f")]) + r" \\")
            lines.append(r"\hline")
        lines += [r"\end{tabular}", r"\end{table}"]
        write_tex(t / "paper_gc.tex", lines)

    if load:
        rows = load["rows"]
        lr = {(r["runtime"], r["level"], r["vus"]): r for r in rows}
        vus = sorted({r["vus"] for r in rows})
        # 4. Throughput and P95 per concurrency level.
        lines = [r"\begin{table*}[!t]", r"\centering",
                 r"\caption{Concurrent workload (closed model, 60~s measured after 15~s warm-up, five runs): throughput "
                 r"(requests/s) and P95 latency (ms), mean over runs. Error rate was 0 in every run.}",
                 r"\label{tab:paper-load}", r"\footnotesize", r"\setlength{\tabcolsep}{3.5pt}",
                 r"\begin{tabular}{lr" + "rrr" * 3 + "}", r"\hline",
                 r" & & " + " & ".join(rf"\multicolumn{{3}}{{c}}{{ML-KEM-{LV_SHORT[l]}}}" for l in LEVEL_ORDER) + r" \\",
                 r"Metric & VUs & " + " & ".join(" & ".join(RT_SHORT[rt] for rt in RUNTIME_ORDER) for _ in LEVEL_ORDER) + r" \\", r"\hline"]
        for metric, key, f in (("Req/s", "throughput_rps", ".0f"), ("P95 (ms)", "p95_ms", ".2f")):
            for v in vus:
                cells = [metric if v == vus[0] else "", str(v)]
                for lv in LEVEL_ORDER:
                    for rt in RUNTIME_ORDER:
                        r = lr.get((rt, lv, v))
                        cells.append(num(r.get(key) if r else None, f))
                lines.append(" & ".join(cells) + r" \\")
            lines.append(r"\hline")
        lines += [r"\end{tabular}", r"\end{table*}"]
        write_tex(t / "paper_load.tex", lines)

        # 5. Encapsulation share of client-observed latency and server CPU per concurrency level.
        lines = [r"\begin{table*}[!t]", r"\centering",
                 r"\caption{Encapsulation share of the mean client-observed latency (\%, Server-Timing \emph{kem} over k6 "
                 r"request duration) and mean server process CPU (\% of all 10 cores) under concurrency, mean over five runs.}",
                 r"\label{tab:paper-share}", r"\footnotesize", r"\setlength{\tabcolsep}{3.5pt}",
                 r"\begin{tabular}{lr" + "rrr" * 3 + "}", r"\hline",
                 r" & & " + " & ".join(rf"\multicolumn{{3}}{{c}}{{ML-KEM-{LV_SHORT[l]}}}" for l in LEVEL_ORDER) + r" \\",
                 r"Metric & VUs & " + " & ".join(" & ".join(RT_SHORT[rt] for rt in RUNTIME_ORDER) for _ in LEVEL_ORDER) + r" \\", r"\hline"]
        for metric, key, f in (("KEM share (\\%)", "kem_share_of_mean_pct", ".1f"), ("KEM (\\textmu s)", "kem_ms", None),
                               ("CPU (\\%)", "cpu_pct_all_cores_mean", ".0f")):
            for v in vus:
                cells = [metric if v == vus[0] else "", str(v)]
                for lv in LEVEL_ORDER:
                    for rt in RUNTIME_ORDER:
                        r = lr.get((rt, lv, v))
                        val = r.get(key) if r else None
                        cells.append(num(val * 1000, ".0f") if f is None and val is not None else num(val, f or ".0f"))
                lines.append(" & ".join(cells) + r" \\")
            lines.append(r"\hline")
        lines += [r"\end{tabular}", r"\end{table*}"]
        write_tex(t / "paper_share.tex", lines)

        # 6. Saturation summary.
        lines = [r"\begin{table}[!t]", r"\centering",
                 r"\caption{Peak throughput (requests/s) and the concurrency at which it occurred; GC pause share of wall time "
                 r"at 50 VUs.}", r"\label{tab:paper-peak}", r"\footnotesize", r"\setlength{\tabcolsep}{3pt}",
                 r"\begin{tabular}{llrrrr}", r"\hline",
                 r"Set & Runtime & Peak req/s & at VUs & P95 (ms) & GC pause (\%) \\", r"\hline"]
        for lv in LEVEL_ORDER:
            for rt in RUNTIME_ORDER:
                sat = next((x for x in load["saturation"] if x["runtime"] == rt and x["level"] == lv), None)
                r50 = lr.get((rt, lv, 50))
                if not sat:
                    continue
                lines.append(" & ".join([LV_SHORT[lv] if rt == RUNTIME_ORDER[0] else "", RT_SHORT[rt],
                                         num(sat["peak_throughput_rps"], ".0f"), str(sat["peak_at_vus"]),
                                         num(sat["p95_at_peak_ms"], ".2f"), num(r50.get("gc_pause_pct") if r50 else None, ".1f")]) + r" \\")
            lines.append(r"\hline")
        lines += [r"\end{tabular}", r"\end{table}"]
        write_tex(t / "paper_peak.tex", lines)


# ----------------------------------------------------------------------------------------------------------------------
# Historical comparison with the original (published) Intel x86-64 results
# ----------------------------------------------------------------------------------------------------------------------
def historical(backend, e2e, browser, out, baseline_csv):
    if not baseline_csv.exists():
        return None
    mapping = {"backend_keygen": ["keygen"], "backend_encapsulation": ["encaps", "encrypt"],
               "backend_decapsulation": ["decaps", "decrypt"]}
    rows = []
    with baseline_csv.open() as f:
        for b in csv.DictReader(f):
            orig = float(b["mean_ms"])
            if b["measure"] in mapping and backend:
                for op in mapping[b["measure"]]:
                    for rt in RUNTIME_ORDER:
                        r = backend["_by"].get((rt, b["level"], op))
                        if r:
                            rows.append({"measure": b["measure"], "level": b["level"], "original_platform": b["platform"],
                                         "original_runtime": b["runtime"], "original_mean_ms": orig,
                                         "new_platform": "Apple M4 / macOS / ARM64", "new_runtime": rt, "new_operation": op,
                                         "new_mean_ms": r["mean_ms"], "ratio_original_over_new": orig / r["mean_ms"],
                                         "note": "platform-level comparison; hardware, OS and method differ"})
            if b["measure"] == "e2e_latency":
                for source, label, note in ((e2e, "k6 sequential HTTPS encrypt", "original: Angular/Chrome on Windows; new: headless k6 client on macOS"),
                                            (browser, "browser (Angular) sequential HTTPS encrypt", "both browser-based; hardware, OS, browser and TLS version differ")):
                    for r in (source or {}).get("rows", []):
                        if r["level"] == b["level"]:
                            rows.append({"measure": b["measure"], "level": b["level"], "original_platform": b["platform"],
                                         "original_runtime": b["runtime"], "original_mean_ms": orig,
                                         "new_platform": "Apple M4 / macOS / ARM64", "new_runtime": r["runtime"],
                                         "new_operation": label, "new_mean_ms": r["mean_ms"],
                                         "ratio_original_over_new": orig / r["mean_ms"], "note": note})
    write_csv(out / "historical_comparison.csv", rows)
    return rows


def clean(o):
    """JSON-safe copy: NaN/inf -> null, unknown objects -> str."""
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if o is None or isinstance(o, (str, int, bool)):
        return o
    return str(o)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raw", type=Path, help="results/raw/<session>")
    ap.add_argument("--out", type=Path, help="output folder (default results/analysis/<session>)")
    args = ap.parse_args()
    raw = args.raw.resolve()
    out = (args.out or raw.parent.parent / "analysis" / raw.name).resolve()
    out.mkdir(parents=True, exist_ok=True)

    backend = analyze_backend(raw, out)
    e2e = analyze_e2e(raw, out)
    browser = analyze_browser(raw, out)
    load = analyze_load(raw, out)
    hist = historical(backend, e2e, browser, out, Path(__file__).with_name("original_baseline.csv"))
    paper_tables(backend, load, out)

    env = json.loads((raw / "env.json").read_text()) if (raw / "env.json").exists() else {}
    result = {"session": raw.name, "practicalThreshold": PRACTICAL_THRESHOLD, "environment": env,
              "backend": backend and {k: v for k, v in backend.items() if not k.startswith("_")},
              "e2e": e2e, "browser": browser, "load": load, "historical": hist}
    (out / "summary.json").write_text(json.dumps(clean(result), indent=1, allow_nan=False))
    print(f"analysis written to {out}")
    for name, part in (("backend", backend), ("e2e", e2e), ("browser", browser), ("load", load)):
        print(f"  {name:8s} {'%d rows' % len(part['rows']) if part else 'no data'}")


if __name__ == "__main__":
    main()
