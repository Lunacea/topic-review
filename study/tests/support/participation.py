"""共有する試験の準備と記録．"""

from __future__ import annotations

from review_study.studies.study1 import service as owner
from review_study.studies.study2 import planning as study2_planning


def _owner_plans(conn, exp: str) -> list[str]:
    return [
        owner.create_owner_plan(
            conn,
            name=f"研究1・{exp}・商品{s['ord'] + 1}",
            material_id=s["material_id"],
            conditions={},
        )
        for s in study2_planning.plan(conn, exp)["slots"]
    ]
