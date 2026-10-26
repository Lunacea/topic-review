# 使用経験者の立場に応じた選択式リアクションによるレビューの記述が当てはまる使用条件の収集

## ── 購入検討者による当てはまりの判断への効果 ──

佐々木 海地†1　佐藤 究†1

†1 岩手県立大学大学院ソフトウェア情報学研究科

---

概要：購入検討者はレビューを参照して購入を判断するが，レビューの記述がどのような条件での使用経験に基づき，自分の状況に当てはまるかは，記述だけからは判断しにくい．本論文では，使用経験者の立場に応じた選択式の反応を提案する．使用経験者は，記述が自分の使用条件での経験と一致するかを選択し，使用条件によって結果が異なると思う場合は条件の種類を付記する．反応は文ごとの使用条件と対応づけて記録する．評価実験は二段階で行う．第一段階では，対象の商品を使用している参加者に反応を付与してもらい，収集した使用条件と報告の違いが関連するかを確認する．第二段階では，状況を指定した購入検討者に集計を提示して，記述がその状況に当てはまるかを判断してもらう．判断は，表示に用いたものとは別の，同じ使用条件の使用経験者の判断と照合し，一致率を「役に立った」の件数を提示した場合，使用条件との対応を含まない集計を提示した場合と比較する．（結果の要約は実験後に記述する．）

キーワード：オンラインレビュー，選択式リアクション，使用経験，ユーザ実験

---

英文題目：Collecting the Usage Conditions under Which Review Statements Hold through Role-Specific Selective Reactions for Product Users: Effects on Prospective Buyers' Applicability Judgments

Kaichi Sasaki†1　Kiwamu Sato†1

†1 Graduate School of Software and Information Science, Iwate Prefectural University

Abstract: Prospective buyers rely on customer reviews, but it is difficult to judge from a statement alone under what usage conditions it was experienced and whether it applies to their own situation. We propose selective reactions designed for product users. Users indicate whether each review statement is consistent with their experience under their own usage conditions and, optionally, the type of condition under which the outcome may differ; each reaction is linked to the user's usage conditions for that statement. In the first stage of the experiment, users of the target product react to its reviews, and we examine whether the collected conditions are associated with differences in their reports. In the second stage, prospective buyers given a situation judge whether statements apply to it while viewing aggregated reactions. Their judgments are compared with those of an independent group of users under the same conditions, and agreement is compared with that of buyers viewing helpfulness counts or reactions without condition links. (Results will be added after the experiment.)

Keywords: online reviews, selective reactions, usage experience, user study

---

## 1. はじめに

　国内の消費者向け電子商取引の市場規模は，2020年の19.3兆円から2024年の26.1兆円へと約1.4倍になった［1］．ネットショッピングでは，多くの場合，購入前に現物を確認することができないので，購入前には確認できない性質（経験属性［2］）について，購入検討者は他者の報告を参照する．消費者庁の2025年度の調査では，一般人によるレビューやクチコミを信頼する側の回答（2選択肢の合計）は40.9%であり，販売事業者自身が発信する情報の35.4%より多かった［1］．一方で，同じ調査で，一般人によるレビューやクチコミを見て購入してトラブルに遭った人のうち，50.6%が誇大な表示を，38.6%が事実と異なる説明や表示を挙げた［1］．

　レビューの参照の方法は，生成AIの普及によって変化しつつある．一部のECサイトは，レビューの本文から生成した要約を表示し［3］，購買支援AIは商品情報，レビュー，商品Q＆A，Web上の情報を用いて質問に回答する［4］．要約や回答は元の記述を材料の一つとするので，元の記述がどの使用条件での経験に基づき，同じ商品を使用するほかの人の経験と一致するかは，要約や回答を判断に用いる購入検討者にとって手がかりになる．例えば「弱運転は静か」という記述が6畳の寝室での経験か，広い居間での経験かによって，寝室で使用したい購入検討者にとっての意味は異なる．

　しかし，使用経験者から記述と経験の一致を使用条件と対応づけて直接収集し，独立した同条件群の判断との一致で評価する仕組みは，今回調査した範囲では見つからなかった．購入確認の表示はレビューの書き手が購入したことを示し，購入確認のあるレビューの割合は将来の売上と関係する［5］が，個々の記述が当てはまる使用条件は示さない．「役に立った」の投票は使用していない人も付与でき，ほかの意見との関係［6］や読んだ人自身の考えとの一致［7］にも左右される．書き手の情報が曖昧な場合，読み手は書き手が自分と似た嗜好を持つと推定して説得されやすい［8］が，この結果は使用条件の当てはまりの正しさを直接測定していない．本研究では，使用条件を示す効果を検証する．筆者らの先行研究［9］は，レビューの文に6種類の選択式の反応を付与できるシステムを提案したが，反応するときの立場を区別しておらず，記述が当てはまる使用条件も収集しない．

　本論文では，使用経験者の立場に応じた選択式の反応を提案する．ここでの立場は人の種類ではなく，反応するときの役割である．使用経験者は，レビューの記述が自分の使用条件での経験と一致するかを選択する．自分の使用条件での一致と，別の条件での違いは同時に成り立ちうるので，使用条件によって結果が異なるかは別の設問で質問する．記述の正誤ではなく経験との関係を質問するのは，使用経験者の報告もその人の使用条件での経験であり，一般的な真偽の判定ではないためである．その反応の集計を購入検討者に提示し，記述が指定された状況に当てはまるかの判断が，同じ使用条件の独立した使用経験者の判断にどの程度一致するかを検証する．本論文の貢献は次の三点である．

1. 使用経験者の立場に応じて，記述と経験の関係を使用条件と対応づけて表現できる選択式の反応を設計する．
2. その反応の集計を提示したときの購入検討者の当てはまりの判断が，同じ使用条件の独立した使用経験者の判断とどの程度一致するかを，「役に立った」の件数や使用条件との対応を含まない集計と比較して示す．
3. 表示する集計と判断の照合先を異なる使用経験者から作成し，当てはまりの判断を評価する手順を示す．

　本論文の構成は次のとおりである．2章で関連研究を，3章で提案手法を，4章で評価実験の方法を述べる．5章で結果を，6章で考察を述べ，7章で総括する．

## 2. 関連研究

### 2.1 レビューの信頼性と有用性

　有用なレビューとは購入の判断を支援するレビューである［10］．「役に立った」の投票はほかの意見との関係［6］や読み手自身の考え［7］に左右され，購入確認の表示は売上と関係する［5］．レビューの書き手は満足した人と不満な人に偏り，評価の分布はJ字型になる［11］．ほかのレビューの記述を自動で抽出して特徴の評価の信頼性を推定する手法［12］や，投稿の履歴から推定した書き手の専門性を有用性の予測に用いる研究［13］もある．これらはレビュー単位の性質か，書かれた記述どうしの関係か，書き手の属性を扱うものであり，使用経験者が記述と自分の経験の関係を示すことは扱わない．

### 2.2 多数の判断の集約と社会的影響

　立場の異なる人の評価で誤情報への注記を選択する仕組み［14］や，非専門家の集団による記事の正確さの評価が専門家による事実確認と高く一致するという報告［15］は，多数の人の判断を集約すると個々の判断より確かな手がかりになることを示している．一方で，先行する評価の表示は後続の評価を変化させうることが，無作為化した実験で示されている［16］．本論文は，判断する人を使用経験者に限定し，使用条件ごとに集約する点が異なる．また，ほかの使用経験者の反応を表示せずに独立した報告を収集する．

### 2.3 本論文の位置づけ

　既存の仕組みと本論文の方法を表1に示す．本論文の新しさは，反応する人を使用経験者に限定し，記述と経験の関係を使用条件の値と対応づけて収集することと，その集計が購入検討者の当てはまりの判断に与える効果を，表示とは独立の使用経験者から作成した照合先で測定することにある．

表1　既存の仕組みと本論文の位置づけ
Table 1　Existing mechanisms and the position of this paper.

| 仕組み | 評価する人 | 単位 | 当てはまる使用条件 |
| --- | --- | --- | --- |
| 購入確認の表示［5］ | 書き手（購入したか） | レビュー | 示さない |
| 「役に立った」の投票 | 誰でも | レビュー | 示さない |
| 他のレビューによる信頼性の推定［12］ | 自動 | 特徴の評価 | 他のレビューに書かれた範囲 |
| 先行研究の反応［9］ | 誰でも | 文 | 示さない |
| 本論文の反応 | 使用経験者 | 文 | 反応と使用条件の値を対応づけて示す |

## 3. 提案手法

### 3.1 反応の選択肢

　使用経験者は，反応を付与する前に，自分の使用条件（使用した期間，主な使用場面と環境，主な使い方と設定）を，商品ごとに用意した値の一覧から選択して入力する．入力した使用条件は文ごとの反応の初期値として表示し，その文について想起した経験の使用条件が異なる場合は，文ごとに修正できるようにする．文ごとの反応は二つの設問からなる（表2）．問2の整理では論証の限定（Qualifier）と反証（Rebuttal）の概念を参照する［17］が，助言の説明と信頼を扱う同文献から，今回の選択肢の妥当性は導かない．条件の種類は，経験属性の結果が人によって異なる理由（使用する場面と環境，使用した期間，使い方と設定，使用する人の特性）を参考に作成し，予備調査で理解しやすさを確認して固定する．

表2　使用経験者の反応
Table 2　Reactions for product users.

| 設問 | 選択肢 |
| --- | --- |
| 問1（必須）：この記述は，あなたの使用条件での経験と一致するか | 経験と一致する／経験と異なる／経験していない・覚えていない |
| 問2（任意）：使用条件によって結果が異なると思うか | 条件によって異なる：使用場面・環境／使用した期間／使い方・設定／使用する人の特性（複数選択） |

### 3.2 購入検討者に提示する集計

　購入検討者には，記述ごとに，使用条件の値ごとの問1の件数と，問2の件数と種類の内訳を提示する（図1）．

```mermaid
flowchart LR
  O["使用経験者<br/>使用条件の入力"] --> R["記述への反応<br/>問1：一致／異なる／経験していない<br/>問2：条件によって異なる＋種類"]
  R --> A["記述ごとの集計<br/>例：「弱運転は静かです」<br/>寝室で使用：一致 5，異なる 1<br/>居間で使用：一致 1，異なる 3<br/>条件によって異なる 4（場面・環境）"]
  A --> B["購入検討者の当てはまりの判断"]
```

図1　使用経験者の反応と集計
Fig. 1　Reactions of product users and their aggregation.

## 4. 評価実験

### 4.1 目的と仮説

　評価実験の目的は，収集した使用条件が使用経験者の報告の違いと関連するかを検証し，その集計が購入検討者の当てはまりの判断に与える効果を測定することである．仮説は次のとおりである．

- 仮説1：「条件によって異なる」の付与率が高い記述ほど，使用条件が異なる使用経験者の組の不一致率が，使用条件が同じ組の不一致率を上回る程度が大きい．
- 仮説2：基準一致率は，使用条件と対応づけた反応の集計を提示した場合のほうが，「役に立った」の件数を提示した場合より高い．
- 仮説3：基準一致率は，使用条件と対応づけた反応の集計を提示した場合のほうが，使用条件との対応を含まない反応の集計を提示した場合より高い．

　基準一致率は，購入検討者の判断が，同じ使用条件の独立した使用経験者の判断（基準の判断，4.3節）と一致した割合である．仮説1は，使用条件が原因であることではなく，収集した使用条件と報告の違いが関連することを検証する．

### 4.2 実験計画

　実験は二段階で行う（図2）．第一段階では，対象の商品と同じ型番・世代を使用している参加者に，その商品のレビューの記述に反応を付与してもらう．使用に関する確認の質問で，申告した使用の確からしさを補完する．参加者は使用条件で層別化し，無作為に表示群と基準群に分割する．表示群の反応からは購入検討者に提示する集計を作成し，基準群の反応からは基準の判断を作成する．表示する集計と基準の判断を同じ使用経験者から作成すると，表示と基準が同じ標本に依存し，一致率を楽観的に評価するおそれがあるためである．

```mermaid
flowchart LR
  S1["第一段階：使用経験者<br/>使用条件の入力，記述への反応"] --> SPLIT["使用経験者を二群に分割する"]
  SPLIT --> D["表示群：表示する集計を作成"]
  SPLIT --> REF["基準群：基準の判断を作成"]
  D --> S2["第二段階：購入検討者<br/>状況を指定し，集計を参照して当てはまりを判断"]
  REF --> EVAL["判断と基準の判断を照合"]
  S2 --> EVAL
```

図2　実験の手順
Fig. 2　Experimental procedure.

　第二段階では，第一段階の参加者とは異なる参加者に状況の文を提示し，記述ごとに，その状況でも成り立つかを「成り立つ」「成り立たない」「判断できない」から選択し，確信度を5段階で回答してもらう．表示条件は三つとし（表3），参加者間で比較する．D2 と D3 は同じ表示群，同じ反応，同じ文を用い，使用条件との対応の有無だけを変更する．D1 との比較は，表示する情報の単位と内容が同時に異なる，実サービスに相当する総合的な比較である．

表3　第二段階の表示条件
Table 3　Display conditions in the second stage.

| 表示条件 | 提示する情報 |
| --- | --- |
| D1 | データセットに記録されたレビュー単位の「役に立った」の件数 |
| D2 | 表示群の反応による，記述ごとの問1の件数と問2の件数 |
| D3 | D2 の情報に，使用条件の値ごとの内訳と，問2の種類の内訳を追加したもの |

### 4.3 基準の判断

　基準の判断は，記述ごとに，状況の文と同じ使用条件の値（例えば「寝室で就寝中に使用」）を文ごとの使用条件とした基準群の使用経験者の問1から決定する．「経験していない・覚えていない」を除外した回答が5件以上あり，そのうち70%以上が「経験と一致する」であれば「成り立つ」，70%以上が「経験と異なる」であれば「成り立たない」とする．この二つの値は予備調査の後，本実験の前に固定する．条件を満たさない記述は主分析から除外し，除外した記述の数と割合を使用条件ごとの人数とともに報告する．除外した記述は，購入検討者が「判断できない」を選択した割合を調査する副次分析に用いる．

### 4.4 分析

　仮説1は，記述ごとに，異なる使用条件の組と同じ使用条件の組の不一致率の差を算出し，その差を「条件によって異なる」の付与率に回帰して検証する．同じ使用経験者を含む多数の組は独立でないので，信頼区間と p 値は，使用経験者と記述の両方を単位とする再標本化で算出する．仮説2と仮説3は，判断の単位のロジスティック混合モデル（固定効果は表示条件，変量効果は参加者と記述）で検定する．「判断できない」は不一致として集計する．一致率の差はモデルから算出した確率の尺度での差とする．各仮説は片側の有意水準2.5%で検定し，三つの p 値を Holm 法で調整する．参加者数は，使用経験者の総数と使用条件ごとの最低人数，記述の数，購入検討者の数を別々に設計し，最小限意味のある差を入力とするシミュレーションで決定する［18］．

### 4.5 対象の商品と倫理的配慮

　第一段階の参加者が実際に使用している商品を選択する必要があるので，多くの人が所有する商品を対象とし，そのレビューを用いる．レビューの対象と，参加者が使用している商品の型番・世代が一致することを確認する．国内のレビューのデータセットに対象の商品が含まれない場合は，Amazon Reviews 2023［19］の該当する商品のレビューを日本語に翻訳して用い，翻訳によって使用条件の意味が変化していないかを確認する．参加者には実験の目的と手順，同意の撤回，謝礼，個人情報の扱いを説明し，同意を得る．実験は所属機関の倫理審査の手続を経て行う．

## 5. 結果

　（実験後に記述する．）

## 6. 考察

　（実験後に記述する．）

### 6.1 限界

　第一に，使用経験者であることと使用条件は本人の申告による．確認の質問で申告の確からしさを補完するが，申告の虚偽と参加者の選択バイアスは残る．第二に，基準の判断も使用経験者の報告に基づくものであり，物理的な測定による正解ではない．基準一致率は，ある個人の状況への当てはまりの正しさを保証しない．第三に，対象の商品を使用する参加者を多数募集する必要があり，選択できる商品が限定される．第四に，第二段階は状況を指定した判断であり，購入検討者自身の状況での判断ではない．第五に，提案の反応は，立場に応じた選択肢と使用条件の対応づけを同時に導入した方式であり，立場の区別そのものが効果の原因であることは示さない．第六に，本論文は偽のレビューへの耐性を評価しない．

## 7. おわりに

　本論文では，使用経験者の立場に応じた選択式の反応を提案し，記述と経験の関係を使用条件と対応づけて収集できるようにする．評価実験では，収集した使用条件が報告の違いと関連するかを検証し，その集計を提示したときの購入検討者の判断が，同じ使用条件の独立した使用経験者の判断とどの程度一致するかを検証する．（結果の要約は実験後に記述する．）今後は，購入検討者の立場に応じた反応で収集した要求と統合し，欠落している記述を該当する条件の使用経験者に依頼する仕組みを評価する．

謝辞　（実験後に記述する．）

## 参考文献

- ［1］消費者庁：令和8年版 消費者白書（2026）．
- ［2］Nelson, P.: Information and Consumer Behavior, Journal of Political Economy, Vol.78, No.2, pp.311–329 (1970).
- ［3］Schermerhorn, V.: How Amazon Continues to Improve the Customer Reviews Experience with Generative AI, About Amazon（2023年8月14日）．<https://www.aboutamazon.com/news/amazon-ai/amazon-improves-customer-reviews-with-generative-ai>（2026年9月29日参照）．
- ［4］Amazon Japan：Amazonの生成AIを搭載した対話型ショッピングアシスタント Rufus（ルーファス），日本のすべてのお客様が利用可能に，About Amazon Japan．<https://www.aboutamazon.jp/news/retail/amazon-ai-shopping-assistant-rufus>（2026年9月29日参照）．
- ［5］He, J., Wang, X.S., Vandenbosch, M.B. and Nault, B.R.: Revealed Preference in Online Reviews: Purchase Verification in the Tablet Market, Decision Support Systems, Vol.132, 113281 (2020).
- ［6］Danescu-Niculescu-Mizil, C., Kossinets, G., Kleinberg, J. and Lee, L.: How Opinions Are Received by Online Communities: A Case Study on Amazon.com Helpfulness Votes, Proc. WWW 2009, pp.141–150 (2009).
- ［7］Schmalz, M., Carter, M. and Lee, J.H.: It's Not You, It's Me: Identity, Self-Verification, and Amazon Reviews, The DATA BASE for Advances in Information Systems, Vol.49, No.2, pp.79–92 (2018).
- ［8］Naylor, R.W., Lamberton, C.P. and Norton, D.A.: Seeing Ourselves in Others: Reviewer Ambiguity, Egocentric Anchoring, and Persuasion, Journal of Marketing Research, Vol.48, No.3, pp.617–631 (2011).
- ［9］佐々木海地，佐藤究：センテンス単位の選択式リアクションを用いたオンラインレビュー評価システムの提案，情報処理学会研究報告，Vol.2026-CN-127，No.7，pp.1–8（2026）．
- ［10］Mudambi, S.M. and Schuff, D.: What Makes a Helpful Online Review? A Study of Customer Reviews on Amazon.com, MIS Quarterly, Vol.34, No.1, pp.185–200 (2010).
- ［11］Hu, N., Zhang, J. and Pavlou, P.A.: Overcoming the J-shaped Distribution of Product Reviews, Communications of the ACM, Vol.52, No.10, pp.144–147 (2009).
- ［12］喩思綪，牛尼剛聡：商品レビュー内の特徴評価の信頼性に基づいた商品選別支援手法の提案，DEIM2020 P1-3（2020）．
- ［13］Nayeem, M.T. and Rafiei, D.: On the Role of Reviewer Expertise in Temporal Review Helpfulness Prediction, Findings of the Association for Computational Linguistics: EACL 2023, pp.1684–1692 (2023).
- ［14］Wojcik, S., Hilgard, S., Judd, N., Mocanu, D., Ragain, S., Hunzaker, M.B.F., Coleman, K. and Baxter, J.: Birdwatch: Crowd Wisdom and Bridging Algorithms can Inform Understanding and Reduce the Spread of Misinformation, arXiv:2210.15723 (2022).
- ［15］Allen, J., Arechar, A.A., Pennycook, G. and Rand, D.G.: Scaling up Fact-Checking Using the Wisdom of Crowds, Science Advances, Vol.7, No.36, eabf4393 (2021).
- ［16］Muchnik, L., Aral, S. and Taylor, S.J.: Social Influence Bias: A Randomized Experiment, Science, Vol.341, No.6146, pp.647–651 (2013).
- ［17］Rubin, E. and Benbasat, I.: Using Toulmin's Argumentation Model to Enhance Trust in Analytics-Based Advice Giving Systems, ACM Transactions on Management Information Systems, Vol.14, No.3, pp.1–28 (2023).
- ［18］Lakens, D.: Sample Size Justification, Collabra: Psychology, Vol.8, No.1, 33267 (2022).
- ［19］Hou, Y., Li, J., He, Z., Yan, A., Chen, X. and McAuley, J.: Bridging Language and Items for Retrieval and Recommendation, arXiv:2403.03952v1 (2024).
