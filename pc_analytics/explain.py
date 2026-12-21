"""Owner-facing explanations from the comparisons that actually scored."""

from datetime import timedelta, timezone

UNITS = {
    "volume": "requests",
    "returned": "records returned",
    "per_request": "records per request",
}


def number(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def names(items):
    items = sorted(items)
    return ", ".join(items[:4]) + (
        f" and {len(items) - 4} more" if len(items) > 4 else ""
    )


def operation_change(current, historical):
    def share(counts, op):
        return counts.get(op, 0) / sum(counts.values())

    op = max(current, key=lambda k: (share(current, k) - share(historical, k), k))
    return (
        f"The {op} operation accounted for {share(current, op):.0%} of requests, "
        f"up from {share(historical, op):.0%}"
    )


def explain_activity(
    actor, batch, own, factors, signals, window, result, context, offset
):
    group, _, identity = actor.partition(":")
    title = {"user": "User", "service": "Service account", "principal": "Account"}.get(
        group, "Account"
    )
    via = " through " + names({str(x["via"]) for x in batch}) if group == "user" else ""
    obs = window[-1][1]
    count = obs["volume"]
    zone = timezone(timedelta(hours=offset)).tzname(None)
    lines = [
        f"{title} {identity} made {count:,} request{'s' if count != 1 else ''}{via} "
        f"on {result['day']} ({zone}) for {names(obs['collections'])}."
    ]
    if not own:
        lines.append("This account has no personal history in the baseline period.")
    for kind, key in signals.items():
        values = ", ".join(number(x[key]) for _, x in window)
        label = "Persistent volume" if key == "volume" else "Persistent response size"
        if kind == "trend":
            label = (
                "Rising request volume" if key == "volume" else "Rising response size"
            )
        lines.append(
            f"{label} from {window[0][0]} through {result['day']}. "
            f"Daily values were {values} {UNITS[key]} against a historical median of "
            f"{number(own[key]['median'])}."
        )

    seen = set(signals.values())
    for source, changes in factors.items():
        reference = {"self": "this account", "peer": "peers"}.get(source, source)
        scope = " in " + source if source.startswith("collection ") else ""
        for key, value in changes.items():
            if key in seen:
                continue
            seen.add(key)
            if key in UNITS:
                current, median = value
                ratio = (
                    f", {number(current / median)} times the usual level"
                    if median
                    else ""
                )
                subject = {
                    "volume": "Request volume",
                    "returned": "The number of records returned",
                    "per_request": "The average number of records per request",
                }[key]
                lines.append(
                    f"{subject}{scope} reached {number(current)}{ratio}. "
                    f"The daily median for {reference} was {number(median)}."
                )
            elif key == "hours":
                hours = names([f"{h:02d}:00–{h:02d}:59" for h in value])
                lines.append(
                    f"Activity at {hours} ({zone}) fell outside the hours previously seen for {reference}."
                )
            elif key == "collections":
                lines.append(
                    f"Previous activity for {reference} did not include {names(value)}."
                )
            elif key == "operations":
                lines.append(
                    f"{operation_change(*value)} in the history for {reference}."
                )
    lines.append(
        f"The risk score was {result['score']} points against an alert threshold of "
        f"{result['threshold']}" + (f" adjusted for {context}" if context else "") + "."
    )
    if "collections" in factors.get("self", {}):
        lines.append(
            f"Check whether the account had approval to access {names(factors['self']['collections'])}."
        )
    elif signals or "volume" in seen or "returned" in seen or "per_request" in seen:
        lines.append(
            "Check whether an approved export or scheduled job explains the increase."
        )
    else:
        lines.append("Confirm the timing and operations with the account owner.")
    return lines
