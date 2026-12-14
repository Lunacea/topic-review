"""予備調査の記録と商品ページ.

流れ（修士論文8.3.2）：
1. 調査参加者は，招待コードで始め，2商品の商品ページを1つずつ自由に見て，購入を判断するために知りたいことを，
   思いついた順に1件ずつ書く．書いた後に，そのとき見ていたレビュー要素があれば選ぶ（任意）．
   レビュー要素の印は，選ぶ画面でだけ示す．書く前の商品ページには印を付けず，既存のレビューシステムと同じに見せる．
2. 筆者は，書き出された知りたいことごとに聞き取りを行い，表14の4つの点と採否・理由を記録する．

機能(2)（質問の候補の生成）は使わない．言語モデルには何も送らない．
"""

from __future__ import annotations

import random
import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, invitation_code, random_id
from review_study.materials.targets import mentions_of
from review_study.studies.study2.design import spec_rows

MAX_NEED_CHARS = 300

INFLUENCE = {"stop": "購入をやめる", "hesitate": "迷う", "none": "影響しない"}
WRITTEN = {
    "info": "商品情報に書かれている",
    "review": "レビューや既存の商品Q&Aに書かれている",
    "insufficient": "関連する記述はあるが足りない",
    "absent": "関連する記述がない",
}
EXPERIENCE = {
    "needed": "使用経験が必要",
    "seller": "販売事業者の回答や商品情報で答えられる",
    "unknown": "判断できない",
}
RUBRIC = {
    "1": "回答に含まれるべき情報と，それが当てはまる条件を具体的に書ける",
    "0": "書けない",
}
ADOPTED = {"yes": "採用する", "no": "採用しない"}
CHECK_FIELDS = (
    "what",
    "conditions",
    "influence",
    "usual",
    "written",
    "experience",
    "rubric",
    "rubric_ok",
    "adopted",
    "reason",
)


def _code_hash(code: str) -> str:
    return checksum(f"prestudy-invite:{code.strip()}")


# ---- 研究者：調査と招待 -------------------------------------------------------


def create(conn: sqlite3.Connection, name: str, material_ids: list[str]) -> str:
    """2商品の予備調査を作る．商品の順は material_ids の順（0，1）."""
    name = name.strip()
    if not name:
        raise TrialError("調査の名前を入れる")
    if len(material_ids) != 2 or material_ids[0] == material_ids[1]:
        raise TrialError("異なる2商品を選ぶ")
    for material_id in material_ids:
        if (
            conn.execute(
                "SELECT 1 FROM document WHERE material_id = ? AND kind = 'review' AND scope = ''",
                (material_id,),
            ).fetchone()
            is None
        ):
            raise TrialError(f"レビューのある商品ではない：{material_id}")
    prestudy_id = random_id("pre")
    with db.transaction(conn):
        db.insert(
            conn,
            "prestudy",
            {"id": prestudy_id, "name": name, "created_at": db.now()},
        )
        for ord_, material_id in enumerate(material_ids):
            db.insert(
                conn,
                "prestudy_product",
                {"prestudy_id": prestudy_id, "ord": ord_, "material_id": material_id},
            )
    return prestudy_id


def get(conn: sqlite3.Connection, prestudy_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM prestudy WHERE id = ?", (prestudy_id,)).fetchone()
    if row is None:
        raise TrialError("予備調査が見つからない")
    products = [
        {
            "ord": r["ord"],
            "material_id": r["material_id"],
            "name": r["name"],
            "mentions": r["mentions"],
        }
        for r in conn.execute(
            "SELECT p.ord, p.material_id, m.name, "
            "(SELECT COUNT(*) FROM mention x WHERE x.material_id = p.material_id) AS mentions "
            "FROM prestudy_product p JOIN material m ON m.id = p.material_id "
            "WHERE p.prestudy_id = ? ORDER BY p.ord",
            (prestudy_id,),
        )
    ]
    return {**dict(row), "products": products}


def all_prestudies(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out = []
    for row in conn.execute("SELECT id FROM prestudy ORDER BY created_at"):
        item = get(conn, row["id"])
        item["invites"] = conn.execute(
            "SELECT COUNT(*) FROM prestudy_invite WHERE prestudy_id = ?", (row["id"],)
        ).fetchone()[0]
        item["sessions"] = conn.execute(
            "SELECT COUNT(*) FROM prestudy_session WHERE prestudy_id = ?", (row["id"],)
        ).fetchone()[0]
        out.append(item)
    return out


def create_invites(
    conn: sqlite3.Connection, prestudy_id: str, count: int, label: str = ""
) -> list[dict[str, Any]]:
    """招待を作る．2件ごとのまとまりで，最初に見る商品が0と1に1件ずつになるようにする（中の順は無作為）."""
    get(conn, prestudy_id)
    if not 1 <= count <= 100:
        raise TrialError("招待の数は1〜100にする")
    out = []
    with db.transaction(conn):
        rows = conn.execute(
            "SELECT first_ord FROM prestudy_invite WHERE prestudy_id = ? ORDER BY rowid",
            (prestudy_id,),
        ).fetchall()
        previous = [r["first_ord"] for r in rows]
        for _ in range(count):
            if len(previous) % 2 == 0:
                first = random.randint(0, 1)
            else:
                first = 1 - previous[-1]
            previous.append(first)
            code = invitation_code()
            db.insert(
                conn,
                "prestudy_invite",
                {
                    "id": random_id("pinv"),
                    "code_hash": _code_hash(code),
                    "prestudy_id": prestudy_id,
                    "first_ord": first,
                    "label": label.strip(),
                    "created_at": db.now(),
                },
            )
            out.append({"code": code, "first_ord": first})
    return out


# ---- 調査参加者：セッション ---------------------------------------------------


def start(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    """招待コードでセッションを始める．同じコードで入り直した場合は，終わる前なら続きから始める."""
    invite = conn.execute(
        "SELECT * FROM prestudy_invite WHERE code_hash = ?", (_code_hash(code),)
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが正しくありません．もう一度入力してください．")
    with db.transaction(conn):
        session = conn.execute(
            "SELECT * FROM prestudy_session WHERE invite_id = ?", (invite["id"],)
        ).fetchone()
        if session is None:
            session_id = random_id("pses")
            db.insert(
                conn,
                "prestudy_session",
                {
                    "id": session_id,
                    "invite_id": invite["id"],
                    "prestudy_id": invite["prestudy_id"],
                    "first_ord": invite["first_ord"],
                    "step": 0,
                    "started_at": db.now(),
                },
            )
        elif session["ended_at"]:
            raise TrialError("この招待コードの調査は終わっています．")
        else:
            session_id = session["id"]
    return get_session(conn, session_id)


def get_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM prestudy_session WHERE id = ?", (session_id,)
    ).fetchone()
    if row is None:
        raise TrialError("セッションが見つかりません．招待コードで始めてください．")
    return row


def started(conn: sqlite3.Connection, session_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM prestudy_event WHERE session_id = ? AND kind = 'start'",
            (session_id,),
        ).fetchone()
        is not None
    )


def current_path(conn: sqlite3.Connection, session: sqlite3.Row) -> str:
    """いるべき画面."""
    if session["ended_at"]:
        return "/s/done"
    if not started(conn, session["id"]):
        return "/s/intro"
    return "/s/page"


def event(
    conn: sqlite3.Connection,
    session_id: str,
    kind: str,
    *,
    step: int | None = None,
    need_id: str = "",
    value: str = "",
) -> None:
    db.insert(
        conn,
        "prestudy_event",
        {
            "id": random_id("pev"),
            "session_id": session_id,
            "kind": kind,
            "step": step,
            "need_id": need_id,
            "value": value,
            "created_at": db.now(),
        },
    )


def begin(conn: sqlite3.Connection, session: sqlite3.Row) -> None:
    with db.transaction(conn):
        if not started(conn, session["id"]):
            event(conn, session["id"], "start", step=0)


def material_for(conn: sqlite3.Connection, session: sqlite3.Row, step: int) -> str:
    ord_ = (session["first_ord"] + step) % 2
    row = conn.execute(
        "SELECT material_id FROM prestudy_product WHERE prestudy_id = ? AND ord = ?",
        (session["prestudy_id"], ord_),
    ).fetchone()
    if row is None:
        raise TrialError("調査の商品が見つからない")
    return row["material_id"]


def _require_open(session: sqlite3.Row) -> None:
    if session["ended_at"]:
        raise TrialError("この調査は終わっています．")


def add_need(conn: sqlite3.Connection, session: sqlite3.Row, text: str) -> str:
    _require_open(session)
    text = " ".join(text.split())
    if not text:
        raise TrialError("知りたいことを書いてください．")
    if len(text) > MAX_NEED_CHARS:
        raise TrialError(f"{MAX_NEED_CHARS}文字以内で書いてください．")
    step = session["step"]
    need_id = random_id("pned")
    with db.transaction(conn):
        ord_ = (
            conn.execute(
                "SELECT COUNT(*) FROM prestudy_need WHERE session_id = ? AND step = ?",
                (session["id"], step),
            ).fetchone()[0]
            + 1
        )
        db.insert(
            conn,
            "prestudy_need",
            {
                "id": need_id,
                "session_id": session["id"],
                "material_id": material_for(conn, session, step),
                "step": step,
                "ord": ord_,
                "text": text,
                "mention_id": None,
                "removed_at": None,
                "created_at": db.now(),
            },
        )
        event(conn, session["id"], "add", step=step, need_id=need_id)
    return need_id


def _own_need(
    conn: sqlite3.Connection, session: sqlite3.Row, need_id: str
) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM prestudy_need WHERE id = ? AND session_id = ? AND removed_at IS NULL",
        (need_id, session["id"]),
    ).fetchone()
    if row is None or row["step"] != session["step"]:
        raise TrialError("この商品で書いた知りたいことではありません．")
    return row


def remove_need(conn: sqlite3.Connection, session: sqlite3.Row, need_id: str) -> None:
    _require_open(session)
    with db.transaction(conn):
        _own_need(conn, session, need_id)
        conn.execute(
            "UPDATE prestudy_need SET removed_at = ? WHERE id = ?", (db.now(), need_id)
        )
        event(conn, session["id"], "remove", step=session["step"], need_id=need_id)


def pick(
    conn: sqlite3.Connection, session: sqlite3.Row, need_id: str, mention_id: str
) -> None:
    """書いたときに見ていたレビュー要素を選ぶ．空なら選択を外す."""
    _require_open(session)
    with db.transaction(conn):
        need = _own_need(conn, session, need_id)
        if mention_id:
            ok = conn.execute(
                "SELECT 1 FROM mention WHERE id = ? AND material_id = ?",
                (mention_id, need["material_id"]),
            ).fetchone()
            if ok is None:
                raise TrialError("この商品のレビューの部分ではありません．")
        conn.execute(
            "UPDATE prestudy_need SET mention_id = ? WHERE id = ?",
            (mention_id or None, need_id),
        )
        event(
            conn,
            session["id"],
            "pick",
            step=session["step"],
            need_id=need_id,
            value=mention_id,
        )


def advance(conn: sqlite3.Connection, session: sqlite3.Row) -> None:
    """次の商品へ進む．2つ目の商品の後は調査を終える."""
    _require_open(session)
    with db.transaction(conn):
        if session["step"] == 0:
            conn.execute(
                "UPDATE prestudy_session SET step = 1 WHERE id = ?", (session["id"],)
            )
            event(conn, session["id"], "next", step=0)
        else:
            conn.execute(
                "UPDATE prestudy_session SET ended_at = ? WHERE id = ?",
                (db.now(), session["id"]),
            )
            event(conn, session["id"], "end", step=1)


# ---- 商品ページ ---------------------------------------------------------------


def page(conn: sqlite3.Connection, material_id: str) -> dict[str, Any]:
    """商品ページの内容．素材の表は書き換えられないため，調査の間は同じ内容になる."""
    material = conn.execute(
        "SELECT * FROM material WHERE id = ?", (material_id,)
    ).fetchone()
    if material is None:
        raise TrialError("商品が見つからない")
    reviews = [
        dict(r)
        for r in conn.execute(
            "SELECT id, rating, posted_at, text FROM document "
            "WHERE material_id = ? AND kind = 'review' AND scope = '' ORDER BY ord",
            (material_id,),
        )
    ]
    ratings = [r["rating"] for r in reviews if r["rating"]]
    return {
        "material": dict(material),
        "spec_rows": spec_rows(material["spec_text"]),
        "description_paragraphs": [
            p.strip() for p in material["description"].split("\n") if p.strip()
        ],
        "reviews": reviews,
        "rating_average": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "rating_count": len(ratings),
    }


def review_pieces(
    conn: sqlite3.Connection, material_id: str, reviews: list[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    """レビューごとの本文の区切り．レビュー要素の対象の範囲を mention_id 付きの部分にする."""
    by_doc: dict[str, list[tuple[int, int, str]]] = {}
    for m in mentions_of(conn, material_id):
        for r in m["targets"]:
            by_doc.setdefault(m["document_id"], []).append(
                (r["start"], r["end"], m["id"])
            )
    out = {}
    for review in reviews:
        text = review["text"]
        owner: list[str] = [""] * len(text)
        for start, end, mention_id in sorted(by_doc.get(review["id"], [])):
            for i in range(start, min(end, len(text))):
                if not owner[i]:
                    owner[i] = mention_id
        pieces: list[dict[str, Any]] = []
        begin_ = 0
        for i in range(1, len(text) + 1):
            if i == len(text) or owner[i] != owner[begin_]:
                pieces.append({"text": text[begin_:i], "mention_id": owner[begin_]})
                begin_ = i
        out[review["id"]] = pieces
    return out


def mention_quotes(conn: sqlite3.Connection, material_id: str) -> dict[str, str]:
    return {
        m["id"]: "…".join(r["text"] for r in m["targets"])
        for m in mentions_of(conn, material_id)
    }


def needs(
    conn: sqlite3.Connection, session_id: str, step: int | None = None
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM prestudy_need WHERE session_id = ? AND removed_at IS NULL"
    params: list[Any] = [session_id]
    if step is not None:
        sql += " AND step = ?"
        params.append(step)
    rows = [dict(r) for r in conn.execute(sql + " ORDER BY step, ord", params)]
    quotes: dict[str, dict[str, str]] = {}
    for row in rows:
        if row["material_id"] not in quotes:
            quotes[row["material_id"]] = mention_quotes(conn, row["material_id"])
        row["mention_text"] = quotes[row["material_id"]].get(
            row["mention_id"] or "", ""
        )
    return rows


# ---- 研究者：聞き取りと確認 ---------------------------------------------------


def latest_check(conn: sqlite3.Connection, need_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM prestudy_check WHERE need_id = ? ORDER BY rowid DESC LIMIT 1",
        (need_id,),
    ).fetchone()
    return dict(row) if row else None


def save_check(conn: sqlite3.Connection, need_id: str, values: dict[str, str]) -> None:
    """聞き取りと確認を記録する．書き直すたびに行を追加し，経過を残す."""
    if (
        conn.execute("SELECT 1 FROM prestudy_need WHERE id = ?", (need_id,)).fetchone()
        is None
    ):
        raise TrialError("知りたいことが見つからない")
    row: dict[str, Any] = {k: (values.get(k) or "").strip() for k in CHECK_FIELDS}
    for key, allowed in (
        ("influence", INFLUENCE),
        ("written", WRITTEN),
        ("experience", EXPERIENCE),
        ("adopted", ADOPTED),
    ):
        if row[key] and row[key] not in allowed:
            raise TrialError(f"{key} の値が正しくない")
    if row["rubric_ok"] not in ("", "0", "1"):
        raise TrialError("rubric_ok の値が正しくない")
    row["rubric_ok"] = int(row["rubric_ok"]) if row["rubric_ok"] else None
    if row["adopted"] and not row["reason"]:
        raise TrialError("採否を決めたときは理由を書く")
    with db.transaction(conn):
        db.insert(
            conn,
            "prestudy_check",
            {
                "id": random_id("pchk"),
                "need_id": need_id,
                **row,
                "created_at": db.now(),
            },
        )


def meets_conditions(check: dict[str, Any] | None) -> bool:
    """シナリオの候補の4つの条件（修士論文8.3.3）をすべて満たすか."""
    return bool(
        check
        and check["written"] in ("insufficient", "absent")
        and check["experience"] == "needed"
        and check["influence"] in ("stop", "hesitate")
        and check["rubric_ok"] == 1
    )


def need_rows(conn: sqlite3.Connection, prestudy_id: str) -> list[dict[str, Any]]:
    """書き出されたすべての知りたいことと，最後の確認．取り消したものも印を付けて含める."""
    names = {p["material_id"]: p["name"] for p in get(conn, prestudy_id)["products"]}
    quotes: dict[str, dict[str, str]] = {}
    out = []
    for row in conn.execute(
        "SELECT n.*, s.invite_id FROM prestudy_need n "
        "JOIN prestudy_session s ON s.id = n.session_id "
        "WHERE s.prestudy_id = ? ORDER BY s.started_at, n.step, n.ord",
        (prestudy_id,),
    ):
        item = dict(row)
        if item["material_id"] not in quotes:
            quotes[item["material_id"]] = mention_quotes(conn, item["material_id"])
        item["product"] = names.get(item["material_id"], item["material_id"])
        item["mention_text"] = quotes[item["material_id"]].get(
            item["mention_id"] or "", ""
        )
        item["check"] = latest_check(conn, item["id"])
        item["candidate"] = item["removed_at"] is None and meets_conditions(
            item["check"]
        )
        out.append(item)
    return out


def sessions(conn: sqlite3.Connection, prestudy_id: str) -> list[dict[str, Any]]:
    rows = need_rows(conn, prestudy_id)
    out = []
    for s in conn.execute(
        "SELECT s.*, i.label FROM prestudy_session s "
        "JOIN prestudy_invite i ON i.id = s.invite_id "
        "WHERE s.prestudy_id = ? ORDER BY s.started_at",
        (prestudy_id,),
    ):
        mine = [r for r in rows if r["session_id"] == s["id"]]
        out.append({**dict(s), "needs": mine})
    return out


def summary(conn: sqlite3.Connection, prestudy_id: str) -> list[dict[str, Any]]:
    """商品ごとの件数．シナリオの候補は，足りない（insufficient）と記述がない（absent）に分ける."""
    rows = [r for r in need_rows(conn, prestudy_id) if r["removed_at"] is None]
    out = []
    for product in get(conn, prestudy_id)["products"]:
        mine = [r for r in rows if r["material_id"] == product["material_id"]]
        out.append(
            {
                "name": product["name"],
                "needs": len(mine),
                "checked": sum(1 for r in mine if r["check"]),
                "insufficient": sum(
                    1
                    for r in mine
                    if r["candidate"] and r["check"]["written"] == "insufficient"
                ),
                "absent": sum(
                    1
                    for r in mine
                    if r["candidate"] and r["check"]["written"] == "absent"
                ),
                "adopted": sum(
                    1 for r in mine if r["check"] and r["check"]["adopted"] == "yes"
                ),
            }
        )
    return out


CSV_COLUMNS = [
    "need_id",
    "session_id",
    "product",
    "step",
    "ord",
    "text",
    "mention_id",
    "mention_text",
    "removed",
    "what",
    "conditions",
    "influence",
    "usual",
    "written",
    "experience",
    "rubric",
    "rubric_ok",
    "candidate",
    "adopted",
    "reason",
    "checked_at",
]


def csv_rows(conn: sqlite3.Connection, prestudy_id: str) -> list[dict[str, Any]]:
    out = []
    for r in need_rows(conn, prestudy_id):
        check = r["check"] or {}
        out.append(
            {
                "need_id": r["id"],
                "session_id": r["session_id"],
                "product": r["product"],
                "step": r["step"] + 1,
                "ord": r["ord"],
                "text": r["text"],
                "mention_id": r["mention_id"] or "",
                "mention_text": r["mention_text"],
                "removed": 1 if r["removed_at"] else 0,
                **{k: check.get(k, "") for k in CHECK_FIELDS if k != "rubric_ok"},
                "rubric_ok": ""
                if check.get("rubric_ok") is None
                else check["rubric_ok"],
                "candidate": 1 if r["candidate"] else 0,
                "checked_at": check.get("created_at", ""),
            }
        )
    return out
