from app.infra import ticket_export


def test_pack_ticket_is_exposed():
    assert callable(ticket_export.pack_ticket)
