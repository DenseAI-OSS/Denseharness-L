"""Checks that can reject a planned action batch before its first step."""

from .vertical_clearance import check_vertical_clearance


CHECKERS = {"vertical_clearance": check_vertical_clearance}


def run_action_checks(episode, current, segments, checks):
    return {name: CHECKERS[name](episode, current, segments, options) for name, options in checks.items()}
