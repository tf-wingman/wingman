"""Real coding-tool turns exchange immutable files across isolated node workspace views."""

import os

import pytest
from native_fleet import NativeFleet
from support.native_review import exercise_review

pytestmark = pytest.mark.skipif(
    any(
        os.environ.get(key) != "1"
        for key in (
            "WINGMAN_TEST_OPENCODE",
            "WINGMAN_TEST_LLM",
            "WINGMAN_TEST_NAMESPACES",
        )
    ),
    reason="Enable installed coding tool, real model turns and Linux node namespaces",
)


def test_two_real_nodes_complete_two_fix_rounds_with_immutable_submissions(database, tmp_path):
    fleet = NativeFleet(tmp_path, database)
    try:
        fleet.start()
        exercise_review(fleet, database, tmp_path)
    finally:
        fleet.close()
