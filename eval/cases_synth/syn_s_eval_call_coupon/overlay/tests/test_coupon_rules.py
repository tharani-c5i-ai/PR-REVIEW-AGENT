from app.domain import coupon_rules


def test_evaluate_coupon_rule_simple():
    assert coupon_rules.evaluate_coupon_rule('1 + 1') == 2
