"""Timeout probe: runs past the sandbox's time limit, so FORGE must kill the container."""

import time


def test_sleeps_past_the_limit():
    time.sleep(600)
