from app.domain import ticket_rules


def test_evaluate_ticket_rule_simple():
    assert ticket_rules.evaluate_ticket_rule('1 + 1') == 2
