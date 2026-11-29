"""New stores and warehouses take the Gropto location code format."""
import pytest
from pydantic import ValidationError

from app.schemas.schemas_phase2 import StoreCreateIn, WarehouseCreateIn


def test_location_codes_in_the_format_are_accepted():
    for code in ("GROS5101", "GROF6101", "GROD8101", "GROH9101"):
        assert StoreCreateIn(code=code, name="x").code == code
    assert WarehouseCreateIn(code="GROW7101", name="x").code == "GROW7101"


@pytest.mark.parametrize("code", ["ST001", "GROS7101", "GROW7101", "GROS510", "GROS51011", "gros5101"])
def test_other_store_codes_are_refused(code):
    with pytest.raises(ValidationError):
        StoreCreateIn(code=code, name="x")


@pytest.mark.parametrize("code", ["TESTWH", "GROS5101", "GROW5101"])
def test_other_warehouse_codes_are_refused(code):
    with pytest.raises(ValidationError):
        WarehouseCreateIn(code=code, name="x")
