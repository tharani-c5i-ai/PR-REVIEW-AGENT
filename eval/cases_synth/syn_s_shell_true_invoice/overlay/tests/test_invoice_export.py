from app.infra import invoice_export


def test_pack_invoice_is_exposed():
    assert callable(invoice_export.pack_invoice)
