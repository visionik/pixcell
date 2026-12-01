"""Tests for pixcell.stripes (ScrollStripes policy and kittyops.StripeLayer facade)."""

from __future__ import annotations

import pytest
from PIL import Image as PILImage

from pixcell.probe import Capabilities
from pixcell.stripes import ScrollStripes, stripe_cache_policy
from pixcell.textual import _load_kittyops


def test_stripe_cache_policy_respects_rex_storage_cap() -> None:
    rex = Capabilities(protocol="kitty", terminal="rex", image_budget=8 * 1024 * 1024)
    kitty = Capabilities(protocol="kitty", terminal="kitty", version="0.50.0", image_budget=64 * 1024 * 1024)
    assert stripe_cache_policy(rex) == (0, 0)
    keep, budget = stripe_cache_policy(kitty)
    assert keep == 3 and budget >= 16 * 1024 * 1024


def test_scroll_stripes_pil_image_cache_hit_on_scroll_back() -> None:
    mod = _load_kittyops()
    if mod is None or not hasattr(mod, "StripeLayer"):
        pytest.skip("kittyops with StripeLayer not available")
    caps = Capabilities(protocol="kitty", terminal="kitty", version="0.50.0", image_budget=64 * 1024 * 1024)
    tall = PILImage.new("RGBA", (320, 1024), (24, 32, 48, 255))
    with ScrollStripes((0, 0, 320, 256), stripe_px=128, caps=caps, cell_px=(10, 20)) as stripes:
        apc0, st0 = stripes.present_image(0, tall)
        assert st0.uploaded_stripes == 2
        assert b"\x1b_Ga=p," in apc0

        apc1, st1 = stripes.present_image(256, tall)
        assert st1.uploaded_stripes == 2
        assert b"a=d,d=i," in apc1

        apc2, st2 = stripes.present_image(0, tall)
        assert st2.uploaded_stripes == 0
        assert st2.raw_bytes == 0
        assert len(apc2) > 0


def test_scroll_stripes_lazy_rgb_to_rgba_and_doctor_json() -> None:
    import json
    import os
    import subprocess
    import sys

    mod = _load_kittyops()
    if mod is not None and hasattr(mod, "StripeLayer"):
        caps = Capabilities(protocol="kitty", terminal="ghostty", version="1.4.0", image_budget=64 * 1024 * 1024)
        rgb_tall = PILImage.new("RGB", (320, 1024), (20, 40, 60))
        with ScrollStripes((0, 0, 320, 256), stripe_px=128, caps=caps, cell_px=(10, 20), bpp=4) as stripes:
            _, st0 = stripes.present_image(0, rgb_tall)
            assert st0.uploaded_stripes == 2
            _, st1 = stripes.present_image(0, rgb_tall)
            assert st1.uploaded_stripes == 0 and st1.raw_bytes == 0

    env = dict(os.environ)
    env["TERM_PROGRAM"] = "rex"
    env["REX_SESSION"] = "session:test"
    out = subprocess.check_output([sys.executable, "-m", "pixcell", "doctor", "--json"], env=env, text=True)
    doc = json.loads(out)
    assert doc["ok"] is True
    assert doc["terminal"] == "rex"
    assert doc["stripe_policy"]["keep_screens"] == 0
    assert doc["facts"]["storage_bytes"] == 10_000_000
