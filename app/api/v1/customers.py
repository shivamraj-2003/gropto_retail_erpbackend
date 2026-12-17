import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_permission
from app.api.v1.loyalty import get_or_create_loyalty_config
from app.core.database import get_db
from app.models.models import Customer, LoyaltyLedger
from app.services.audit import write_audit
from app.schemas.schemas_phase2 import CustomerLookupOut
from app.services.loyalty import apply_ledger_entry, get_balance as get_loyalty_balance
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


class CustomerPatch(BaseModel):
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    credit_limit: float | None = None
    clear_credit_limit: bool = False


class CustomerCreate(CustomerPatch):
    phone: str


@router.post("", status_code=201)
async def create_customer(
    body: CustomerCreate,
    db: AsyncSession = Depends(get_db),
    _current: CurrentUser = Depends(require_permission("crm.customer.view")),
) -> dict:
    digits = "".join(ch for ch in body.phone if ch.isdigit())
    if len(digits) != 10:
        raise HTTPException(status_code=422, detail="Phone must be a 10-digit mobile number")
    if await db.scalar(select(Customer.id).where(Customer.phone == digits)) is not None:
        raise HTTPException(status_code=409, detail="A customer with this phone number already exists")
    email = (body.email or "").strip()
    if email and "@" not in email:
        raise HTTPException(status_code=422, detail="Email is not valid")
    if body.credit_limit is not None and body.credit_limit < 0:
        raise HTTPException(status_code=422, detail="Credit limit cannot be negative")
    customer = Customer(phone=digits, name=(body.name or "").strip() or None, email=email or None, credit_limit=body.credit_limit)
    db.add(customer)
    await db.commit()
    return {"id": str(customer.id), "phone": customer.phone, "name": customer.name, "email": customer.email,
            "credit_limit": float(customer.credit_limit) if customer.credit_limit is not None else None,
            "loyalty_points": 0.0, "created_at": customer.created_at.isoformat() if customer.created_at else None}


class AddPoints(BaseModel):
    points: float
    reason: str


@router.post("/{customer_id}/loyalty-points")
async def add_loyalty_points(
    customer_id: uuid.UUID,
    body: AddPoints,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_permission("loyalty.config.configure")),
) -> dict:
    """Gives a customer extra loyalty points (a goodwill or correction entry in the ledger, written to the audit log)."""
    if not (0 < body.points <= 100000):
        raise HTTPException(status_code=422, detail="Points must be more than 0 and at most 100000")
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Write a reason")
    if await db.get(Customer, customer_id) is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    entry = await apply_ledger_entry(
        db, customer_id=customer_id, delta_points=body.points, reason=reason, source_type="manual_add", source_id=uuid.uuid4()
    )
    await write_audit(
        db, user_id=current.user_id, role_code=current.role_code, store_id=None, device_id=current.device_id,
        action="loyalty.points_added", entity_type="customer", entity_id=customer_id,
        new_value={"points": body.points, "ledger_id": str(entry.id)}, reason=reason,
    )
    await db.commit()
    return {"balance": await get_loyalty_balance(db, customer_id=customer_id)}


@router.patch("/{customer_id}")
async def update_customer(
    customer_id: uuid.UUID,
    body: CustomerPatch,
    db: AsyncSession = Depends(get_db),
    _current: CurrentUser = Depends(require_permission("crm.customer.view")),
) -> dict:
    customer = await db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    if body.phone is not None:
        digits = "".join(ch for ch in body.phone if ch.isdigit())
        if len(digits) != 10:
            raise HTTPException(status_code=422, detail="Phone must be a 10-digit mobile number")
        if digits != customer.phone:
            taken = await db.scalar(select(Customer.id).where(Customer.phone == digits))
            if taken is not None:
                raise HTTPException(status_code=409, detail="Another customer already has this phone number")
            customer.phone = digits
    if body.name is not None:
        customer.name = body.name.strip() or None
    if body.email is not None:
        email = body.email.strip()
        if email and "@" not in email:
            raise HTTPException(status_code=422, detail="Email is not valid")
        customer.email = email or None
    if body.clear_credit_limit:
        customer.credit_limit = None
    elif body.credit_limit is not None:
        if body.credit_limit < 0:
            raise HTTPException(status_code=422, detail="Credit limit cannot be negative")
        customer.credit_limit = body.credit_limit
    await db.commit()
    return {"id": str(customer.id), "phone": customer.phone, "name": customer.name, "email": customer.email,
            "credit_limit": float(customer.credit_limit) if customer.credit_limit is not None else None}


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
