# 研究の主張と根拠の一覧

更新日：2026-10-25

　背景の知見，提案の理由，未検証の主張を区別する．既存研究の結果を今回の方式の有効性の実証に置き換えない．

表1　主張・根拠・評価の対応

| 対象 | 主張と根拠 | 今回の検証 |
| --- | --- | --- |
| 社会的背景 | 経験属性は購入前に十分に評価しにくく，購入時にはレビューや口コミが参考にされている（自己報告）．[E34](../literature/notes/E34.md)，[E40](../literature/notes/E40.md)，[N31](../literature/notes/N31.md)．記述は[研究概要の1.1節](outline.md#section-1-1) | [全体概要](overview.md)に背景と意義を示す．満足度や返品の改善は今回の結論に含めない |
| 技術的背景 | 既存の情報を整理・提示する機能，既存の情報で質問に答える機能，質問の候補を示す機能，新しい使用経験の報告を人から集める機能があり，サービスの中で組み合わせて用いられる．[E51](../literature/notes/E51.md)，[E50](../literature/notes/E50.md)，[E09](../literature/notes/E09.md)，[E12](../literature/notes/E12.md)，[N01](../literature/notes/N01.md)．記述は[研究概要の1.2節](outline.md#section-1-2) | 機能の不存在を新規性の根拠とせず，情報源と生成への指定情報の寄与を比較する |
| 研究1・A1 | 投稿済みレビューだけでは同じ点への報告が得られない場合がある．自己選択の知見[E69](../literature/notes/E69.md)は直接依頼の有効性を保証しない | 直接回答と言及の集計を同じ未使用の報告に照合し，予測誤差と対応できた範囲を示す |
| 研究1・A2・A3 | 表示を使う判断と追加関心は，情報の質とは別の対象である | 補助的な探索．A1の成立条件にしない |
| 研究2・H2 | 知りたい内容は最初から質問文とは限らない．[E26](../literature/notes/E26.md)，[E27](../literature/notes/E27.md)．指定情報を使う効果は今回の仮説 | 入力・確認・生成環境を共通にし，指定した記述の原文を渡すか，トピックだけを渡すかを変え，質問内容の一致を比較する．トピックを選ぶ方法を超える寄与に限定される |
| 研究2・H3・H4 | 入力が軽いことと必要な情報を得られることは別である | 自由記述に対する時間と実際の回答内容を比較する．区間が広い場合は質を保てたとしない |
| C1・C3 | 経験の報告と購入検討者の関心が異なる情報を与える可能性がある | 既存の記録で探索する．設計した補足基準への一致を購入判断への有用性と同一視しない |
| C2・網羅率・研究3 | 自動の不足判定，外部データでの一般性，投稿の好循環は別の主張である | 今回の必須の検証から外し，任意の追加分析または将来の研究とする |

　図1に評価の関係を示す．主要な効果は未検証であり，探索が主要な結論の代わりになるとは考えない．

```mermaid
%%{init: {"flowchart": {"htmlLabels": true, "wrappingWidth": 420, "nodeSpacing": 28, "rankSpacing": 35, "subGraphTitleMargin": {"top": 10, "bottom": 26}}, "theme": "base", "themeVariables": {"fontSize": "16px"}, "themeCSS": ".block-title { font-size: 22px; font-weight: 700; }"}}%%
flowchart TB
 P["<span class='block-title'>背景と課題</span><br/>必要な経験の情報が得られない<br/>知りたい内容を質問へ伝える必要がある"]
 P --> A["<span class='block-title'>研究1・A1</span><br/>直接回答と言及の集計を<br/>情報源として比較"]
 P --> B["<span class='block-title'>研究2・H2</span><br/>記述の指定情報を<br/>生成へ渡す寄与を比較"]
 B --> V["<span class='block-title'>H3・H4</span><br/>方式全体の時間と実際の回答を<br/>自由記述と別の群で比較"]
 A -.-> C["<span class='block-title'>補助的な探索</span><br/>A2・A3，関心と報告の関係<br/>主要な結論の成立条件にしない"]
 B -.-> C
```

図1　主要な主張と補助的な探索

　詳細は[研究1の根拠](claims-study1.md)，[研究2の根拠](claims-study2.md)，[主張・機能・比較の対応](design-rationale.md#claim-function-comparison)，[論理と根拠の関係図](logic-map.md)を参照する．
