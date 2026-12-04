# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Shared fixtures."""

import os
from collections.abc import Iterator

import pytest

from paperkit import trace


@pytest.fixture(autouse=True)
def _verbose_does_not_leak() -> Iterator[None]:
    # `-v` switches tracing on through the environment, so that it reaches
    # workers and containers; a test that passes -v must not switch it on
    # for the tests after it.
    os.environ.pop(trace.VERBOSE_VAR, None)
    yield
    os.environ.pop(trace.VERBOSE_VAR, None)
