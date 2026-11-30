from app.infra import shipment_export


def test_pack_shipment_is_exposed():
    assert callable(shipment_export.pack_shipment)
