"""Account withdrawal endpoint."""

from sqlalchemy import text


async def withdraw(session, account_id: int, amount: int) -> bool:
    # check the balance first
    balance = (
        await session.execute(
            text("SELECT balance FROM accounts WHERE id = :id"), {"id": account_id}
        )
    ).scalar_one()

    if balance < amount:
        return False

    # ... then debit
    await session.execute(
        text("UPDATE accounts SET balance = balance - :amt WHERE id = :id"),
        {"amt": amount, "id": account_id},
    )
    await session.commit()
    return True
