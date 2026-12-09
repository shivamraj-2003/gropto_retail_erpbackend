from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_permission
from app.api.v1.loyalty import get_or_create_loyalty_config
from app.core.database import get_db
from app.models.models import Customer, LoyaltyLedger
from app.schemas.schemas_phase2 import CustomerLookupOut
from app.services.loyalty import get_balance as get_loyalty_balance
from app.services.wallet import get_wallet_balance

router = APIRouter(prefix="/customers", tags=["customers"])


@router.get("")
async def list_customers(
    q: str = "",
    limit: int = 20,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    _current: CurrentUser = Depends(require_permission("crm.customer.view")),
) -> dict:
    """All customers, 20 at a time, newest name order, with each one's loyalty points."""
    limit = max(1, min(limit, 100))
    where = []
    term = q.strip()
    if term:
        like = f"%{term}%"
        where.append(or_(Customer.phone.ilike(like), Customer.name.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(Customer).where(*where)) or 0
    points = (
        select(LoyaltyLedger.customer_id, func.coalesce(func.sum(LoyaltyLedger.delta_points), 0).label("pts"))
        .group_by(LoyaltyLedger.customer_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(Customer, func.coalesce(points.c.pts, 0))
            .outerjoin(points, points.c.customer_id == Customer.id)
            .where(*where)
            .order_by(func.lower(Customer.name), Customer.phone)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return {
        "total": total,
        "items": [
            {
                "id": str(c.id), "phone": c.phone, "name": c.name, "email": c.email,
                "credit_limit": float(c.credit_limit) if c.credit_limit is not None else None,
                "loyalty_points": float(pts), "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c, pts in rows
        ],
    }


@router.get("/lookup", response_model=CustomerLookupOut)
async def lookup_customer(
    phone: str,
    db: AsyncSession = Depends(get_db),
    _current: CurrentUser = Depends(require_permission("pos.customer.view")),
) -> dict:
    """Point 4 audit fix: the POS had no way to show a cashier how many
    loyalty points or how much wallet balance a customer could actually
    redeem — redemption/wallet-tender UI needs this to validate before
    the sale is even attempted."""
    customer = (await db.execute(select(Customer).where(Customer.phone == phone))).scalar_one_or_none()
    if customer is None:
        raise HTTPException(status_code=404, detail="No customer found for this phone number")

    config = await get_or_create_loyalty_config(db)
    loyalty_balance = await get_loyalty_balance(db, customer_id=customer.id)
    wallet_balance = await get_wallet_balance(db, customer_id=customer.id)
    from sqlalchemy import func

    from app.models.models_credit import CreditEntry

    owed = await db.scalar(select(func.coalesce(func.sum(CreditEntry.amount), 0)).where(CreditEntry.customer_id == customer.id))

    return {
        "customer_id": customer.id,
        "phone": customer.phone,
        "name": customer.name,
        "loyalty_balance_points": loyalty_balance,
        "loyalty_redeemable_value": round(loyalty_balance * float(config.redeem_value), 2)
        if loyalty_balance >= float(config.min_balance_to_redeem)
        else 0.0,
        "wallet_balance": wallet_balance,
        "credit_owed": round(float(owed or 0), 2),
        "credit_limit": float(customer.credit_limit) if customer.credit_limit is not None else None,
    }
