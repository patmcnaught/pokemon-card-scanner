"""
A stand-in for the parts of pytwain 2.3.0 that scan_server.py uses.

Used by the tests on any OS and by `scan_server.py --simulate`, which lets the
Windows service and the link to Sol be tested without the scanner. It does not
emulate PaperStream: real driver behaviour is only established by the
physical acceptance test.

Options (constructor of FakeSource):
- pages: list of image bytes (JPEG/PNG) delivered in order
- ext_docs: deliver TWEI_DOCUMENTNUMBER (sheet number = (i // 2) + 1)
- ext_side: deliver TWEI_PAGESIDE (top for even i, bottom for odd)
- drop: page indexes the "driver" silently skips
"""

from __future__ import annotations

import io
from types import SimpleNamespace

from PIL import Image

import twain_ext as tx


class CancelAll(Exception):
    pass


class DSTransferCancelled(Exception):
    pass


exceptions = SimpleNamespace(CancelAll=CancelAll, DSTransferCancelled=DSTransferCancelled)

ICAP_PIXELTYPE, ICAP_XRESOLUTION, ICAP_YRESOLUTION = 257, 4376, 4377
CAP_FEEDERENABLED, CAP_DUPLEXENABLED, ICAP_XFERMECH = 4098, 4115, 259
TWTY_UINT16, TWTY_FIX32, TWTY_BOOL, TWPT_RGB, TWSX_NATIVE = 4, 7, 6, 2, 0

_handles: dict[int, bytes] = {}


def dib_to_bm_file(handle) -> bytes:
    return _handles[handle]


def GlobalHandleFree(handle) -> None:
    _handles.pop(handle, None)


class FakeSource:
    def __init__(self, pages, ext_docs=True, ext_side=True, drop=(), duplex_ok=True):
        self.pages = [p for i, p in enumerate(pages) if i not in set(drop)]
        self.index = [i for i in range(len(pages)) if i not in set(drop)]
        self.ext_docs, self.ext_side, self.duplex_ok = ext_docs, ext_side, duplex_ok
        self.caps = {}
        self.pos = 0
        self.state = 4

    # capabilities
    def set_capability(self, cap, ttype, value):
        if cap == CAP_DUPLEXENABLED and not self.duplex_ok:
            raise RuntimeError("duplex not supported")
        self.caps[cap] = value

    def get_capability_current(self, cap):
        return self.caps.get(cap)

    # acquisition
    def _acquire(self, xfer_ready_callback, show_ui=False, modal=False):
        self.pos = 0   # each scan feeds the same stack again
        self.state = 6
        more = 1 if self.pages else 0
        while more:
            try:
                more = xfer_ready_callback()
            except CancelAll:
                break
        self.state = 4

    def get_image_layout(self):
        assert self.state == 6, "layout read outside state 6"
        orig = self.index[self.pos]
        return (0, 0, 2.5, 3.5), orig // 2 + 1, orig + 1, 1

    def _get_native_image(self):
        assert self.state == 6
        data = self.pages[self.pos]
        bmp = io.BytesIO()
        Image.open(io.BytesIO(data)).convert("RGB").save(bmp, format="BMP")
        h = id(data) + self.pos
        _handles[h] = bmp.getvalue()
        self.state = 7
        return SimpleNamespace(value=h)

    def _call(self, dg, dat, msg, buf, expected=()):
        assert self.state == 7, "DAT_EXTIMAGEINFO outside state 7"
        assert dat == tx.DAT_EXTIMAGEINFO
        ext = buf._obj
        orig = self.index[self.pos]
        for i in range(ext.NumInfos):
            info = ext.Info[i]
            value = {tx.TWEI_DOCUMENTNUMBER: (orig // 2 + 1) if self.ext_docs else None,
                     tx.TWEI_PAGENUMBER: orig + 1,
                     tx.TWEI_PAGESIDE: (tx.TWCS_TOP if orig % 2 == 0 else tx.TWCS_BOTTOM) if self.ext_side else None
                     }.get(info.InfoID)
            if value is None:
                info.ReturnCode = tx.TWRC_INFONOTSUPPORTED
            else:
                info.ReturnCode, info.NumItems, info.Item = tx.TWRC_SUCCESS, 1, value
        return 0

    def _end_xfer(self) -> int:
        assert self.state == 7
        self.pos += 1
        remaining = len(self.pages) - self.pos
        self.state = 6 if remaining else 5
        return remaining

    def close(self):
        pass


class FakeSourceManager:
    def __init__(self, source: FakeSource, name="FUJITSU fi-7160 (simulated)"):
        self._source, self.source_list = source, [name]

    def open_source(self, name=None):
        return self._source

    def close(self):
        pass


def install(source: FakeSource):
    """Return a module-like object that scan_server can use as `twain`."""
    mod = SimpleNamespace(**{k: v for k, v in globals().items() if k.isupper()})
    mod.exceptions = exceptions
    mod.dib_to_bm_file = dib_to_bm_file
    mod.GlobalHandleFree = GlobalHandleFree
    mod.SourceManager = lambda parent=None: FakeSourceManager(source)
    return mod


def simple_pages(n_cards: int) -> list[bytes]:
    """Plain synthetic front/back images (no numpy needed on Windows)."""
    out = []
    for i in range(n_cards):
        for face in ("front", "back"):
            colour = (30, 60, 170) if face == "back" else ((i * 53) % 255, (i * 97) % 255, (i * 31) % 255)
            img = Image.new("RGB", (750, 1050), colour)
            img.paste((240, 240, 240) if face == "front" else (230, 40, 40), (300, 400, 450, 550))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=90)
            out.append(buf.getvalue())
    return out
