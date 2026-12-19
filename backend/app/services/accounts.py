"""Account bootstrap."""
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import User
from app.security import hash_password

log = logging.getLogger("namaz.accounts")
MIN_PASSWORD_LENGTH = 10


def normalise_email(email: str) -> str:
    return email.strip().lower()


async def seed_superadmin(session: AsyncSession, settings: Settings) -> bool:
    """Creates the first superadmin from SUPERADMIN_EMAIL / SUPERADMIN_PASSWORD when none exists yet."""
    if await session.scalar(select(User.id).where(User.role == "superadmin").limit(1)) is not None:
        return False
    email, password = normalise_email(settings.superadmin_email), settings.superadmin_password
    if not email or not password:
        log.warning("No superadmin exists. Set SUPERADMIN_EMAIL and SUPERADMIN_PASSWORD to create one.")
        return False
    if "@" not in email or len(password) < MIN_PASSWORD_LENGTH:
        log.error("SUPERADMIN_EMAIL must be an email and SUPERADMIN_PASSWORD at least %d characters.", MIN_PASSWORD_LENGTH)
        return False
    if await session.scalar(select(User.id).where(User.email == email)) is not None:
        log.error("A non-superadmin account already uses SUPERADMIN_EMAIL; not seeding.")
        return False
    session.add(User(email=email, password_hash=hash_password(password), role="superadmin"))
    await session.commit()
    log.info("Created the first superadmin account (%s).", email)
    return True
