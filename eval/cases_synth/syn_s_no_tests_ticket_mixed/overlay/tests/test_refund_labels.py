from app.domain.refund_labels import format_refund_label


def test_label_is_normalised():
    assert format_refund_label('  a   b ') == 'A B'
