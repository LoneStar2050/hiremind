"""Look after accounts.

  python -m scripts.accounts list                      who has an account, and what they have spent on AI
  python -m scripts.accounts set-password EMAIL        asks for a new password, and signs them out everywhere
  python -m scripts.accounts reset-spending EMAIL      gives them their full AI credit again
"""
import asyncio
import getpass
import sys

from sqlalchemy import delete, select

from app.accounts import set_password
from app.config import settings
from app.db import SessionLocal, engine
from app.models import Account, AIUsage, User
from app.schemas import PASSWORD_MIN


async def main(args: list[str]) -> None:
    async with SessionLocal() as s:
        if args == ["list"]:
            rows = (await s.execute(select(User.email, Account.user_id, AIUsage.spent_usd)
                                    .outerjoin(Account, Account.user_id == User.id)
                                    .outerjoin(AIUsage, AIUsage.user_id == User.id).order_by(User.created_at))).all()
            for email, has_password, spent in rows:
                print(f"{email:40} ${spent or 0:.4f} of ${settings.ai_budget_usd:.2f}"
                      f"{'' if has_password else '   (no password yet)'}")
        elif len(args) == 2 and args[0] in ("set-password", "reset-spending"):
            user_id = await s.scalar(select(User.id).where(User.email == args[1].strip().lower()))
            if not user_id:
                sys.exit(f"No account for {args[1]}")
            if args[0] == "set-password":
                password = getpass.getpass("New password (nothing shows as you type): ")
                if len(password) < PASSWORD_MIN:
                    sys.exit(f"Use at least {PASSWORD_MIN} characters.")
                if password != getpass.getpass("Same again: "):
                    sys.exit("Those didn't match. Nothing was changed.")
                await set_password(s, user_id, password)
            else:
                await s.execute(delete(AIUsage).where(AIUsage.user_id == user_id))
                await s.commit()
            print("Done.")
        else:
            sys.exit(__doc__)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
