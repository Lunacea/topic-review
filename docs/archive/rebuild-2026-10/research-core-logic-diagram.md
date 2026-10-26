# 研究の論理と機能の流れ

更新日：2026-10-25

　[コアロジック](research-core-logic.md)の主要な問いを図1に，機能と記録を図2に示す．背景・主張・機能・評価の対応を分け，主要な結果から全体構想の有効性を推論しない．

## 図1：背景から主張と評価まで

```mermaid
%%{init: {"flowchart": {"htmlLabels": true, "wrappingWidth": 420, "nodeSpacing": 28, "rankSpacing": 35, "subGraphTitleMargin": {"top": 10, "bottom": 26}}, "theme": "base", "themeVariables": {"fontSize": "16px"}, "themeCSS": ".block-title { font-size: 22px; font-weight: 700; }"}}%%
flowchart TB
 B["<span class='block-title'>背景</span><br/>購入検討者はレビューから<br/>使用経験の情報を得ている"] --> P["<span class='block-title'>一般的な問題</span><br/>必要な内容が記載されていない<br/>他の人にも同じ経験が生じるか分からない"]
 P --> A["<span class='block-title'>既存情報を確認する段階</span><br/>投票はレビュー全体への評価<br/>言及の集計は投稿済みレビューに依存"]
 A -->|必要な情報が不足する場合に補足へ進む| Q["<span class='block-title'>不足を質問する段階</span><br/>候補が知りたい内容に合うか<br/>質問文を作成する負担がある"]
 A --> R1["<span class='block-title'>研究1の提案</span><br/>同じ原文への回答を使用経験者に直接依頼"]
 R1 --> E1["<span class='block-title'>A1の主評価</span><br/>言及の集計と同じ未使用の報告へ照合<br/>予測誤差と対応できた範囲を比較"]
 Q --> R2["<span class='block-title'>研究2の提案</span><br/>知りたい原文の指定情報を質問生成に利用"]
 R2 --> E2["<span class='block-title'>H2の主検証</span><br/>同じ操作・確認・モデルで<br/>指定情報を使うかだけを比較"]
 R2 --> V["<span class='block-title'>H3・H4の確認</span><br/>自由記述との方式全体の比較<br/>時間と実際の回答内容を評価"]
 E1 -.-> C["<span class='block-title'>補助的な探索</span><br/>表示を使う判断，関心と報告の重なり<br/>統合した規則の有用性の主検証にはしない"]
 E2 -.-> C
```

<a id="figure-1"></a>

図1　背景・課題・提案と主要な検証の対応

　段階をつなぐ矢印は，必要な情報が不足する場合の移行であり，投票の限界が質問文を書く負担の原因であることを示していない．実線は課題・提案・評価の対応，点線は補助的な探索へのデータ利用を示す．

## 図2：共通基盤と比較する処理

```mermaid
%%{init: {"flowchart": {"htmlLabels": true, "wrappingWidth": 420, "nodeSpacing": 28, "rankSpacing": 35, "subGraphTitleMargin": {"top": 10, "bottom": 26}}, "theme": "base", "themeVariables": {"fontSize": "16px"}, "themeCSS": ".block-title { font-size: 22px; font-weight: 700; }"}}%%
flowchart TB
 P["<span class='block-title'>共通基盤</span><br/>商品情報・レビュー・要約・絞り込み<br/>原文ID・固定のトピック一覧・記録の保存"]
 P --> O["<span class='block-title'>使用経験者の回答</span><br/>一致・不一致・未経験等<br/>研究1で情報源として評価"]
 P --> S["<span class='block-title'>購入検討者の原文指定</span><br/>もっと詳しく知りたい記述"]
 S --> G["<span class='block-title'>共通の質問生成</span><br/>同じ商品本文・モデル・指示文・候補数<br/>第二の群で指定情報の利用だけを変更"]
 G --> C["<span class='block-title'>共通の任意確認</span><br/>選択・修正が可能<br/>未確認なら先頭の候補"]
 C --> Q["<span class='block-title'>質問の記録</span><br/>候補・最終質問・未確認・失敗<br/>対象の原文または商品・トピックに対応づける"]
 P --> F["<span class='block-title'>自由記述</span><br/>同じ商品ページで質問文を書く"]
 Q -->|第一の群だけ| A["<span class='block-title'>回答の取得と採点</span><br/>方式と独立に回答者を割り付ける<br/>同じ事前課題に照合"]
 F --> A
 Q -->|第二の群| E["<span class='block-title'>質問の一致の採点</span><br/>回答は取得しない"]
```

<a id="figure-2"></a>

図2　共通機能と質問の生成・取得の流れ

　経験の報告から生成・回答者選択へ進む経路は本実験に設けない．原文のない内容は固定のトピック一覧を用いる．実際の回答を読む効果や投稿の継続は，質問内容・回答内容の採点とは別の研究課題である．

　詳細は[主張・機能・比較の対応](../../research.md#section-7)と[統一条件](../../supplements/study2-procedure.md#controls)を参照する．
