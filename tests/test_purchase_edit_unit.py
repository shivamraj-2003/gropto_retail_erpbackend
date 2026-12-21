"""Changing a recorded purchase takes back exactly what the old lines had put into stock."""

import asyncio
import uuid
from types import SimpleNamespace

from app.services.purchases import _take_back


class FakeDB:
    async def delete(self, obj):
        pass

    async def flush(self):
        pass


def line(product, warehouse=None, quantity=10, free=0, reject=0):
    return SimpleNamespace(product_id=product, warehouse_id=warehouse, quantity=quantity, free_qty=free, reject_qty=reject, hl_qty=0, batch_no=None)


def test_take_back_reverses_store_and_warehouse_stock():
    product, warehouse = uuid.uuid4(), uuid.uuid4()
    purchase = SimpleNamespace(store_id=uuid.uuid4(), items=[line(product, free=2, reject=1), line(product, quantity=3), line(product, warehouse, quantity=4)])

    store, wh = asyncio.run(_take_back(FakeDB(), purchase))

    assert store == {product: -14.0}
    assert wh == {(product, warehouse): -4.0}
