from src.cache import wake_worker
from src.database import pool
from src.domain.contract import Parameters
from src.errors import Problem
from src.models import audit, datasets, runs


def submit(data, actor_id, key):
    with pool.connection() as conn:
        if datasets.retrieve(conn, data.dataset_id) is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        run, created = runs.enqueue(conn, data, actor_id, key)
        # Historical runs stored only the tuning field.  Re-validating with the
        # current contract supplies defaults, so compare the parsed values
        # rather than the raw stored mapping to avoid false key conflicts.
        if run["dataset_id"] != data.dataset_id or Parameters.model_validate(run["parameters"]) != data.parameters:
            raise Problem(409, "request_key_conflict", "Use a different idempotency key for this run.")
        if created:
            audit.record(conn, actor_id, "run.queued", run["id"], {"dataset_id": str(data.dataset_id)})
    if created:
        wake_worker()
    return run


def detail(run_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    return run


def list_runs(state, limit, offset):
    with pool.connection() as conn:
        return runs.latest(conn, state.value if state else None, limit, offset)
