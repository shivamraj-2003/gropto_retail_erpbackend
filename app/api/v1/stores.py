import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.api.deps import CurrentUser, require_permission, require_store_access
from app.core.database import get_db
from app.models.models import Role, Store
from app.models.models_phase2 import Warehouse
from app.models.models_phase3 import StoreFootfall
from app.schemas.schemas_phase2 import (
    RoleOut,
    StoreCreateIn,
    StoreCreateResult,
    StoreFootfallIn,
    StoreFootfallOut,
    StoreOut,
    StoreUpdateIn,
    StoreUpdateResult,
    WarehouseCreateIn,
    WarehouseOut,
    WarehouseUpdateIn,
)
from app.services.approvals import submit_or_apply
from app.services.audit import write_audit

router = APIRouter(tags=["stores"])


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    db: AsyncSession = Depends(get_db),
    _current: CurrentUser = Depends(require_permission("rbac.role.view")),
) -> list[Role]:
    """Lets the frontend read discount limits (and any other role metadata) from
    the single source of truth instead of a hand-maintained duplicate constant —
    closes the gap noted in frontend/shared/roleLimits.ts."""
    result = await db.execute(select(Role).order_by(Role.name))
    return list(result.scalars().all())


@router.get("/stores", response_model=list[StoreOut])
async def list_stores(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    _current: CurrentUser = Depends(require_permission("masterdata.store.view")),
) -> list[Store]:
    """Active stores only by default — needed for cross-store pickers like the
    transfer destination selector. No store-scoping check: seeing the store
    list (name/code) isn't sensitive the way its transactions are.
    Point 15 audit fix: include_inactive lets master-data admin screens see
    (and reactivate) a deactivated store — previously it just vanished from
    every list with no way back."""
    stmt = select(Store).order_by(Store.name)
    if not include_inactive:
        stmt = stmt.where(Store.is_active.is_(True))
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.post("/stores", response_model=StoreCreateResult, status_code=201)
async def create_store(
    payload: StoreCreateIn,
    current: CurrentUser = Depends(require_permission("masterdata.store.create")),
    db: AsyncSession = Depends(get_db),
) -> StoreCreateResult:
    """Onboards a new franchise location. Super Admin's call applies
    immediately; an Admin's call queues for Super Admin approval — same
    engine every other sensitive change in this app goes through."""
    existing = await db.execute(select(Store).where(Store.code == payload.code))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail=f"Store code '{payload.code}' is already in use")

    new_store_id = uuid.uuid4()
    new_value = {
        "store_id": str(new_store_id),
        "code": payload.code,
        "name": payload.name,
        "city": payload.city,
        "cluster": payload.cluster,
        "area_sqft": payload.area_sqft,
        "target_revenue_monthly": payload.target_revenue_monthly,
        "company_id": str(payload.company_id) if payload.company_id else None,
        "gstin": payload.gstin,
        "state": payload.state,
        "einvoice_applicable": payload.einvoice_applicable,
        "aato_threshold": payload.aato_threshold,
    }
    request = await submit_or_apply(
        db,
        current=current,
        request_type="store_create",
        entity_type="store",
        entity_id=new_store_id,
        old_value=None,
        new_value=new_value,
        reason=f"New store: {payload.name} ({payload.code})",
        store_id=None,
    )
    await db.commit()

    if request.status == "approved":
        return StoreCreateResult(status="created", store_id=new_store_id)
    return StoreCreateResult(status="pending_approval", request_id=request.id)


@router.put("/stores/{store_id}", response_model=StoreUpdateResult)
@router.patch("/stores/{store_id}", response_model=StoreUpdateResult)
async def update_store(
    store_id: uuid.UUID,
    payload: StoreUpdateIn,
    current: CurrentUser = Depends(require_permission("masterdata.store.update")),
    db: AsyncSession = Depends(get_db),
) -> StoreUpdateResult:
    if (
        payload.name is None
        and payload.city is None
        and payload.cluster is None
        and payload.area_sqft is None
        and payload.target_revenue_monthly is None
        and payload.company_id is None
        and payload.gstin is None
        and payload.state is None
        and payload.einvoice_applicable is None
        and payload.aato_threshold is None
        and payload.is_active is None
    ):
        raise HTTPException(status_code=400, detail="Provide at least one field to change")

    store = await db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    old_value = {
        "name": store.name,
        "city": store.city,
        "cluster": store.cluster,
        "area_sqft": float(store.area_sqft) if store.area_sqft is not None else None,
        "target_revenue_monthly": float(store.target_revenue_monthly) if store.target_revenue_monthly is not None else None,
        "company_id": str(store.company_id) if store.company_id else None,
        "gstin": store.gstin,
        "state": store.state,
        "einvoice_applicable": store.einvoice_applicable,
        "aato_threshold": float(store.aato_threshold) if store.aato_threshold is not None else None,
        "is_active": store.is_active,
    }
    new_value: dict = {}
    if payload.name is not None:
        new_value["name"] = payload.name
    if payload.city is not None:
        new_value["city"] = payload.city
    if payload.cluster is not None:
        new_value["cluster"] = payload.cluster
    if payload.area_sqft is not None:
        new_value["area_sqft"] = payload.area_sqft
    if payload.target_revenue_monthly is not None:
        new_value["target_revenue_monthly"] = payload.target_revenue_monthly
    if payload.company_id is not None:
        new_value["company_id"] = str(payload.company_id)
    if payload.gstin is not None:
        new_value["gstin"] = payload.gstin
    if payload.state is not None:
        new_value["state"] = payload.state
    if payload.einvoice_applicable is not None:
        new_value["einvoice_applicable"] = payload.einvoice_applicable
    if payload.aato_threshold is not None:
        new_value["aato_threshold"] = payload.aato_threshold
    if payload.is_active is not None:
        new_value["is_active"] = payload.is_active

    request = await submit_or_apply(
        db,
        current=current,
        request_type="store_update",
        entity_type="store",
        entity_id=store_id,
        old_value=old_value,
        new_value=new_value,
        reason=f"Updated store {store.code}",
        store_id=store_id,
    )
    await db.commit()

    if request.status == "approved":
        return StoreUpdateResult(status="updated")
    return StoreUpdateResult(status="pending_approval", request_id=request.id)


@router.put("/stores/{store_id}/footfall", response_model=StoreFootfallOut)
async def log_store_footfall(
    store_id: uuid.UUID,
    payload: StoreFootfallIn,
    current: CurrentUser = Depends(require_permission("store.footfall.update")),
    db: AsyncSession = Depends(get_db),
) -> StoreFootfall:
    """Point 3 audit fix: the Conversion % KPI needs a visitor count, and no
    footfall-counting hardware exists anywhere in this system — this is a
    manual daily entry (store manager logs the day's walk-in count), same
    trust model as a manual cash-drawer count. One row per store per day;
    re-submitting the same date corrects it rather than duplicating."""
    require_store_access(store_id, current)
    store = await db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    stmt = (
        pg_insert(StoreFootfall)
        .values(
            store_id=store_id,
            business_date=payload.business_date,
            footfall_count=payload.footfall_count,
            recorded_by=current.user_id,
        )
        .on_conflict_do_update(
            index_elements=["store_id", "business_date"],
            set_={"footfall_count": payload.footfall_count, "recorded_by": current.user_id},
        )
        .returning(StoreFootfall)
    )
    row = (await db.execute(stmt)).scalar_one()
    await db.commit()
    return row


@router.get("/warehouses", response_model=list[WarehouseOut])
async def list_warehouses(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    _current: CurrentUser = Depends(require_permission("masterdata.warehouse.view")),
) -> list[Warehouse]:
    stmt = select(Warehouse).order_by(Warehouse.name)
    if not include_inactive:
        stmt = stmt.where(Warehouse.is_active.is_(True))
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.post("/warehouses", response_model=WarehouseOut, status_code=201)
async def create_warehouse(
    payload: WarehouseCreateIn,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_permission("masterdata.warehouse.create")),
) -> Warehouse:
    """Point 15 audit fix: only GET /warehouses ever existed — no role,
    including Super Admin, could create a warehouse through the app; rows
    could only be added by a seed script or raw SQL. This is the first
    real write path a warehouse has ever had."""
    existing = (await db.execute(select(Warehouse).where(Warehouse.code == payload.code))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Warehouse code '{payload.code}' already exists")
    warehouse = Warehouse(code=payload.code, name=payload.name, city=payload.city, address=payload.address, phone=payload.phone, email=payload.email)
    db.add(warehouse)
    await db.flush()
    await write_audit(
        db,
        user_id=current.user_id,
        role_code=current.role_code,
        store_id=None,
        device_id=current.device_id,
        action="warehouse.created",
        entity_type="warehouse",
        entity_id=warehouse.id,
        new_value=payload.model_dump(mode="json"),
    )
    await db.commit()
    await db.refresh(warehouse)
    return warehouse


@router.put("/warehouses/{warehouse_id}", response_model=WarehouseOut)
async def update_warehouse(
    warehouse_id: uuid.UUID,
    payload: WarehouseUpdateIn,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_permission("masterdata.warehouse.update")),
) -> Warehouse:
    if not payload.model_dump(exclude_none=True):
        raise HTTPException(status_code=400, detail="Provide at least one field to change")

    warehouse = await db.get(Warehouse, warehouse_id)
    if warehouse is None:
        raise HTTPException(status_code=404, detail="Warehouse not found")

    old_value = {"name": warehouse.name, "city": warehouse.city, "address": warehouse.address, "phone": warehouse.phone, "email": warehouse.email, "is_active": warehouse.is_active}
    new_value: dict = {}
    if payload.name is not None:
        warehouse.name = payload.name
        new_value["name"] = payload.name
    if payload.city is not None:
        warehouse.city = payload.city
        new_value["city"] = payload.city
    for field in ("address", "phone", "email"):
        value = getattr(payload, field)
        if value is not None:
            setattr(warehouse, field, value.strip() or None)
            new_value[field] = value.strip() or None
    if payload.is_active is not None:
        warehouse.is_active = payload.is_active
        new_value["is_active"] = payload.is_active

    await write_audit(
        db,
        user_id=current.user_id,
        role_code=current.role_code,
        store_id=None,
        device_id=current.device_id,
        action="warehouse.updated",
        entity_type="warehouse",
        entity_id=warehouse.id,
        old_value=old_value,
        new_value=new_value,
    )
    await db.commit()
    await db.refresh(warehouse)
    return warehouse
