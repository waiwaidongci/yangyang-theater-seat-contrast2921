"""Handoff criterion for 巡演座位分区对比."""


RULE = {"metric": 'supported_zone_share', "operator": '>=', "threshold": 0.8,
        "success_action": 'publish_seat_zone_contrasts', "fallback_action": 'remeasure_sparse_seating_zones'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value >= RULE["threshold"]
    diagnostics = result.get("diagnostics", {})
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "baseline": {
            "method": diagnostics.get("baseline_method", "batch_median"),
            "decay_seconds": diagnostics.get("baseline_decay_seconds"),
            "requested_method": diagnostics.get("baseline_requested_method"),
            "requested_seconds": diagnostics.get("baseline_requested_seconds"),
            "fallback": diagnostics.get("baseline_fallback", False),
            "reason": diagnostics.get("baseline_reason"),
            "measured_range_seconds": diagnostics.get("measured_decay_range_seconds"),
        },
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
