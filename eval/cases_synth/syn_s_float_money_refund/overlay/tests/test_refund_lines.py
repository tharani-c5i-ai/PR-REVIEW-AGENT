from app.domain.refund_lines import RefundLine


def test_total():
    assert RefundLine('a', 2, 1.5).total() == 3.0
