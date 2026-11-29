import logging

from fastapi import APIRouter, Depends, HTTPException

from app.ai.rate_limit import ai_client_rate_limit

from .engine import SimplePlanner
from .schemas import PlannerInput, PlannerOutput

router = APIRouter()
logger = logging.getLogger(__name__)

_planner = SimplePlanner()

@router.post("/generate", response_model=PlannerOutput)
async def generate_plan(
    payload: PlannerInput,
    _client: None = Depends(ai_client_rate_limit),
):
    try:
        plan = _planner.generate(payload)
        return PlannerOutput(**plan)
    except Exception as exc:
        logger.exception("Planner generation failed")
        raise HTTPException(
            status_code=500,
            detail="Could not generate a plan.",
        ) from exc
