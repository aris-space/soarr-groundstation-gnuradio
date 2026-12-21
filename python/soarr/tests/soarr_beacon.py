#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""Files from soarr-beacon (github.com/aris-space/soarr-beacon), the
definition of the SOARR beacon, fetched when a test needs them instead of
copied here, so that the two repositories can't drift apart."""

import functools
import os
import unittest
import urllib.error
import urllib.request

REPOSITORY = "https://raw.githubusercontent.com/aris-space/soarr-beacon"
REF = "dev"


@functools.lru_cache(maxsize=None)
def fetch(path):
    """
    Args:
        path (str): a file in soarr-beacon, e.g. "test-vectors/valid/001.hex".

    Returns:
        bytes: its content.

    Raises:
        unittest.SkipTest: GitHub can't be reached and the test doesn't run
            on CI (the environment variable CI is unset), so it is skipped.
        urllib.error.URLError: GitHub can't be reached on CI, where a test
            must not be skipped silently.
    """
    url = f"{REPOSITORY}/{REF}/{path}"
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        if os.environ.get("CI"):
            raise
        raise unittest.SkipTest(f"soarr-beacon not reachable ({url}): {exc}") from None


def frame(path):
    """
    Args:
        path (str): a test vector, e.g. "valid/001".

    Returns:
        bytes: the frame in test-vectors/<path>.hex, as gr-satellites outputs
            it: after Reed-Solomon decoding and derandomizing, FECF included.
    """
    return bytes.fromhex(fetch(f"test-vectors/{path}.hex").decode("ascii").strip())
