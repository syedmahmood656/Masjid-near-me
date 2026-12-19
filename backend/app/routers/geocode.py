from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_nominatim
from app.schemas import GeocodePlace
from app.services.nominatim import GeocodeUpstreamError, NominatimService
from app.services.throttle import TooManyWaiters

router = APIRouter(prefix="/api", tags=["geocode"])


@router.get("/geocode", response_model=list[GeocodePlace])
async def geocode(
    nominatim: Annotated[NominatimService, Depends(get_nominatim)],
    q: Annotated[str, Query(min_length=2, max_length=200)],
) -> list[GeocodePlace]:
    try:
        return await nominatim.search(q.strip())
    except TooManyWaiters:
        raise HTTPException(status_code=429, detail="Too many search requests, please slow down") from None
    except GeocodeUpstreamError:
        raise HTTPException(status_code=502, detail="Place search is temporarily unavailable") from None
