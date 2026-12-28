"""
Per-page driver metadata for pytwain 2.3.0 (Windows, PaperStream IP).

pytwain has no public call for TWAIN extended image info, and its
xfer_image_natively() ends the transfer straight away, so the state-7 window in
which DAT_EXTIMAGEINFO is valid has passed. transfer_page() therefore repeats
its two steps (_get_native_image, _end_xfer) with a DAT_EXTIMAGEINFO/MSG_GET in
between. These use pytwain private methods: requirements.txt pins
pytwain==2.3.0.

What is read for each page:
- DAT_IMAGELAYOUT DocumentNumber/PageNumber (state 6, public pytwain call),
- TWEI_DOCUMENTNUMBER, TWEI_PAGENUMBER, TWEI_PAGESIDE (state 7),
whichever the driver supports. Unsupported items come back as None.

NOT YET RUN on the fi-7160: whether PaperStream fills these is exactly what
diagnose.py and the acceptance test record (WINDOWS_HANDOFF.md).
"""

from __future__ import annotations

import ctypes as ct
from dataclasses import dataclass
from typing import Optional

TWEI_DOCUMENTNUMBER = 4666
TWEI_PAGENUMBER = 4667
TWEI_PAGESIDE = 4677
ICAP_EXTIMAGEINFO = 4399
DG_IMAGE = 2
DAT_EXTIMAGEINFO = 267
MSG_GET = 1
TWRC_SUCCESS = 0
TWRC_INFONOTSUPPORTED = 8
TWRC_DATANOTAVAILABLE = 9
TWTY_BOOL = 6
TWCS_TOP, TWCS_BOTTOM = 1, 2

REQUESTED = (TWEI_DOCUMENTNUMBER, TWEI_PAGENUMBER, TWEI_PAGESIDE)


class TW_INFO(ct.Structure):
    _pack_ = 2
    _fields_ = [
        ("InfoID", ct.c_uint16),
        ("ItemType", ct.c_uint16),
        ("NumItems", ct.c_uint16),
        ("ReturnCode", ct.c_uint16),
        ("Item", ct.c_size_t),       # TW_UINTPTR: value itself for single small items
    ]


def _ext_struct(n: int):
    class TW_EXTIMAGEINFO(ct.Structure):
        _pack_ = 2
        _fields_ = [("NumInfos", ct.c_uint32), ("Info", TW_INFO * n)]
    return TW_EXTIMAGEINFO


@dataclass
class PageMeta:
    layout_document: Optional[int] = None
    layout_page: Optional[int] = None
    ext_document: Optional[int] = None
    ext_page: Optional[int] = None
    side: Optional[str] = None          # "top" | "bottom"
    ext_error: Optional[str] = None


def enable_ext_image_info(source) -> bool:
    """Ask the driver to provide extended image info (state 4). Returns success."""
    try:
        source.set_capability(ICAP_EXTIMAGEINFO, TWTY_BOOL, True)
        return True
    except Exception:
        return False


def read_ext_image_info(source) -> dict:
    """DAT_EXTIMAGEINFO / MSG_GET. Must be called in state 7 (after the native transfer)."""
    Ext = _ext_struct(len(REQUESTED))
    ext = Ext()
    ext.NumInfos = len(REQUESTED)
    for i, info_id in enumerate(REQUESTED):
        ext.Info[i].InfoID = info_id
    source._call(DG_IMAGE, DAT_EXTIMAGEINFO, MSG_GET, ct.byref(ext), (TWRC_SUCCESS,))
    out = {}
    for i in range(len(REQUESTED)):
        info = ext.Info[i]
        if info.ReturnCode == TWRC_SUCCESS and info.NumItems == 1:
            out[info.InfoID] = int(info.Item & 0xFFFFFFFF)
    return out


def transfer_page(source, want_ext: bool):
    """
    One native transfer with metadata.

    Returns (dib_handle_value or None if cancelled, pending_count, PageMeta).
    """
    meta = PageMeta()
    try:  # state 6: describes the image about to be transferred
        _frame, doc, page, _frame_no = source.get_image_layout()
        meta.layout_document, meta.layout_page = int(doc), int(page)
    except Exception:
        pass
    handle = source._get_native_image()          # -> state 7 (or None on cancel)
    if handle and want_ext:
        try:
            info = read_ext_image_info(source)
            meta.ext_document = info.get(TWEI_DOCUMENTNUMBER)
            meta.ext_page = info.get(TWEI_PAGENUMBER)
            side = info.get(TWEI_PAGESIDE)
            meta.side = {TWCS_TOP: "top", TWCS_BOTTOM: "bottom"}.get(side)
        except Exception as e:
            meta.ext_error = f"{type(e).__name__}: {e}"
    pending = source._end_xfer()                  # always end the transfer
    return (handle.value if handle else None), pending, meta
