from app.domain.shipment_labels import format_shipment_label


def test_label_is_normalised():
    assert format_shipment_label('  a   b ') == 'A B'
