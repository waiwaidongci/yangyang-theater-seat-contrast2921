"""Input contract for 巡演座位分区对比."""
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-theater-seat-contrast'
TITLE = '巡演座位分区对比'
METHOD = 'Helmert 对比编码'
TEAM = '巡演团队的三人声场联调组'
WORKFLOW = '卸车后按座区登记语音清晰度，前沿、中场、后沿和侧楼层各有缺席测点。原表以任意基准区比较，基线一换差值命名就错，房间衰减对后区的作用又被主效应掩盖。'
DOWNSTREAM = '交接 Helmert 座区对比、混响交互项、各区与前序座区的平均差和稀疏测点复核名单。'
RESOURCE = 'seat-speech-probes'
SAMPLE_FILE = 'tour-venue-speech-v25.csv'
MIN_ROWS = 35


PRIMARY_OUTPUT = 'zone_mean_gap_db'

# The tour contract fixes 1.5s as the cross-venue reference, while the new
# venue procedure centers on this batch's median.  A handoff may only sign one
# effective baseline, so the batch names which one it wants and the result
# records which one it actually used.
CONTRACT_BASELINE_SECONDS = 1.5
# A fixed reference is only usable if the batch sampled tightly around it; a
# bracket wider than this share of the measured span (bounded below by an
# absolute floor) means the reference sits in an unmeasured gap.
BRACKET_GAP_SHARE = 0.15
MIN_BRACKET_GAP_SECONDS = 0.15


class BaselineMethod(StrEnum):
    BATCH_MEDIAN = 'batch_median'
    CONTRACT_FIXED = 'contract_fixed'


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    seat_zone: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    decay_s: float = Field(ge=0.1, le=8)
    clarity_db: float = Field(ge=-30, le=40)


class Parameters(BaseModel):
    # Numbers stay strict against the contract; the baseline enum accepts its
    # JSON string form so requests remain plain JSON.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    minimum_zone_size: int = Field(8, ge=3, le=30, strict=True)
    baseline: BaselineMethod = BaselineMethod.BATCH_MEDIAN
    contract_baseline_seconds: float = Field(CONTRACT_BASELINE_SECONDS, ge=0.1, le=8, strict=True)


def select_baseline(rows, params):
    """Decide the single baseline a batch may sign and record why.

    ``contract_fixed`` is only defensible while this batch actually measured
    decay times bracketing the contract reference.  When the reference sits in
    an unmeasured gap (for example front rows stopping at 1.0s and rear rows
    starting at 1.8s, which leaves 1.5s unsampled), switching would sign a
    difference this batch cannot support.  The switch then fails and the
    legacy batch-median result is kept, with the failure stated in the result.
    """
    decay = sorted(row["decay_s"] for row in rows)
    if not decay:
        raise ValueError("Provide at least one decay measurement to establish a baseline.")
    low, high = decay[0], decay[-1]
    if params.baseline != BaselineMethod.CONTRACT_FIXED:
        return {
            "method": BaselineMethod.BATCH_MEDIAN.value,
            "requested_method": BaselineMethod.BATCH_MEDIAN.value,
            "requested_seconds": None, "fallback": False, "reason": None,
            "measured_range_seconds": [low, high], "reference_bracket_seconds": None,
        }
    requested = params.contract_baseline_seconds
    below, above = bracket(decay, requested)
    tolerance = max(MIN_BRACKET_GAP_SECONDS, BRACKET_GAP_SHARE * (high - low))
    supported = below is not None and above is not None and (above - below) <= tolerance
    if supported:
        return {
            "method": BaselineMethod.CONTRACT_FIXED.value,
            "requested_method": BaselineMethod.CONTRACT_FIXED.value,
            "requested_seconds": requested, "fallback": False, "reason": None,
            "measured_range_seconds": [low, high],
            "reference_bracket_seconds": [below, above],
        }
    return {
        "method": BaselineMethod.BATCH_MEDIAN.value,
        "requested_method": BaselineMethod.CONTRACT_FIXED.value,
        "requested_seconds": requested, "fallback": True,
        "reason": (
            f"Requested contract baseline {requested:.6f}s is not bracketed by sufficiently "
            f"close measurements (nearest {format_bracket(below, above)}, "
            f"limit {tolerance:.6f}s; measured {low:.6f}s-{high:.6f}s); "
            f"kept the legacy batch-median result."
        ),
        "measured_range_seconds": [low, high],
        "reference_bracket_seconds": [below, above],
    }


def bracket(ordered, reference):
    """Nearest measured decay at or below/above the reference, if any."""
    below = max((value for value in ordered if value <= reference), default=None)
    above = min((value for value in ordered if value >= reference), default=None)
    return below, above


def format_bracket(below, above):
    low = f"{below:.6f}" if below is not None else "none"
    high = f"{above:.6f}" if above is not None else "none"
    return f"{low}-{high}"


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
