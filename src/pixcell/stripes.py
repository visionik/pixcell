"""Placement-repositioned scroll stripes for tall documents and browser viewports.

Thin Python facade over ``kittyops.StripeLayer`` (C99): slices tall content into
``128 px`` horizontal stripes uploaded once via ``a=t``, repositioned on scroll
via cropped/sub-cell ``a=p`` placements, and cached off-screen in terminal RAM
according to ``terminal-facts`` (``keep_screens = 0`` on 10 MB storage-capped
terminals like Rex; ``keep_screens = 3`` on Kitty/Ghostty).
"""

from __future__ import annotations

from typing import Any, Callable, TYPE_CHECKING

from pixcell.probe import Capabilities
from pixcell.textual import _load_kittyops, capabilities, cell_size

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

LOW_STORAGE_THRESHOLD_BYTES = 16 * 1024 * 1024


def stripe_cache_policy(caps: Capabilities) -> tuple[int, int]:
    """Return ``(keep_screens, hidden_budget_bytes)`` derived from terminal facts."""
    storage = caps.fact("kitty.storage_bytes")
    if isinstance(storage, int) and 0 < storage <= LOW_STORAGE_THRESHOLD_BYTES:
        return 0, 0
    budget = max(4 * 1024 * 1024, caps.image_budget // 4)
    return 3, budget


class ScrollStripes:
    """High-level scrollable viewport backed by ``kittyops.StripeLayer``."""

    def __init__(
        self,
        viewport: tuple[int, int, int, int],
        *,
        stripe_px: int = 128,
        caps: Capabilities | None = None,
        cell_px: tuple[int, int] | None = None,
        base_image_id: int = 1_000_000,
        z_index: int = 0,
        bpp: int = 4,
    ) -> None:
        mod = _load_kittyops()
        if mod is None or not hasattr(mod, "StripeLayer"):
            raise RuntimeError("kittyops with StripeLayer support is required for ScrollStripes")
        self._mod = mod
        self._caps = caps or capabilities()
        self._cell = cell_px or cell_size()
        self._bpp = bpp
        keep_screens, hidden_budget = stripe_cache_policy(self._caps)
        self._encoder = mod.Encoder(zlib_level=3)
        self._kops_caps_cached = self._build_kops_caps()
        self._layer = mod.StripeLayer(
            viewport,
            self._cell,
            stripe_px=stripe_px,
            keep_screens=keep_screens,
            hidden_budget_bytes=hidden_budget,
            base_image_id=base_image_id,
            z_index=z_index,
            bpp=bpp,
        )

    def _build_kops_caps(self) -> Any:
        c = self._caps
        storage = c.fact("kitty.storage_bytes")
        return self._mod.Caps(
            max_escape_bytes=c.chunk_bytes,
            storage_bytes=storage if isinstance(storage, int) and storage > 0 else 0,
            shm=bool(c.fact("kitty.shm") is True),
            temp_file=bool(c.fact("kitty.temp_file") is True),
            transient_images=bool(c.fact("kitty.transient_images") is True),
            tmux_passthrough=bool(c.tmux),
            deletes_before_replace=bool(c.fact("kitty.deletes_before_replace") is True),
            cell_w=self._cell[0],
            cell_h=self._cell[1],
        )

    def _kops_caps(self) -> Any:
        return self._kops_caps_cached

    def invalidate_all(self) -> None:
        self._layer.invalidate_all()

    def invalidate_range(self, doc_y0: int, doc_y1: int) -> None:
        self._layer.invalidate_range(doc_y0, doc_y1)

    def present(
        self,
        scroll_y: int,
        doc_h: int,
        render_stripe: Callable[[int, int, int, int], bytes],
    ) -> tuple[bytes, Any]:
        """Emit Kitty APC bytes for ``scroll_y``; ``render_stripe(idx, doc_y0, w, h) -> raw bytes``."""
        return self._layer.present(self._encoder, scroll_y, doc_h, render_stripe, self._kops_caps_cached)

    def present_image(self, scroll_y: int, image: "PILImage") -> tuple[bytes, Any]:
        """Slice and present a tall PIL image using cached horizontal scroll stripes.

        Mode conversion (e.g. RGB -> RGBA) runs lazily per newly-uploaded stripe
        so cached reposition-only scroll frames do zero full-page image work.
        """
        mode = "RGBA" if self._bpp == 4 else "RGB"
        needs_convert = image.mode != mode

        def _slice(_idx: int, doc_y0: int, w: int, h: int) -> bytes:
            crop = image.crop((0, doc_y0, min(w, image.width), min(doc_y0 + h, image.height)))
            if needs_convert:
                crop = crop.convert(mode)
            if crop.size != (w, h):
                from PIL import Image as Pillow

                padded = Pillow.new(mode, (w, h))
                padded.paste(crop, (0, 0))
                crop = padded
            return crop.tobytes()

        return self.present(scroll_y, image.height, _slice)

    def clear(self) -> bytes:
        return self._layer.clear(self._encoder, self._kops_caps_cached)

    def close(self) -> None:
        self._layer.close()
        self._encoder.close()

    def __enter__(self) -> "ScrollStripes":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
