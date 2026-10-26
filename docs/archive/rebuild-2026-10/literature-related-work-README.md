# 関連研究の構造と本研究の位置

更新日：2026-10-25

　文献を本研究での役割によって整理している．手法の比較は[比較表](../../supplements/related-work.md#comparison)，個別の知見と適用範囲は[文献との対応](literature-related-work-research-connections.md)，構造の点検結果は[点検記録](literature-history/structure-review-2026-10-06.md)にある．

| 調べたいこと | 文書 |
| --- | --- |
| 同じ目的の手法の違い | [比較表](../../supplements/related-work.md#comparison) |
| 近接研究が検証する範囲と既存機能の扱い | [七件の本文比較](../../supplements/related-work.md#comparison-scope)，[本研究の実験範囲の検討](../../research.md#section-5-5) |
| 文献が本研究の何を支えるか | [研究との対応](literature-related-work-research-connections.md)，[記述の評価・提示](../../supplements/related-work.md#review)，[質問・投稿と入力設計](../../supplements/related-work.md#question) |
| 提案方式の各工程との接点 | [情報の流れ](literature-related-work-information-flow.md) |
| 文献から見える懸念と対処案 | [反論と対応](literature-related-work-counterarguments.md) |
| ECサイトで確認した機能 | [サービスの確認記録](../../supplements/services.md) |

<a id="section-1"></a>

## 文献の役割による階層

　背景・概念，近接する手法，設計・評価の参考を図1のように区別している．近接する手法の中では，達成しようとしている目的が異なるため，既存情報の評価と提示，関心の入力，質問の生成と回答，レビューの投稿支援を分けている．入力する人や自動処理の有無は各手法を比較する項目であり，これらの目的と同じ階層の分類にはしない．

```mermaid
%%{init: {"flowchart": {"htmlLabels": true, "wrappingWidth": 400, "subGraphTitleMargin": {"top": 10, "bottom": 26}}, "theme": "base", "themeVariables": {"fontSize": "16px"}, "themeCSS": ".block-title { font-size: 22px; font-weight: 700; } .group-title { font-size: 24px; font-weight: 700; }"}}%%
flowchart LR
  L["<span class='block-title'>文献の役割</span><br/>本研究で何を説明・比較するために使うか"]
  subgraph BG["<span class='group-title'>背景・概念</span>"]
    direction TB
    B1["<span class='block-title'>社会的背景</span><br/>ECサイトの利用と情報提供<br/>E34・E36・E37"]
    B2["<span class='block-title'>概念と問題の理解</span><br/>経験属性，有用さ，知りたい内容と質問文<br/>E40・E26・E27"]
    B1 ~~~ B2
  end
  subgraph METHODS["<span class='group-title'>近接する手法</span>"]
    direction TB
    M1["<span class='block-title'>既存情報の評価と提示</span><br/>有用性の予測・文の抽出・特徴評価の提示<br/>E49・E50・E68"]
    M2["<span class='block-title'>関心の入力</span><br/>投票・選択式の反応・自由記述の質問<br/>E01，商品Q＆A"]
    M3["<span class='block-title'>質問の生成と回答</span><br/>候補の生成：E12・N10<br/>既存情報による回答：E09・E11"]
    M4["<span class='block-title'>レビューの投稿支援</span><br/>経験への質問・話題の推薦・文章の生成<br/>N01・N13・N15"]
    M1 ~~~ M2 ~~~ M3 ~~~ M4
  end
  subgraph DESIGN["<span class='group-title'>設計・評価の参考</span>"]
    direction TB
    D1["<span class='block-title'>入力・提示・集計の設計</span><br/>反応の解釈，独立した回答，候補の影響<br/>E02・E03・E32・E59<br/>集団の判断：E31・E33"]
    D2["<span class='block-title'>参加の働きかけ</span><br/>自発的な参加と回答先の選択<br/>E06・E07・E08・N03"]
    D3["<span class='block-title'>成果の検証</span><br/>課題・採点・許容幅・必要な標本数<br/>E28・E29・E30・N08・N09"]
    D1 ~~~ D2 ~~~ D3
  end
  L --> BG
  L --> METHODS
  L --> DESIGN
```

<a id="figure-1"></a>

図1　文献の役割と近接手法の分類

　図1の矢印は上位分類と下位分類の関係を示している．因果関係や研究の実施順序は示していない．分類内部の上下の位置は優先順位や処理順序を表さない．複数の目的を扱う文献は複数箇所から参照する．例えばE01は反応の入力方法を継承する出典であり，研究2の比較方式の出典でもある．E27は知りたい内容と質問文の違いを説明するとともに，候補を本人が確認できる設計を検討する参考にもなる．

## 近接する手法の内部で区別すること

　表1に目的ごとの比較と下位の区別を示している．

表1　目的ごとの比較と，下位の区別

| 目的 | 同じ目的で比較する方法 | 階層または工程として分けること |
| --- | --- | --- |
| 既存情報の評価と提示 | 有用性の予測，役立つ文の抽出，特徴評価の支持・不支持の集計 | 属性・言及の抽出は入力を整理する処理であり，有用性の評価そのものではない．E24・E25は対象の定義に参照する |
| 関心の入力 | レビュー全体への投票，記述への選択式の反応，自由記述 | 反応の入力と反応から質問を作る処理を分ける．E01の原著は質問・回答の取得まで評価していない |
| 質問の生成と回答 | 質問候補を用意する方法，入力された質問に回答する方法 | 候補の生成と回答は別の工程である．E12・N10の質問の品質と，E09・E11の回答性能を同じ指標として比較しない |
| レビューの投稿支援 | 使用経験への質問，書きかけの文章への話題推薦，構造化入力からの文章生成 | 書き手の投稿内容を充実させることと，購入検討者が追加で知りたい内容を補うことを区別する |

　信頼性，有用性，必要な情報が得られることも別の評価対象としている．購入確認は書き手の購入についての情報であり，記述の内容への支持や有用性への投票とは区別する．集団の事実確認を使用経験の集計へ適用できるかは，対象の違いを踏まえて検証する必要がある．

<a id="section-2"></a>

## 情報の流れと本研究との接点

　[図2：情報の流れ](literature-related-work-information-flow.md#figure-2)では分類の階層と分けて，本研究の入力・表示・質問・回答を示している．使用経験者の回答と「判断材料になった」は元の記述を検討するために表示し，追加の質問にはつなげない．質問は「もっと詳しく知りたい」または記述のない話題の選択から生成する．

<a id="figure-2"></a>

　図2は[別文書](literature-related-work-information-flow.md)に分けている．既存研究が扱う工程と本研究での利用先を併記し，どの文献も一連の方式全体を実証したものとしては扱わない．研究3の投稿支援と自発的な参加は将来の検証対象である．
