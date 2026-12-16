"""Phase 2 — Operational ERP Expansion: warehouse, procurement expansion, store cash
operations, returns/refunds, advanced inventory, finance foundation, fraud/loss
prevention. Additive to the Phase 1 schema — no Phase 1 table is altered."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.models import uuid_pk

# ---------------------------------------------------------------------------
# Warehouse management
# ---------------------------------------------------------------------------


class Warehouse(Base):
    __tablename__ = "warehouses"
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    city: Mapped[str | None] = mapped_column(String)
    address: Mapped[str | None] = mapped_column(String)
    phone: Mapped[str | None] = mapped_column(String)
    email: Mapped[str | None] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class WarehouseLocation(Base):
    __tablename__ = "warehouse_locations"
    id: Mapped[uuid.UUID] = uuid_pk()
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    zone: Mapped[str] = mapped_column(String, nullable=False)
    rack: Mapped[str] = mapped_column(String, nullable=False)
    bin: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (UniqueConstraint("warehouse_id", "zone", "rack", "bin"),)


class WarehouseBalance(Base):
    """Mirrors inventory_balances' shape (product × location, cached quantity) but
    for warehouses — closes the gap noted in services/transfers.py where a
    warehouse leg used to only record the transfer document without moving a
    balance anywhere."""

    __tablename__ = "warehouse_balances"
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), primary_key=True)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), primary_key=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Grn(Base):
    """Goods Receipt Note against a purchase order — variance vs expected captured on lines."""

    __tablename__ = "grn"
    id: Mapped[uuid.UUID] = uuid_pk()
    # Point 5 audit fix: GRNs had no human-readable identifier, only a bare UUID.
    grn_number: Mapped[str | None] = mapped_column(String, unique=True)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_orders.id"))
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"))
    received_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String, default="draft")  # draft, qc_hold, accepted, rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    items: Mapped[list["GrnItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class GrnItem(Base):
    __tablename__ = "grn_items"
    id: Mapped[uuid.UUID] = uuid_pk()
    grn_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("grn.id", ondelete="CASCADE"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    expected_qty: Mapped[float] = mapped_column(Numeric(12, 3), default=0)
    received_qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    batch_number: Mapped[str | None] = mapped_column(String)
    mfg_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    qc_status: Mapped[str] = mapped_column(String, default="accepted")  # accepted, rejected, damaged
    # Point 5 audit fix: QC used to be a single tag applied by whoever receives,
    # with no distinct reviewer or timestamp.
    qc_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    qc_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Transfer(Base):
    """Two-sided document: warehouse-to-store, store-to-store, store-to-warehouse."""

    __tablename__ = "transfers"
    id: Mapped[uuid.UUID] = uuid_pk()
    source_type: Mapped[str] = mapped_column(String, nullable=False)  # store, warehouse
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    dest_type: Mapped[str] = mapped_column(String, nullable=False)
    dest_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # draft (saved, nothing moved), dispatched (on the way), partially_received (some arrived, rest awaited),
    # received (all accounted for), discrepancy (closed with a shortage / excess / damage to settle), resolved, cancelled
    status: Mapped[str] = mapped_column(String, default="dispatched")
    dispatched_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    received_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    dispatched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # TR-000123 on screen and paper; assigned by the database.
    transfer_no: Mapped[int] = mapped_column(server_default=text("nextval('transfer_no_seq')"))
    note: Mapped[str | None] = mapped_column(Text)
    # Sent before the purchase entry was made: the sender's stock may go below zero until that entry is recorded.
    bill_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    items: Mapped[list["TransferItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class TransferItem(Base):
    __tablename__ = "transfer_items"
    id: Mapped[uuid.UUID] = uuid_pk()
    transfer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("transfers.id", ondelete="CASCADE"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    dispatched_qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    # Good units counted in at the destination, all deliveries added up (None until something arrives).
    received_qty: Mapped[float | None] = mapped_column(Numeric(12, 3))
    # Arrived but not sellable; recorded here, not added to sellable stock.
    damaged_qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    # How much of the shortage / excess was settled, and how (write_off, return_to_source, reduce_sender, send_back).
    settled_qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    resolution: Mapped[str | None] = mapped_column(String)


class TransferPurchaseLink(Base):
    """Which purchase-bill lines a transfer's stock was taken from, so a bill shows how much of it is still to send."""

    __tablename__ = "transfer_purchase_links"
    id: Mapped[uuid.UUID] = uuid_pk()
    transfer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("transfers.id", ondelete="CASCADE"), nullable=False)
    purchase_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_items.id"), nullable=False)
    qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)


# ---------------------------------------------------------------------------
# Procurement expansion
# ---------------------------------------------------------------------------


class PurchaseRequisition(Base):
    __tablename__ = "purchase_requisitions"
    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"), nullable=False)
    requested_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, default="draft")  # draft, submitted, converted, rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    items: Mapped[list["PurchaseRequisitionItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class PurchaseRequisitionItem(Base):
    __tablename__ = "purchase_requisition_items"
    id: Mapped[uuid.UUID] = uuid_pk()
    requisition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_requisitions.id", ondelete="CASCADE")
    )
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)


class VendorQuotation(Base):
    __tablename__ = "vendor_quotations"
    id: Mapped[uuid.UUID] = uuid_pk()
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    quoted_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    valid_until: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[uuid.UUID] = uuid_pk()
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=False)
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"))
    requisition_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_requisitions.id"))
    # Point 6 audit fix: "received" used to be set unconditionally on the
    # first GRN against a PO regardless of whether it was a partial receipt;
    # "rejected"/"cancelled" are now real reachable states too (see
    # approvals.py's reject hook and the new cancel endpoint).
    status: Mapped[str] = mapped_column(String, default="pending_approval")
    # pending_approval, approved, rejected, partially_received, received, cancelled, closed
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    items: Mapped[list["PurchaseOrderItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"
    id: Mapped[uuid.UUID] = uuid_pk()
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="CASCADE")
    )
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    unit_cost: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    # Point 6 audit fix: no scheme/discount or tax existed on a PO line at all.
    discount_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    # Cumulative quantity actually received across every GRN raised against
    # this PO line — the field that was missing entirely, which is why
    # over/under-receiving was never checked.
    received_qty: Mapped[float] = mapped_column(Numeric(12, 3), default=0)
    product = relationship("Product", lazy="joined")

    @property
    def product_name(self) -> str | None:
        return self.product.name if self.product else None

    @property
    def product_item_code(self) -> int | None:
        return self.product.item_code if self.product else None

    @property
    def hsn_code(self) -> str | None:
        return getattr(self.product, "hsn_code", None) if self.product else None


class VendorPerformanceSnapshot(Base):
    """Refreshed nightly (scheduler job) rather than a live materialized view,
    for simplicity. Point 6 audit fix: this table was never actually written
    to by any code despite the docstring's claim — see
    services/vendor_performance.py and scheduler.py's new job."""

    __tablename__ = "vendor_performance_snapshots"
    id: Mapped[uuid.UUID] = uuid_pk()
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=False)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    fill_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    avg_lead_time_days: Mapped[float] = mapped_column(Numeric(6, 2), default=0)
    rejection_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    price_variance_pct: Mapped[float] = mapped_column(Numeric(6, 2), default=0)
    service_score: Mapped[float] = mapped_column(Numeric(5, 2), default=0)

    __table_args__ = (UniqueConstraint("vendor_id", "snapshot_date"),)


# ---------------------------------------------------------------------------
# Store cash operations
# ---------------------------------------------------------------------------


class CashierShift(Base):
    __tablename__ = "cashier_shifts"
    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"), nullable=False)
    device_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("devices.id"), nullable=False)
    cashier_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    opening_float: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    # {"500": 4, "100": 8, ...} — the note/coin count the shift was opened with.
    opening_denominations: Mapped[dict | None] = mapped_column(JSONB)
    expected_cash: Mapped[float | None] = mapped_column(Numeric(12, 2))
    counted_cash: Mapped[float | None] = mapped_column(Numeric(12, 2))
    variance: Mapped[float | None] = mapped_column(Numeric(12, 2))
    # Point 4 audit fix: close used to take one lump counted-cash total only.
    # denomination_breakdown is an optional {"500": 10, "100": 25, ...} note
    # count, and tender_breakdown is the by-payment-mode total for the shift
    # (cash/card/upi/wallet/gift_voucher) so day close can reconcile more than
    # just cash.
    denomination_breakdown: Mapped[dict | None] = mapped_column(JSONB)
    tender_breakdown: Mapped[dict | None] = mapped_column(JSONB)
    # Point 10 audit fix: VARIANCE_TOLERANCE was defined in cash.py but never
    # referenced anywhere — no discrepancy classification or escalation
    # existed regardless of variance size. within_tolerance/shortage_flagged/
    # excess_flagged, set at close; variance_reason is the cashier's note,
    # required once the variance exceeds tolerance.
    variance_status: Mapped[str] = mapped_column(String, default="within_tolerance")
    variance_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="open")  # open, closed
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CashMovement(Base):
    __tablename__ = "cash_movements"
    id: Mapped[uuid.UUID] = uuid_pk()
    shift_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cashier_shifts.id"), nullable=False)
    direction: Mapped[str] = mapped_column(String, nullable=False)  # in, out
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DayClose(Base):
    __tablename__ = "day_close"
    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"), nullable=False)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_expected_cash: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    total_counted_cash: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    variance: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    # Point 4 audit fix: non-cash tenders (card/UPI/wallet/gift voucher) were
    # never reconciled at day close — aggregated across the day's shifts here.
    tender_breakdown: Mapped[dict | None] = mapped_column(JSONB)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("store_id", "business_date"),)


# ---------------------------------------------------------------------------
# Returns & refunds
# ---------------------------------------------------------------------------


class Return(Base):
    __tablename__ = "returns"
    id: Mapped[uuid.UUID] = uuid_pk()
    # empty for a return with no bill (the customer has no slip and no record): refunded at the current selling price, with approval
    sale_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sales.id"), nullable=True)
    no_bill: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"), nullable=False)
    requested_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    refund_total: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending")  # pending, approved, rejected, completed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Point 4 audit fix: "Exchange" had no distinct workflow anywhere — modeled
    # as a Return flagged as an exchange, linked to the replacement Sale once
    # it's billed (exchange_sale_id set after the fact via /returns/{id}/link-exchange).
    is_exchange: Mapped[bool] = mapped_column(Boolean, default=False)
    # how the customer was refunded: cash comes out of the till's drawer (a cash-out on the open shift), upi/card are paid back to them
    refund_mode: Mapped[str] = mapped_column(String, default="cash", server_default="cash")
    device_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("devices.id"))
    exchange_sale_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sales.id"))

    items: Mapped[list["ReturnItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class ReturnItem(Base):
    __tablename__ = "return_items"
    id: Mapped[uuid.UUID] = uuid_pk()
    return_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("returns.id", ondelete="CASCADE"))
    sale_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sale_items.id"), nullable=True)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    disposition: Mapped[str] = mapped_column(String, nullable=False)  # saleable, damaged, vendor_return
    refund_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)


# ---------------------------------------------------------------------------
# Stock count / cycle count (Point 4 audit fix — this workflow did not exist
# at all: /inventory/reconcile only compares cached balance vs ledger sum,
# never captures a physical count against expected quantity).
# ---------------------------------------------------------------------------


class StockCount(Base):
    __tablename__ = "stock_counts"
    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, default="counting")  # counting, pending_approval, completed, cancelled
    initiated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    finalized_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    lines: Mapped[list["StockCountLine"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class StockCountLine(Base):
    __tablename__ = "stock_count_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    count_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stock_counts.id", ondelete="CASCADE"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    expected_qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    counted_qty: Mapped[float | None] = mapped_column(Numeric(12, 3))
    variance: Mapped[float | None] = mapped_column(Numeric(12, 3))

    __table_args__ = (UniqueConstraint("count_id", "product_id"),)


# ---------------------------------------------------------------------------
# Gift vouchers (Point 4 audit fix — listed as a payment mode in
# PaymentModeMaster but had no balance/issuance model anywhere)
# ---------------------------------------------------------------------------


class GiftVoucher(Base):
    __tablename__ = "gift_vouchers"
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    initial_value: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    balance: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String, default="active")  # active, redeemed, expired, cancelled
    issued_to_customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"))
    issued_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    expires_at: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# Advanced inventory
# ---------------------------------------------------------------------------


class ReorderPoint(Base):
    __tablename__ = "reorder_points"
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"), primary_key=True)
    min_qty: Mapped[float] = mapped_column(Numeric(12, 3), default=0)
    max_qty: Mapped[float] = mapped_column(Numeric(12, 3), default=0)
    safety_stock: Mapped[float] = mapped_column(Numeric(12, 3), default=0)


# ---------------------------------------------------------------------------
# Finance foundation
# ---------------------------------------------------------------------------


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"), nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="pending")  # pending, approved, rejected
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VendorInvoice(Base):
    """Point 6 audit fix: no Invoice entity existed anywhere — GRN→Invoice
    had no real linkage, and nothing ever created a Payable from any
    procurement flow. This is the real entry point: recording a vendor's
    invoice against a PO/GRN runs a real three-way match and creates the
    resulting Payable."""

    __tablename__ = "vendor_invoices"
    id: Mapped[uuid.UUID] = uuid_pk()
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=False)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_orders.id"))
    grn_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("grn.id"))
    invoice_number: Mapped[str] = mapped_column(String, nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    invoice_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    # Point 10 audit fix: purchase-side GST data didn't exist at all — only a
    # single lump invoice_amount, no tax breakdown of any kind. All nullable
    # (informational capture, not required for the existing amount-based
    # three-way match, which is left untouched).
    taxable_value: Mapped[float | None] = mapped_column(Numeric(12, 2))
    cgst_amount: Mapped[float | None] = mapped_column(Numeric(12, 2))
    sgst_amount: Mapped[float | None] = mapped_column(Numeric(12, 2))
    igst_amount: Mapped[float | None] = mapped_column(Numeric(12, 2))
    place_of_supply: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="recorded")  # recorded, matched, discrepancy_flagged
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("vendor_id", "invoice_number", name="uq_vendor_invoice_number"),)


class Payable(Base):
    __tablename__ = "payables"
    id: Mapped[uuid.UUID] = uuid_pk()
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=False)
    purchase_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("purchases.id"))
    vendor_invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("vendor_invoices.id"))
    original_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    amount_due: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String, default="outstanding")  # outstanding, partially_paid, paid, overdue
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VendorPayment(Base):
    """Point 6 audit fix: payments had no model, no partial-payment support,
    and no approval workflow — Payable.status could only ever be a dead
    'paid' value nothing set."""

    __tablename__ = "vendor_payments"
    id: Mapped[uuid.UUID] = uuid_pk()
    payable_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("payables.id"), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    reference: Mapped[str | None] = mapped_column(String)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String, default="applied")  # applied, pending_approval
    # Point 10 audit fix: unlike every other money-moving table in this
    # codebase (Sale, LoyaltyLedger, InventoryMovement, ...), VendorPayment
    # had no idempotency protection at all — a retried/double-clicked
    # payment submission had no server-side guard against double-paying.
    idempotency_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# Fraud & loss prevention
# ---------------------------------------------------------------------------


class FraudAlert(Base):
    __tablename__ = "fraud_alerts"
    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id"))
    rule_code: Mapped[str] = mapped_column(String, nullable=False)
    severity: Mapped[str] = mapped_column(String, default="medium")  # low, medium, high
    details: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String, default="open")  # open, reviewed, dismissed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Point 13 audit fix: investigation workflow — previously an alert could
    # never be assigned or closed out by anyone through any code path.
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_note: Mapped[str | None] = mapped_column(Text)


class BillSettings(Base):
    """What the printed bill says (shop name, address, tax numbers, offer lines, terms). One row per store; the row with
    store_id null is the company-wide default every store without its own row uses."""

    __tablename__ = "bill_settings"
    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id", ondelete="CASCADE"), unique=True)
    heading: Mapped[str | None] = mapped_column(String)
    brand_name: Mapped[str | None] = mapped_column(String)
    legal_name: Mapped[str | None] = mapped_column(String)
    address: Mapped[str | None] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(String)
    fssai_no: Mapped[str | None] = mapped_column(String)
    cin_no: Mapped[str | None] = mapped_column(String)
    phone: Mapped[str | None] = mapped_column(String)
    website: Mapped[str | None] = mapped_column(String)
    footer_text: Mapped[str | None] = mapped_column(Text)  # one line per row
    terms_text: Mapped[str | None] = mapped_column(Text)  # one line per row
    sign_off: Mapped[str | None] = mapped_column(String)
    thanks_text: Mapped[str | None] = mapped_column(String)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
