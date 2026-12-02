"""History (history/). There's no API for reading it yet; people can delete their own home/away part.

A future read API must check current access for every item. Removed devices and rooms are for
admins only, and that has to be checked first: a member's "all" grant covers any ID, removed ones too.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from api.auth import get_session_user
from health import outside
from shared.database.core import AsyncSessionLocal
from shared.database.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/history", tags=["History"])


@router.delete("/presence/me")
async def delete_my_presence_history(request: Request, user: User = Depends(get_session_user)):
    """Delete the signed-in user's own home/away history (browser session only, not API tokens).
    Tracking continues: if they're still tracked, their current state is saved as a new start.
    The health data's daily time outside, worked out from it, goes too."""
    try:
        deleted = await request.app.state.history.delete_person(user.id)
        async with AsyncSessionLocal() as db:  # the daily time-outside totals worked out from it
            await outside.forget(db, user.id)
            await db.commit()
    except Exception as e:
        logger.error(f"Couldn't delete home/away history ({type(e).__name__})")
        raise HTTPException(status_code=503, detail="Your home/away history couldn't be deleted. Please try again.")
    return {
        "status": "success",
        "deleted": deleted,
        "message": "Your home/away history was deleted. Existing backups still contain it until they expire: "
                   "up to 14 days on the hub and 30 days on the PC.",
    }
