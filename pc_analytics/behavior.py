"""Frozen chronological reference window. Only historical observations train profiles."""

from collections import Counter, defaultdict
from statistics import median
from datetime import date
from math import log2

ALERT = 6
HIGH = 10
DETECTORS = ("baseline", "aggregate", "trend")


def bucket(items, key):
    groups = defaultdict(list)
    for x in items:
        groups[x[key]].append(x)
    return groups


def summary(events):
    returned = (
        sum(x["n"] for x in events) if all(x["n"] is not None for x in events) else None
    )
    return dict(
        volume=len(events),
        returned=returned,
        per_request=returned / len(events) if returned is not None else None,
        hours=sorted(set(x["hour"] for x in events)),
        collections=sorted(set(x["c"] for x in events)),
        operations=dict(Counter(x["op"] for x in events)),
    )


def profile(events):
    days = [summary(v) for v in bucket(events, "day").values()]
    p = summary(events)
    p["active_days"] = len(days)
    for key in ("volume", "returned", "per_request"):
        values = [d[key] for d in days if d[key] is not None]
        m = median(values) if values else None
        p[key] = dict(
            median=m,
            mad=median(abs(x - m) for x in values) if values else None,
            days=len(values),
        )
    return p


def compare(s, p, label, revised=False):
    score, reasons = 0, []
    numeric = []
    for key in (
        ("volume", "returned", "per_request") if revised else ("volume", "returned")
    ):
        base = p[key]
        if s[key] is None or not base["days"]:
            continue
        m = base["median"]
        z = (s[key] - m) / max(1, 0.25 * m, 1.4826 * base["mad"])
        if z >= 2:
            if revised:
                # Request counts and total results often rise together. Count the strongest once.
                weight = {"volume": 3, "returned": 1.5, "per_request": 2}[key]
                points = min(9, weight * log2(1 + z / 4))
                numeric.append((points, key, s[key], m))
                continue
            points = min(6, z)
            score += points
            reasons.append(f"{label} {key} {s[key]} vs median {m:g} (+{points:.1f})")
    if numeric:
        points, key, current, m = max(numeric)
        score += points
        reasons.append(
            f"{label} strongest {key} {current:.3g} vs median {m:.3g} (+{points:.2f})"
        )
    for key, weight in [("hours", 2), ("collections", 3)]:
        new = sorted(set(s[key]) - set(p[key]))
        if new:
            score += weight
            reasons.append(f"{label} unseen {key} {new[:4]} (+{weight})")
    op = p["operations"]
    distance = 1 - sum(
        min(n / s["volume"], op.get(k, 0) / sum(op.values()))
        for k, n in s["operations"].items()
    )
    if distance >= 0.5:
        score += 2
        reasons.append(f"{label} operation mix shifted {distance:.0%} (+2)")
    return score, reasons


def peer_profile(profiles):
    if not profiles:
        return None
    # Typical day for a peer actor. Do not let a high-volume peer dominate.
    p = {}
    for k in ("volume", "returned", "per_request"):
        vals = [x[k]["median"] for x in profiles if x[k]["days"]]
        m = median(vals) if vals else None
        p[k] = dict(
            median=m,
            mad=median(abs(v - m) for v in vals) if vals else None,
            days=len(vals),
        )
    for k in ("hours", "collections"):
        p[k] = sorted(set().union(*(x[k] for x in profiles)))
    mix = Counter()
    for x in profiles:
        total = sum(x["operations"].values())
        mix.update({k: v / total for k, v in x["operations"].items()})
    p["operations"] = dict(mix)
    return p


def combine(parts, method):
    if not parts:
        return None
    if method == "baseline":
        return round(sum(parts.values()) / len(parts), 3)
    # The whole collection is a different scale. Only use it as corroboration.
    if "self" in parts and "peer" in parts:
        primary = 0.7 * parts["self"] + 0.3 * parts["peer"]
    else:
        primary = parts.get("self", parts.get("peer", parts.get("collection", 0)))
    collection = parts.get("collection", 0)
    return round(primary + 0.15 * max(0, collection - primary), 3)


def trend_signal(window, own):
    if not own or own["active_days"] < 5 or len(window) < 3:
        return 0, ""
    dates = [date.fromisoformat(day) for day, _ in window]
    if (dates[-1] - dates[0]).days != 2:
        return 0, ""
    signals = []
    for key in ("volume", "per_request"):
        p = own[key]
        values = [s[key] for _, s in window]
        if p["days"] < 5 or None in values:
            continue
        m = p["median"]
        scale = max(1, 0.25 * m, 1.4826 * p["mad"])
        a, b, c = [(v - m) / scale for v in values]
        if 0.5 <= a <= b <= c and c >= 2 and c - a >= 1 and a + b + c >= 4.5:
            points = min(9, 6 + (a + b + c - 4.5) / 3)
            signals.append(
                (
                    round(points, 3),
                    f"3-day {key} growth {window[0][0]} to {window[-1][0]}: "
                    + " → ".join(f"{v:.3g}" for v in values)
                    + f" vs median {m:.3g} (scale {scale:.3g})",
                )
            )
    return max(signals, default=(0, ""))


def analyze(events, cutoff, emit, method="trend"):
    if method not in DETECTORS:
        raise ValueError("Unknown detector")
    days = sorted(set(x["day"] for x in events))
    split = cutoff or (days[max(1, int(len(days) * 0.7))] if len(days) > 1 else None)
    history = [x for x in events if split and x["day"] < split]
    recent = [x for x in events if not split or x["day"] >= split]
    actors = {k: profile(v) for k, v in bucket(history, "actor").items()}
    collections = {k: profile(v) for k, v in bucket(history, "c").items()}
    rank = []
    for a, items in bucket(events, "actor").items():
        own = actors.get(a)
        peers = [
            p
            for k, p in actors.items()
            if k != a and k.split(":", 1)[0] == items[0]["group"]
        ]
        peer = peer_profile(peers)
        results = []
        window = []
        for day, batch in sorted(
            bucket([x for x in items if not split or x["day"] >= split], "day").items()
        ):
            obs = summary(batch)
            parts, reasons = {}, []
            for label, p in [("self", own), ("peer", peer)]:
                if p:
                    value, why = compare(obs, p, label, method != "baseline")
                    parts[label] = round(value, 3)
                    reasons.extend(why)
            contextual = []
            for c, subset in bucket(batch, "c").items():
                if c in collections:
                    # Compare this actor's activity against historical whole-collection days.
                    value, why = compare(
                        summary(subset),
                        collections[c],
                        f"collection {c}",
                        method != "baseline",
                    )
                    contextual.append((round(value, 3), why))
            if contextual:
                parts["collection"], why = max(contextual)
                reasons.extend(why)
            daily = score = combine(parts, method)
            window = (window + [(day, obs)])[-3:]
            trend, why = trend_signal(window, own) if method == "trend" else (0, "")
            if trend:
                score = max(score, trend)
                reasons.insert(0, why + f" (trend {trend})")
            rule = "mean" if method == "baseline" else "weighted daily"
            explanation = f"{day} {rule} {daily} across {len(parts)} comparisons"
            if trend:
                explanation += f", max with trend {trend} = {score}"
            confidence = (
                0.8 if own and own["active_days"] >= 3 and len(peers) >= 2 else 0.45
            )
            flagged = score is not None and score >= ALERT
            result = dict(
                day=day,
                score=score,
                daily_score=daily,
                trend_score=trend,
                detector=method,
                parts=parts,
                reasons=reasons,
                flagged=flagged,
                collections=obs["collections"],
            )
            results.append(result)
            if flagged:
                emit(
                    "usage_behavior",
                    "activity_shift",
                    "actor",
                    a,
                    dict(
                        day=day,
                        score=score,
                        components=parts,
                        activity=obs,
                        detector=method,
                        daily_score=daily,
                        trend_score=trend,
                    ),
                    dict(alert=ALERT, high=HIGH, peer_count=len(peers)),
                    "high" if score >= HIGH else "medium",
                    confidence,
                    [f"log row {x['row']} via {x['via']}" for x in batch[:4]],
                    explanation + ". " + " | ".join(reasons),
                )
        best = max(
            results,
            key=lambda x: x["score"] if x["score"] is not None else -1,
            default={},
        )
        rank.append(
            dict(
                actor=a,
                risk=best.get("score"),
                day=best.get("day"),
                reasons=best.get("reasons", []),
                peer_count=len(peers),
                principals=sorted(set(x["via"] for x in items)),
                days=results,
            )
        )
    rank.sort(key=lambda x: (-(x["risk"] if x["risk"] is not None else -1), x["actor"]))
    return dict(
        detector=method,
        eval_from=split,
        history_events=len(history),
        evaluated_events=len(recent),
        actors=actors,
        collections=collections,
    ), rank
