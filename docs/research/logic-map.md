# 研究の論理と根拠の関係図

更新日：2026-10-25

　背景の知見，継承する技術，今回の主張を分ける．文献は背景・比較・設計の参考であり，本方式の有効性を既に示した根拠ではない．

<a id="section-3"></a>

## 主張と文献の役割

```mermaid
%%{init: {"flowchart": {"htmlLabels": true, "wrappingWidth": 420, "nodeSpacing": 28, "rankSpacing": 35, "subGraphTitleMargin": {"top": 10, "bottom": 26}}, "theme": "base", "themeVariables": {"fontSize": "16px"}, "themeCSS": ".block-title { font-size: 22px; font-weight: 700; }"}}%%
flowchart TB
 B["<span class='block-title'>社会的背景と情報源</span><br/>E34：消費者とECの調査<br/>E40：経験属性と有用性"] --> P["<span class='block-title'>今回の二つの問い</span><br/>直接回答を収集する価値<br/>原文の指定情報を質問生成に使う価値"]
 L1["<span class='block-title'>研究1の比較の根拠</span><br/>E36・E51：投稿済みレビューの言及の集計<br/>E69・E21：投稿者や時期の偏り"] -.-> A["<span class='block-title'>A1の主評価</span><br/>直接回答と言及の集計を<br/>同じ未使用の報告への予測で比較"]
 L2["<span class='block-title'>研究2の設計の参考</span><br/>E01：選択式の反応<br/>E26・E27：知りたい内容と質問文の区別<br/>E12：既存の質問生成"] -.-> Q["<span class='block-title'>H2の主検証</span><br/>同じ操作・確認・生成環境で<br/>指定情報の利用だけを変更"]
 P --> A
 P --> Q
 Q --> V["<span class='block-title'>入力方式全体の確認</span><br/>H4：自由記述との時間の比較<br/>H3：回答内容の差と区間"]
 S["<span class='block-title'>実験範囲の参考</span><br/>E72・E18：共通機能上での比較<br/>N01：後段を残して対話方法を比較"] -.-> Q
 A -.-> X["<span class='block-title'>補助的な探索</span><br/>A2・A3，関心と報告の関係<br/>全体構想を実証したとはしない"]
 Q -.-> X
```

<a id="figure-1"></a>

図1　今回の主張と参考文献の役割

　実線は問いと検証の対応，点線は設計の参考または探索への利用を示す．機能を多く実装したことは成果ではなく，各比較が何の違いを検証するかを明示する．

## 設計上の懸念と確認

表1　懸念と対処

| 懸念 | 確認すること |
| --- | --- |
| 直接依頼した回答にも偏りがある | 募集条件・時期・未経験を記録し，全購入者の代表性としない |
| 原文への反応だけでは質問が確定しない | 未確認・生成失敗を残し，事前の課題との一致を採点する |
| 確認操作や回答者も違うと原因を分離できない | 第二の群の確認を共通化し，第一の群の回答者は同じ規則で割り付ける |
| 時間が短いだけで質も保たれたと解釈する | H3とH4を別に示し，回答内容の区間が広ければ判断を留保する |
| 規則の定義に合うことを有用性と同一視する | C1・C3は探索にとどめ，購入判断の改善は別の問いとする |

　既存研究の本文の確認範囲は[比較](../literature/related-work/comparison.md#scope)と各文献ノート，実験の比較条件は[設計の根拠](design-rationale.md#claim-function-comparison)を参照する．
