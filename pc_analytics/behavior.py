"""Frozen chronological reference window. Only historical observations train profiles."""

from collections import Counter, defaultdict
from statistics import median
from datetime import date, timedelta
from math import log2, sqrt
from pc_analytics.explain import explain_activity

ALERT = 6
HIGH = 10
DETECTORS = ("baseline", "aggregate", "trend", "adaptive", "persistent")
DEFAULT_DETECTOR = "persistent"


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


def compare(s, p, label, revised=False, factors=None):
    if factors is None:
        factors = {}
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
            factors[key] = (s[key], m)
            score += points
            reasons.append(f"{label} {key} {s[key]} vs median {m:g} (+{points:.1f})")
    if numeric:
        points, key, current, m = max(numeric)
        factors[key] = (current, m)
        score += points
        reasons.append(
            f"{label} strongest {key} {current:.3g} vs median {m:.3g} (+{points:.2f})"
        )
    for key, weight in [("hours", 2), ("collections", 3)]:
        new = sorted(set(s[key]) - set(p[key]))
        if new:
            factors[key] = new
            score += weight
            reasons.append(f"{label} unseen {key} {new[:4]} (+{weight})")
    op = p["operations"]
    distance = 1 - sum(
        min(n / s["volume"], op.get(k, 0) / sum(op.values()))
        for k, n in s["operations"].items()
    )
    if distance >= 0.5:
        factors["operations"] = (s["operations"], op)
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


def trend_signal(window, own, signals_out=None):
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
                    key,
                )
            )
    return _best_signal(signals, signals_out, "trend")


def _best_signal(signals, signals_out, kind):
    if not signals:
        return 0, ""
    score, reason, key = max(signals)
    if signals_out is not None:
        signals_out[kind] = key
    return score, reason


def persistence_signal(window, own, signals_out=None):
    """Confirm a sustained level shift on its third consecutive day."""
    if not own or len(window) != 3:
        return 0, ""
    dates = [date.fromisoformat(day) for day, _ in window]
    if any(b - a != timedelta(days=1) for a, b in zip(dates, dates[1:])):
        return 0, ""
    signals = []
    for key in ("volume", "per_request"):
        base = own[key]
        values = [obs[key] for _, obs in window]
        if base["days"] < 14 or None in values:
            continue
        center = base["median"]
        scale = max(1, 0.25 * center, 1.4826 * base["mad"])
        # Small integer counts can have zero MAD despite ordinary count noise.
        if key == "volume":
            scale = max(scale, sqrt(center))
        lowest = min(values)
        deviation = (lowest - center) / scale
        if deviation < 2 or max(values) > 1.15 * lowest:
            continue
        points = round(min(9, ALERT + (deviation - 2) / 2), 3)
        signals.append(
            (
                points,
                f"Persistent {key} from {dates[0]} to {dates[-1]} "
                f"({', '.join(format(v, '.3g') for v in values)}) vs "
                f"median {center:g}, scale {scale:.3g})",
                key,
            )
        )
    return _best_signal(signals, signals_out, "persistent")


def shared_peaks(recent, actors):
    """End-of-day context only. Never use later days or update frozen profiles."""
    counts = Counter((e["actor"], e["day"]) for e in recent)
    peaks = defaultdict(set)
    prior_ratios = defaultdict(list)
    for (actor, day), volume in counts.items():
        own = actors.get(actor)
        if not own or own["active_days"] < 14:
            continue
        previous = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        yesterday = counts.get((actor, previous))
        typical = own["volume"]["median"]
        key = actor.split(":", 1)[0], day
        if yesterday:
            prior_ratios[key].append(yesterday / typical)
        if (
            yesterday
            and yesterday <= 1.25 * typical
            and 2 * max(typical, yesterday) <= volume <= 3.5 * typical
        ):
            peaks[key].add(actor)
    return {
        (actor, day)
        for (kind, day), group in peaks.items()
        # A group already running hot yesterday may be in a sustained rise.
        if len(group) >= 4 and median(prior_ratios[kind, day]) <= 1.25
        for actor in group
    }


def adaptive_limit(own, obs, parts, shared, trend):
    if not own or own["active_days"] < 14:
        return ALERT, ""
    if any(set(obs[k]) - set(own[k]) for k in ("hours", "collections", "operations")):
        return ALERT, ""
    typical = own["volume"]["median"]
    if (
        not trend
        and obs["volume"] <= typical
        and parts["self"] <= 2
        and parts.get("peer", 0) >= ALERT
    ):
        return 7, "peer mismatch at or below personal median volume"
    # Shared growth alone could be coordinated. Require independent evidence
    # that response sizes stayed close to this identity's historical norm.
    response = own["per_request"]
    if (
        shared
        and response["days"] >= 7
        and obs["per_request"] is not None
        and obs["per_request"] <= 1.25 * response["median"]
        and parts["self"] < ALERT
        and parts.get("peer", 0) < ALERT
    ):
        return 8, "shared daily peak with weak individual evidence"
    return ALERT, ""


def analyze(events, cutoff, emit, method=DEFAULT_DETECTOR, utc_offset=0):
    if method not in DETECTORS:
        raise ValueError("Unknown detector")
    days = sorted(set(x["day"] for x in events))
    split = cutoff or (days[max(1, int(len(days) * 0.7))] if len(days) > 1 else None)
    history = [x for x in events if split and x["day"] < split]
    recent = [x for x in events if not split or x["day"] >= split]
    actors = {k: profile(v) for k, v in bucket(history, "actor").items()}
    collections = {k: profile(v) for k, v in bucket(history, "c").items()}
    adaptive = method in ("adaptive", "persistent")
    peaks = shared_peaks(recent, actors) if adaptive else set()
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
            factors, signals = {}, {}
            for label, p in [("self", own), ("peer", peer)]:
                if p:
                    factors[label] = {}
                    value, why = compare(
                        obs, p, label, method != "baseline", factors[label]
                    )
                    parts[label] = round(value, 3)
                    reasons.extend(why)
            contextual = []
            for c, subset in bucket(batch, "c").items():
                if c in collections:
                    # Compare this actor's activity against historical whole-collection days.
                    details = {}
                    value, why = compare(
                        summary(subset),
                        collections[c],
                        f"collection {c}",
                        method != "baseline",
                        details,
                    )
                    contextual.append((round(value, 3), why, c, details))
            if contextual:
                parts["collection"], why, name, details = max(contextual)
                factors["collection " + name] = details
                reasons.extend(why)
            daily = score = combine(parts, method)
            window = (window + [(day, obs)])[-3:]
            trend, why = (
                trend_signal(window, own, signals)
                if method == "trend" or adaptive
                else (0, "")
            )
            if trend:
                score = max(score, trend)
                reasons.insert(0, why + f" (trend {trend})")
            confidence = (
                0.8 if own and own["active_days"] >= 3 and len(peers) >= 2 else 0.45
            )
            limit, context = ALERT, ""
            if adaptive:
                limit, context = adaptive_limit(
                    own, obs, parts, (a, day) in peaks, trend
                )
                if context:
                    reasons.insert(0, f"Threshold {limit} for {context}")
            persistent = 0
            if method == "persistent":
                persistent, why = persistence_signal(window, own, signals)
                if persistent:
                    score = max(score, persistent)
                    reasons.insert(0, why)
            flagged = score is not None and score >= limit
            result = dict(
                day=day,
                score=score,
                daily_score=daily,
                trend_score=trend,
                persistence_score=persistent,
                detector=method,
                parts=parts,
                reasons=reasons,
                flagged=flagged,
                threshold=limit,
                collections=obs["collections"],
            )
            results.append(result)
            if flagged:
                sentences = explain_activity(
                    a, batch, own, factors, signals, window, result, context, utc_offset
                )
                explanation = " ".join(sentences)
                result["explanation"] = explanation
                emit(
                    "usage_behavior",
                    "activity_shift",
                    "actor",
                    a,
                    dict(
                        day=day,
                        score=score,
                        components=parts,
                        scoring_reasons=reasons,
                        review_steps=sentences,
                        activity=obs,
                        detector=method,
                        daily_score=daily,
                        trend_score=trend,
                        persistence_score=persistent,
                    ),
                    dict(alert=limit, high=HIGH, peer_count=len(peers)),
                    "high" if score >= HIGH else "medium",
                    confidence,
                    ([f"Daily window {window[0][0]} to {day}"] if signals else [])
                    + [f"log row {x['row']} via {x['via']}" for x in batch[:4]],
                    explanation,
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
