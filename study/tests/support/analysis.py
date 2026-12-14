"""共有する試験の準備と記録．"""

from __future__ import annotations


def _frame(
    fid,
    buyer,
    phase,
    method,
    kind,
    status,
    owner="",
    seconds=None,
    request="",
    start="",
    order="",
    task="completed",
):
    return {
        "frame_id": fid,
        "buyer": buyer,
        "seq": 0,
        "phase": phase,
        "condition": method,
        "need_kind": kind,
        "status": status,
        "owner": owner,
        "seconds": seconds,
        "request_id": request,
        "start": start,
        "study_order": order,
        "task_status": task,
        "product": "",
    }
