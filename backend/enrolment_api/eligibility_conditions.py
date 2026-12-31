"""Versioned eligibility display conditions; legacy publications remain readable."""

from datetime import date
from decimal import Decimal, InvalidOperation


def rules_of(condition):
    if "rules" in condition:
        return condition.get("mode"), condition.get("rules", [])
    return "any", [
        {"field": condition.get("field"), "operator": "is", "value": value}
        for value in condition.get("values", [])
    ]


def matches(condition, answer):
    mode, rules = rules_of(condition)
    if not rules:
        return False

    def one(rule):
        actual = answer(rule["field"])
        actual = "Yes" if actual is True else "No" if actual is False else actual
        if actual is None or actual == "":
            return False
        operator = rule["operator"]
        if operator == "is_one_of":
            return str(actual) in rule["values"]
        expected = rule["value"]
        if not expected:
            return False
        if operator == "is":
            return str(actual) == expected
        if operator == "is_not":
            return str(actual) != expected
        try:
            if isinstance(actual, date):
                left, right = actual, date.fromisoformat(expected)
            elif isinstance(actual, str) and len(actual) == 10 and actual[4] == "-":
                left, right = date.fromisoformat(actual), date.fromisoformat(expected)
            else:
                left, right = Decimal(str(actual)), Decimal(expected)
            return left > right if operator == "greater_than" else left < right
        except (ValueError, TypeError, InvalidOperation):
            return False

    return all(map(one, rules)) if mode == "all" else any(map(one, rules))
