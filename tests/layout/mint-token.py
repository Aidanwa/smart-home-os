# Runs INSIDE the home_gateway container (fed on stdin by run.sh).
# Prints a 15-minute session JWT for the first active user to stdout.
# run.sh redirects it straight into a private temp file; never print it anywhere else.
import asyncio

from sqlalchemy import select

from core.security import create_access_token
from shared.database.core import AsyncSessionLocal
from shared.database.models import User


async def main() -> None:
    async with AsyncSessionLocal() as s:
        user = (await s.execute(select(User).where(User.is_active == True).limit(1))).scalar_one()  # noqa: E712
    print(create_access_token(str(user.id), user.session_version, minutes=15), end="")


asyncio.run(main())
