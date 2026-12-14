"""モデルに出させる形と，その検証.

**要素を記録の単位にする。**質問項目は「回答に必要な要素」に分解し，判定は
要素ごとに行う。項目全体の状態は，要素の状態から導く。モデルに項目全体の
可否を答えさせない。

以前は項目全体の状態をモデルに答えさせ，要素の充足は参考にしていた。その
ため，要素が欠けていても，資料が食い違っていても「全部回答できる」になる
経路が残っていた。モデルの主張と，こちらで数えた充足が食い違ったとき，
どちらを採るかが決まっていなかったのが原因である。導出にすれば，この
食い違い自体が起こらない。

要素には安定した符号（e1, e2, …）を付け，モデルにはその符号を返させる。
以前は要素名の部分一致で対応づけていたが，「音」が「静音モード」に先に
当たるなど，取り違えが起きた。

出力の形をスキーマで指定しても，中身が妥当だとは限らない。件数・文字数・
根拠の実在は，受け取った側で必ず確かめる。推論のときに渡すスキーマからは
件数や文字数の上限を外す。文法が複雑になりすぎると生成が途中で崩れる。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = "2"

AttributeType = Literal["search", "experience"]

EvidenceType = Literal["instance", "conditional", "general"]
"""その要素に答えるために，どんな根拠が要るか.

- `instance`    一例の報告で足りる（例：「取り付けられたか」）
- `conditional` どの条件での話かが分かる報告が要る（例：「この床材での動作音」）
- `general`     ひとつの報告では足りず，傾向が要る（例：「一般に何時間持つか」）

この区別がないと，一人が何かを書いただけで「答えが得られた」ことになる。
"""

EVIDENCE_TYPE_LABELS_JA = {
    "instance": "一例でよい",
    "conditional": "どの条件での話かが分かること",
    "general": "複数の報告による傾向",
}

ElementState = Literal[
    "supported", "conditional", "contradicted", "absent", "unverified"
]
"""要素ごとの状態.

- `supported`     必要な根拠がある
- `conditional`   根拠はあるが，質問の条件に合うか決められない
- `contradicted`  食い違う根拠がある
- `absent`        この資料のなかに根拠がない
- `unverified`    確かめ切れていない（処理の失敗など）
"""

ELEMENT_STATE_LABELS_JA = {
    "supported": "根拠がある",
    "conditional": "条件が合うか分からない",
    "contradicted": "食い違う記述がある",
    "absent": "この資料にはない",
    "unverified": "確かめられていない",
}


class GeneratedElement(BaseModel):
    text: str = Field(description="回答に必要な一つの要素")
    evidence: EvidenceType = Field(
        description="instance=一例でよい, conditional=条件が分かる報告が要る, general=傾向が要る"
    )

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if not 2 <= len(v) <= 60:
            raise ValueError("要素は2〜60文字にする")
        return v


class GeneratedItem(BaseModel):
    text: str = Field(description="確かめたい一つのことを表す質問文")
    required_elements: list[GeneratedElement] = Field(description="回答に必要な要素")
    attribute_type: AttributeType = Field(
        description="search=仕様や商品説明で確かめられる, experience=使ってみないと分からない"
    )
    rationale: str = Field(default="", description="なぜこの質問が要るかの短い理由")

    @field_validator("text")
    @classmethod
    def _text_len(cls, v: str) -> str:
        v = v.strip()
        if not 6 <= len(v) <= 120:
            raise ValueError("質問文は6〜120文字にする")
        return v

    @field_validator("required_elements")
    @classmethod
    def _elements(cls, v: list[GeneratedElement]) -> list[GeneratedElement]:
        if not 1 <= len(v) <= 4:
            raise ValueError("回答に必要な要素は1〜4個にする")
        texts = [e.text for e in v]
        if len(set(texts)) != len(texts):
            raise ValueError("要素が重複している")
        return v


class GeneratedAspect(BaseModel):
    name: str
    description: str = ""
    items: list[GeneratedItem]

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not 2 <= len(v) <= 30:
            raise ValueError("側面の名前は2〜30文字にする")
        return v

    @field_validator("items")
    @classmethod
    def _items(cls, v: list[GeneratedItem]) -> list[GeneratedItem]:
        if not 1 <= len(v) <= 6:
            raise ValueError("側面ごとの質問項目は1〜6個にする")
        return v


class ItemGeneration(BaseModel):
    aspects: list[GeneratedAspect]

    @field_validator("aspects")
    @classmethod
    def _aspects(cls, v: list[GeneratedAspect]) -> list[GeneratedAspect]:
        if not 1 <= len(v) <= 12:
            raise ValueError("側面は1〜12個にする")
        names = [a.name for a in v]
        if len(set(names)) != len(names):
            raise ValueError("側面の名前が重複している")
        return v

    def item_count(self) -> int:
        return sum(len(a.items) for a in self.aspects)


class ElementEvidence(BaseModel):
    span: str = Field(description="資料に示された区間の符号")
    condition: str = Field(
        default="", description="その記述が成り立つ条件（書かれていれば）"
    )


class ElementJudgement(BaseModel):
    key: str = Field(description="要素の符号（e1, e2, …）")
    state: ElementState
    evidence: list[ElementEvidence] = Field(default_factory=list)
    note: str = Field(default="", description="80文字以内")

    @field_validator("note")
    @classmethod
    def _note(cls, v: str) -> str:
        return v.strip()[:80]


class Assessment(BaseModel):
    """要素ごとの判定。項目全体の状態はここに含めない（こちらで導く）."""

    elements: list[ElementJudgement]
    conflicts: list[str] = Field(default_factory=list)

    @field_validator("elements")
    @classmethod
    def _elements(cls, v: list[ElementJudgement]) -> list[ElementJudgement]:
        if not v:
            raise ValueError("要素ごとの判定が要る")
        return v


class NormalizedQuestion(BaseModel):
    question: str
    ambiguous: bool = False
    note: str = ""

    @field_validator("question")
    @classmethod
    def _question(cls, v: str) -> str:
        v = v.strip()
        if not 6 <= len(v) <= 120:
            raise ValueError("整えた質問文は6〜120文字にする")
        return v


Sentiment = Literal["positive", "negative", "mixed"]
SENTIMENT_LABELS_JA = {
    "positive": "おおむね好評",
    "negative": "不満が多い",
    "mixed": "意見が分かれる",
}


class DigestFeature(BaseModel):
    name: str = Field(description="購入を検討する人が気にする観点．10文字以内の名詞句")
    sentiment: Sentiment = Field(
        description="positive=おおむね良い, negative=おおむね悪い, mixed=意見が分かれる"
    )
    summary: str = Field(description="その観点についてのレビューの傾向．1〜2文")
    evidence: list[str] = Field(description="根拠の文の符号（S1 など）")

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not 2 <= len(v) <= 14:
            raise ValueError("特徴の名前は2〜14文字にする")
        return v

    @field_validator("summary")
    @classmethod
    def _summary(cls, v: str) -> str:
        v = v.strip()
        if not 6 <= len(v) <= 160:
            raise ValueError("特徴の説明は6〜160文字にする")
        return v


class ReviewDigest(BaseModel):
    """レビューの要約と特徴．ECサイトの「お客様のご意見」にあたる."""

    summary: str = Field(description="レビュー全体の要約．2〜4文")
    features: list[DigestFeature]

    @field_validator("summary")
    @classmethod
    def _summary(cls, v: str) -> str:
        v = v.strip()
        if not 20 <= len(v) <= 320:
            raise ValueError("要約は20〜320文字にする")
        return v

    @field_validator("features")
    @classmethod
    def _features(cls, v: list[DigestFeature]) -> list[DigestFeature]:
        if not 2 <= len(v) <= 8:
            raise ValueError("特徴は2〜8個にする")
        names = [f.name for f in v]
        if len(set(names)) != len(names):
            raise ValueError("特徴の名前が重複している")
        return v


_STRIP_KEYS = {
    "minItems",
    "maxItems",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "pattern",
    "format",
    "examples",
    "default",
}


def _inline(node: Any, defs: dict[str, Any], depth: int = 0) -> Any:
    if depth > 12:
        return {"type": "object"}
    if isinstance(node, dict):
        if "$ref" in node:
            name = str(node["$ref"]).rsplit("/", 1)[-1]
            return _inline(defs.get(name, {"type": "object"}), defs, depth + 1)
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in _STRIP_KEYS or key == "$defs":
                continue
            out[key] = _inline(value, defs, depth + 1)
        return out
    if isinstance(node, list):
        return [_inline(v, defs, depth + 1) for v in node]
    return node


def inference_schema(model: type[BaseModel]) -> dict[str, Any]:
    """推論時に渡すスキーマ．参照を展開し，件数や文字数の制約を外す."""
    raw = model.model_json_schema()
    defs = raw.get("$defs", {})
    return _inline(raw, defs)
