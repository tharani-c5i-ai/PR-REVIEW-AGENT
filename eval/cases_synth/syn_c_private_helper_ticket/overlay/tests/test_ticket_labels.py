from app.domain.ticket_labels import format_ticket_label


def test_label_is_normalised():
    assert format_ticket_label('  a   b ') == 'A B'
