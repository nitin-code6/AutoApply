"""Start and stop the bot."""
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from jobbot.core import accounts, runtime
from jobbot.api import readiness, state
from jobbot.api.state import start_run

router = APIRouter(prefix="/api/run", tags=["run"])


class RunRequest(BaseModel):
    mode: str = "run"  # run | discover | apply
    limit: int | None = None


@router.post("/start")
def run_start(req: RunRequest):
    if req.mode not in ("run", "discover", "apply"):
        raise HTTPException(400, "mode must be run, discover or apply")
    problem = readiness.first_problem(req.mode)
    if problem:
        raise HTTPException(400, problem)
    if not start_run(req.mode, req.limit):
        raise HTTPException(409, "Your search is already running. Press Stop first to start a new one.")
    return {"ok": True}


@router.post("/stop")
def run_stop():
    user_id = accounts.current_user.get().id
    st = state.state_for(user_id)
    if st["running"]:  # only your own run
        runtime.stop_for(user_id).set()
        st["stop_at"] = st.get("stop_at") or time.time()  # Start works again at once if it never ends
        token = runtime.current_owner.set(user_id)  # the line goes to this user's Activity log
        try:
            print("Stopping...")
        finally:
            runtime.current_owner.reset(token)
        from jobbot.api import scheduler
        scheduler.cover_due_slots(user_id, why="you pressed Stop")  # Stop never sets off a scheduled run
    from jobbot.api.routes import extension
    extension.request_stop(user_id)  # and the extension, if it is applying
    return {"ok": True}
