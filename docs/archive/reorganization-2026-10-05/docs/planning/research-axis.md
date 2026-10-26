# 研究の軸

作成日：2026-10-05
関連文書：[`blueprint.md`](blueprint.md)（研究の設計図），[`request-design.md`](request-design.md)（研究2の設計），[`../study1/overview.md`](../study1/overview.md)（研究1），[`../study2/overview.md`](../study2/overview.md)（研究2），[`related-work-map.md`](related-work-map.md)（関連研究の地図）

　本書は，研究全体の軸となる論理の筋道を整理したものである．各研究の詳細な設計は関連文書に記載する．本書と関連文書が相違する箇所は，14章に整理する．文献は著者と年で示し，書誌は末尾の参考文献に記載する．

## 1. 軸の一文

> 既存のカスタマーレビューを，使用経験者と購入検討者という二つの立場から別々に評価できるようにする．使用経験者は記述が自分の使用状況に当てはまるかを，購入検討者は記述が自分の知りたい観点について十分か，補足が必要かを示す．二つの評価から，有用な記述と補足すべき記述を特定し，補足すべき事項を使用経験者に提示して，既存のレビューを補完する記述を促す．これにより，個々の購入検討者が自分の使用状況について購買を判断できるようにする．

## 2. 背景

　電子商取引は消費生活に定着しており，国内の消費者向け電子商取引の市場規模は2020年の19.3兆円から2024年の26.1兆円へ拡大した（消費者庁 2026）．ネットショッピングでは購入前に現物を確認できないので，使用してみなければ分からない経験属性（Nelson 1970）について，購入検討者は他者の報告に依拠する．例えば，寝室で就寝中に使用したときの動作音は，仕様表からは判断できない．消費者庁の調査では，一般人によるレビューやクチコミを信頼する回答は40.9%であり，販売事業者が発信する情報の35.4%を上回った（消費者庁 2026）．

　レビューの参照のしかたは変化している．一部のECサイトは，レビューから生成した要約と特徴の絞り込みを商品ページに表示し（Schermerhorn 2023），購買支援AIは商品情報とレビューから質問に回答する（Amazon Japan）．一方で，生成AIは実際のレビューと区別しにくい文章を生成でき（Meng ら 2025），偽のレビューの取引市場も存在する（He, Hollenbeck and Proserpio 2022）．米国の連邦取引委員会は，AIで生成した偽のレビューを含めて禁止する規則を2024年に制定した（Federal Trade Commission 2024）．要約や回答は元のレビューを材料とするので，元のレビューが実際の使用経験に基づき，どの使用条件で当てはまるかが分かることの重要性が高まっている．

## 3. 問題

　既存のレビュー群には，購入検討者の判断を妨げる三つの問題がある（表1）．

表1　既存のレビュー群の問題

| 問題 | 内容 | 例 |
| --- | --- | --- |
| 適用条件が分からない | 記述が誰のどの使用条件での経験かが示されず，購入検討者は自分の状況に当てはまるかを判断できない．書き手の状況が示されないと，読み手は書き手が自分と似た嗜好を持つと推定して説得されやすい（Naylor ら 2011） | 「静かです」が6畳の寝室での経験か，広い居間での経験かが分からない |
| 必要な情報が欠落している | 購入検討者が必要とする情報が記述されていない．レビューの書き手は満足した人と不満な人に偏り（Hu, Zhang and Pavlou 2009），購入検討者が知りたい観点を網羅して書くとは限らない．商品Q＆Aでは回答のない質問が多数残る（Deng ら 2023） | 本体の手入れの手間に触れたレビューがない |
| 評価の意味が分からない | 有用性投票はレビュー全体への二値の反応であり，何が有用で，何が欠落しているかを表現できない．投票は他の意見との関係（Danescu-Niculescu-Mizil ら 2009）や読み手自身の考え（Schmalz, Carter and Lee 2018）にも左右される | 「役に立った」が100件あっても，どの記述が誰の役に立ったかは分からない |

## 4. 既存の取り組み

　既存の取り組みと，それぞれに残る課題を表2に示す．

表2　既存の取り組みと残る課題

| 取り組み | 内容 | 残る課題 |
| --- | --- | --- |
| 有用性投票と並べ替え | レビュー全体に「役に立った」を投票し，票数で並べ替える | どの記述が誰の役に立ったかを表現できない．投票は他の意見や読み手の考えに左右される |
| 有用性の予測と記述の抽出 | 有用性の予測（Diaz and Ng 2018），購入の判断に役立つ文の抽出（Gamzu ら 2021），トピックごとの意見の抽出（Hu and Liu 2004） | 記述の側の性質を推定する．読み手が何を必要としたかは収集しない |
| 生成AIによる要約と特徴の抽出 | レビューから要約と特徴を生成して商品ページに表示する（Schermerhorn 2023） | 少数の反対意見や，使用条件による違いが埋没しうる．元の記述の適用条件は示されない |
| 購入確認と書き手の情報 | 購入したことを示す表示（He ら 2020），書き手の順位や評判 | レビュー単位の情報であり，記述ごとの適用条件を示さない |
| 誘因つきの投稿 | 商品の無償提供や金銭的な報酬でレビューの投稿を促す（Burtch ら 2018） | 件数は増えるが，評価が高く偏りうる（Park, Shin and Xie 2023）．何が欠落しているかは示さない |
| 商品Q＆A | 購入検討者が質問文を投稿し，購入者などが回答する（McAuley and Yang 2016，Gupta ら 2019） | 質問文の記述に負担がある．回答のない質問が多数残る（Deng ら 2023） |
| 購買支援AIと質問候補 | 商品情報とレビューから回答する．質問の候補を提示する（Amazon Japan，Vedula ら 2024） | 根拠となる記述がない使用条件については回答できない．候補は商品情報の中に答えがあるものに限られる |
| 集団の評価の集約 | 立場の異なる利用者の評価で注記を選ぶ（Wojcik ら 2022），非専門家の評価の集約（Allen ら 2021） | 使用条件との対応は扱わない |
| 選択式の反応（先行研究） | レビューを文に分割し，6種類の選択式の反応を付与する（佐々木・佐藤 2026） | 反応する立場を区別しない．欠落の種類と適用条件を表現できない．書かれていない事柄に反応できない |

## 5. 目的と観点

　本研究の目的は，個々の購入検討者が，自分の使用状況においてその商品が要求を満たすかを，レビュー群から判断できるようにすることである．

　レビューの有用性は，購買の判断を助ける程度と定義される（Mudambi and Schuff 2010）．本研究は，レビュー群が個々の購入検討者に対して持つ診断性，すなわち購入検討者が自分の状況について購買を判断できる程度を対象とする．診断性を，適用条件の明示（記述がどの使用条件で当てはまるかが分かるか）と，情報要求の充足（必要な情報が記述されているか，記述されていなければ得られるか）の二つの性質に分ける．件数を増やすだけでは，どちらの性質も満たされるとは限らない．例えば，同じ内容のレビューが増えても，就寝中の動作音を知りたい人の情報要求は充足されない．

## 6. 二つの評価軸と，使用経験者による補足

　本研究の中心は，既存の記述を二つの立場から別々に評価することと，使用経験者が補足するという行動を加えることである．全体の構成を図1に示す．

```mermaid
flowchart LR
  R["既存のレビューの記述（言及）"]
  O["共感の軸<br/>使用経験者：<br/>自分の使用状況に当てはまるか"]
  B["充足の軸<br/>購入検討者：<br/>知りたい観点について十分か"]
  X["二つの軸の組<br/>有用な記述と<br/>補足すべき記述の検出"]
  S["使用経験者による補足<br/>不足している記述と<br/>記述のない事柄"]
  R --> O
  R --> B
  O --> X
  B --> X
  X --> S
  S -.-> R
```

図1　二つの評価軸と補足の関係

### 6.1 二つの評価軸

　同じ記述への同じ反応でも，反応した人の立場によって意味が異なる．例えば「弱運転は静かです」に対して，購入検討者の「もっと詳しく知りたい」はどの部屋での経験かという情報の欠落を，使用経験者の「当てはまらない」は自分の使用状況では成り立たないことを表す．そこで，反応を立場ごとに設計し，既存の記述を二つの軸で評価する（表3）．二つの軸は，互いの結果を参照せずに，それぞれ独立に評価できる．

表3　既存の記述を評価する二つの軸

| 軸 | 評価する人 | 評価する問い | 反応 | 表すもの |
| --- | --- | --- | --- | --- |
| 共感の軸 | 使用経験者 | この記述は，自分の使用状況での経験に当てはまるか．深掘り（任意）として，使用条件によって結果が異なると思うか | 当てはまる／当てはまらない／経験していない．深掘り（任意）：条件によって異なる＋条件の種類（使用場面・環境／使用した期間／使い方・設定／使用する人の特性） | 記述の適用条件．使用経験者の使用条件と対応づけると，どの使用条件で当てはまるかが分かる．深掘りは，どの種類の条件に依存するかを表す |
| 充足の軸 | 購入検討者 | この記述は，自分の知りたい観点について十分か | 判断材料になった／もっと詳しく知りたい（任意で，どの場合について，どんな情報を） | 記述が判断に用いられたか，何が不足しているか |

　使用経験者の評価は，その集計を購入検討者に示すことにも用いるが，集計を示さなくても，記述ごとの評価のデータとして価値を持つ．使用経験者には，自分に当てはまるかを回答してもらうことを基本とし，深掘り（研究1の問2）は任意とする．

### 6.2 深掘り（問2）の用途

　深掘りは任意の設問なので，回答の負担を増やしてまで収集する理由が必要である．深掘りの用途を，3章の問題と7章の検出に対応づけて表4に示す．

表4　深掘り（問2）の用途

| 用途 | 内容 | 対応する問題と仮説 |
| --- | --- | --- |
| 依存する条件の種類の提示 | 記述が成り立つかが，どの種類の使用条件に依存するかを購入検討者に示す（研究1の表示D3の内訳） | 問題「適用条件が分からない」．仮説A |
| 補足すべき内容の特定 | 「当てはまらない」の記述について，条件の違いによるものか（条件を明示する補足が必要），内容の不一致によるものか（内容の補足が必要）を区別する．条件の種類は，使用経験者への補足の依頼で「どの条件について書いてほしいか」として示せる | 問題「適用条件が分からない」「必要な情報が欠落している」．仮説C |
| 少人数での適用条件の推定 | 問1を使用条件ごとに集計して条件への依存を推定するには，条件ごとに一定の人数が必要である．深掘りは，一人の回答から条件への依存を直接示すので，使用経験者が少ない記述でも手がかりになる | 問題「適用条件が分からない」．実験の規模が限られる場合に特に有用である |
| 信号としての妥当性の確認 | 深掘りの付与率が，使用条件が異なる組の不一致と関連するかを検証する．関連すれば，深掘りを上の三つの用途に用いる根拠になる | 研究1の仮説1 |

　ただし，深掘りは使用経験者の主観的な推定であり，実際の条件への依存とは一致しない場合がある．また，任意の設問なので，回答する使用経験者に偏りがありうる．このため，深掘りの付与率は，回答した使用経験者の中での割合として解釈し，研究1の仮説1でその妥当性を確認してから，補足すべき内容の特定に用いる．

### 6.3 使用経験者による補足

　使用経験者は，評価に加えて，レビューを補足するという行動をとれる．補足には二種類がある．一つは，掲載済みの記述が不足している場合に，自分の使用条件での経験を加えることである．もう一つは，記述のない事柄について，自分の経験を新たに記述することである．補足は，購入検討者の充足の軸の評価から作成した依頼（研究2）と，使用経験者自身の評価に基づいて行う．

### 6.4 掲載済みの情報と未掲載の情報

　掲載済みの情報には反応の対象となる記述（言及）があるが，未掲載の情報には反応する記述がない．そこで，未掲載の事柄には，研究者が原文を確認した「記述のない話題」の一覧から反応する．情報の十分さを区分するのは購入検討者であり，使用経験者は当てはまるかを評価する（表5）．

表5　立場ごとの情報の扱い

| 立場 | 掲載済みの情報 | 未掲載の情報 |
| --- | --- | --- |
| 購入検討者 | 十分に記述されている（判断材料になった）／記述はあるが不足している（もっと詳しく知りたい）に区分する | 記述のない話題の一覧から「知りたいことがある」と示す |
| 使用経験者 | 当てはまる／当てはまらない／経験していないを評価する．深掘りは任意 | 記述のない話題の一覧から，自分の経験を記述する（補足） |

## 7. 仮説

　二つの評価軸の組から，有用な記述と補足すべき記述を検出できる，という仮説を立てる（表6）．この仮説と表6の分類は仮置きであり，検証の設計とともに見直す．「経験していない」と，購入検討者が反応しなかった記述は，表6の分類に含めない．

表6　二つの評価軸の組と，検出される記述の種類（仮置き）

| | 購入検討者：十分（判断材料になった） | 購入検討者：不足（もっと詳しく知りたい） |
| --- | --- | --- |
| 使用経験者：当てはまる | 有用な記述．使用経験者の経験と一致し，購入検討者の判断に用いられている | 補足すべき記述．内容は使用経験者の経験と一致するが，使用条件や詳しさが不足している |
| 使用経験者：当てはまらない | 注意が必要な記述．判断に用いられているが，当てはまらない使用条件がある．使用条件の補足が必要である | 補足すべき記述．当てはまらない使用条件があり，購入検討者にとっても不足している |

　使用経験者の行で「当てはまらない」に深掘りが付与されていれば，補足すべき内容を，その種類の条件の明示として具体化できる（6.2節）．

　この仮説を，三つの下位の仮説に分ける（表7）．

表7　下位の仮説と検証する研究

| 仮説 | 内容 | 検証する研究 |
| --- | --- | --- |
| 仮説A | 使用経験者の共感の軸の評価を使用条件と対応づけて示すと，購入検討者の当てはまりの判断が改善する | 研究1（仮説2，3） |
| 仮説B | 購入検討者の充足の軸の評価から作成した依頼に，使用経験者が要求を満たす回答をできる | 研究2（仮説2〜4） |
| 仮説C（仮置き） | 二つの軸の組から検出した「補足すべき記述」は，独立した判定者が補足が必要と判断する記述と一致し，「有用な記述」は判定者が有用と判断する記述と一致する | 未設計．研究1と研究2を同じ商品と言及で実施すれば，両者のデータを組み合わせて検証できる |

## 8. 反応の定義の根拠

　各反応を定義した根拠を表8に示す．

表8　反応の定義の根拠

| 反応 | 根拠 |
| --- | --- |
| 立場ごとに反応を分ける | 同じ反応でも立場によって意味が異なる（6.1節の例）．SNSのリアクションの意味は文脈によって変動し，解釈には文脈への関連づけが必要である（Paolillo 2023） |
| 判断材料になった | 有用なレビューは購買の判断を助ける（Mudambi and Schuff 2010）．どの記述が判断に用いられたかを記述単位で示す |
| もっと詳しく知りたい | 先行研究の「詳細希望」（佐々木・佐藤 2026）を継承する．利用者は自らの知識の欠落を的確に言語化できないことが多く（Belkin, Oddy and Brooks 1982），知りたいことは最初から質問文の形をとるとは限らない（Taylor 1968）．そこで，質問文を書かずに不足を示せるようにする |
| どの場合について，どんな情報を（任意） | 主張が成り立つ条件（限定）と根拠を区別するトゥールミンモデル（Rubin and Benbasat 2023）を参考にする．観点を示して構造化すると，自由な記述より具体的なフィードバックが得られる（Luther ら 2015，Xu ら 2015，Yuan ら 2016） |
| 当てはまる／当てはまらない／経験していない | 使用経験者が記述を自分の経験と比較する．書き手の状況が示されないと読み手は自分に当てはまると推定しやすい（Naylor ら 2011）ので，使用経験者の使用条件と対応づける．経験属性は使用して初めて分かる（Nelson 1970）ので，比較する経験がない場合を区別する |
| 深掘り：条件によって異なる＋条件の種類（任意） | 論証の限定（Qualifier）と反証（Rebuttal）の概念（Rubin and Benbasat 2023）を参照して整理する．ただし，助言の説明と信頼を扱う同文献から，選択肢の妥当性は導かない．条件の種類は，経験属性の結果が人によって異なる理由（使用する場面と環境，使用した期間，使い方と設定，使用する人の特性）を参考に作成し，予備調査で理解しやすさを確認して固定する．信号としての妥当性は研究1の仮説1で確認する |
| 記述の単位（言及） | 属性のカテゴリと原文中の対象の表現を区別する（Pontiki ら 2016）．暗黙の属性や評価を含む記述も多い（Cai, Xia and Yu 2021）ので，言及が見つからないことは情報がないことを意味しない |
| 依頼の確認（任意） | 推定した依頼を購入検討者に示し，伝わり方を確認できるようにする．確認は理解を一致させる手続き（グラウンディング）にあたる（Clark and Brennan 1991） |

## 9. 研究1〜3との対応

　軸の各要素と，研究1〜3の対応を表9に示す．

表9　軸の要素と研究の対応

| 軸の要素 | 研究 | 対応する内容 |
| --- | --- | --- |
| 共感の軸（使用経験者） | 研究1 | 使用経験者の評価を，使用条件と対応づけて収集する．その集計を購入検討者に示す効果を検証する（仮説A） |
| 充足の軸（購入検討者） | 研究2 | 購入検討者の評価から，使用経験者への依頼を作成する．使用経験者が要求を満たす回答をできるかを検証する（仮説B） |
| 使用経験者による補足 | 研究1，研究2，研究3 | 研究1では記述のない話題についての経験を収集する．研究2では依頼への回答として収集する．投稿の流れへの組み込みは研究3で扱う |
| 二つの軸の組による検出 | 未設計（研究3の前提） | 仮説C．研究1と研究2のデータを組み合わせて検証する |
| 補完的なレビューの投稿 | 研究3 | 検出した補足すべき事項を使用経験者に提示し，既存の記述と重複しない補足が投稿されるかを検証する |

## 10. 評価と主張の範囲

　修士論文で主張する範囲を表10に示す．補完的なレビューが自発的に投稿されることは，利用者の多い環境での長期の観察が必要なので，研究3の課題とする．

表10　修士論文で主張する範囲

| 研究 | 主張 | 検証の方法 |
| --- | --- | --- |
| 研究1 | 使用経験者の共感の軸の評価を使用条件と対応づけて集計すると，購入検討者の当てはまりの判断が，同じ使用条件の独立した使用経験者の判断に近づく | 仮説1〜3．表示の比較（「役に立った」の件数，反応の件数，条件ごとの内訳）による基準一致率 |
| 研究2 | 購入検討者が質問文を記述する代わりに軽い反応で済ませても，使用経験者の回答で要求が満たされる割合の低下は許容幅以内であり，課題時間は短い | 仮説2〜4．回答で満たされた指定要求の割合と課題時間 |

## 11. 対象としないこと

　本研究は次の事項を対象としない．偽のレビューの検出と，記述や反応の真偽の判定．生成AIによる要約や回答の生成そのもの．立場の区別そのものが効果の原因であることの検証．参加者の自発的な参加の割合と継続．

## 12. 課題：参加の動機づけ

　このシステムが機能するには，購入検討者が反応し，使用経験者が評価し，補足する必要がある．既存の研究が示す参加の動機と方策を表11に示す．

表11　参加の動機と方策に関する知見

| 観点 | 知見 | 本研究への示唆 |
| --- | --- | --- |
| 投稿の動機 | 消費者がオンラインで意見を投稿する動機には，他の消費者への配慮，社会的な便益，経済的な誘因，自己表現などがある（Hennig-Thurau ら 2004） | 使用経験者には，同じ条件で迷う人の役に立つこと（他者への配慮）を示す |
| 金銭的な誘因と社会規範 | 金銭的な誘因はレビューの件数を増やし，記述的な社会規範の提示はレビューを長くした．両者の組合せで，より多く，より長いレビューが得られた（Burtch ら 2018） | 補足を依頼するときに，他の使用経験者も補足していることを示す |
| 誘因による偏り | 誘因つきのレビューは，誘因を開示していても評価が高く偏り，開示は書き手の誠実さも読み手の割り引きも十分に促さなかった（Park, Shin and Xie 2023） | 金銭や商品による誘因は，評価の偏りに注意して扱う |
| バッジと評判 | バッジは利用者の行動の量と種類を誘導する（Anderson ら 2013）．購読者が増えた投稿者は，より多く，より客観的なレビューを書くが，評価は厳しくなる（Goes, Lin and Au Yeung 2014） | 補足への貢献を可視化する．評価への影響を併せて測定する |
| 寄与の独自性と目標 | 自分の寄与が他と重複しないことを示すと寄与が増え，具体的で難しい目標も寄与を増やす（Beenen ら 2004，Locke and Latham 2002） | 「この条件で使っている人は少ない」ことや，補足すべき事項を具体的に示す |
| 適任者への推薦 | 関心に合う作業を推薦すると，引き受けられる割合が約4倍になった（Cosley ら 2007） | 使用条件が一致する使用経験者に依頼する |
| 参加の偏在 | 質問を回答者に転送する仕組みでも，回答する利用者は限られる（Liu and Jansen） | 回答の負担を小さくし（選択式の回答），回答できない場合を区別する |
| 有用なレビューの抑制効果 | 有用なレビューが既に存在すると，後続のレビューの投稿が抑制されうる（Kim and Yoo 2024） | 補足すべき事項を示し，既存のレビューで足りている部分と区別する |
| 共同体の設計 | オンライン共同体への貢献を促す設計の指針が，社会科学の知見に基づいて整理されている（Kraut and Resnick 2012） | 設計の指針を研究3の設計に用いる |

　購入検討者の側の動機（軽い反応をする動機）については，まだ調査していない．研究3の前に追加で調査する．

## 13. 用語

　本書で用いる主な用語を表12に示す．各研究の文書の用語と統一している．

表12　主な用語

| 用語 | 意味 |
| --- | --- |
| 閲覧者の反応 | レビューを閲覧した人が，選択肢を選択して示す意思表示（リアクション）．有用性投票も含む |
| 立場 | 反応するときの役割．購入検討者か使用経験者か．人の種類ではない |
| 診断性 | レビュー群によって，個々の購入検討者が自分の状況について購買を判断できる程度．適用条件の明示と情報要求の充足からなる |
| 適用条件の明示 | 記述が，どの使用条件で使用経験者の経験と一致するかが示されていること |
| 情報要求の充足 | 購入検討者が必要とする情報が商品ページに記述されているか，記述されていなければ使用経験者から得られること |
| 共感の軸 | 使用経験者が，記述が自分の使用状況での経験に当てはまるかを評価する軸 |
| 充足の軸 | 購入検討者が，記述が自分の知りたい観点について十分かを評価する軸 |
| 補足 | 使用経験者が，不足している記述や記述のない事柄について，自分の使用条件での経験を記述すること |
| 補完的なレビュー | 既存のレビューと重複せず，欠落している情報や使用条件を補う記述 |

## 14. これまでの設計との相違と，整理が必要な点

　本書の軸と，これまでの文書（設計図，研究1・研究2の全体像，依頼の設計，試作）を照合した．未解決の点を表13に，整理済みの点を表14に示す．

表13　未解決の点

| | 点 | 現状 | 次の作業 |
| --- | --- | --- | --- |
| 1 | 二つの軸の組による検出（仮説C） | 仮置きであり，どの研究でも設計していない | 研究1と研究2を同じ商品と言及で実施し，両者のデータの組合せで検証する計画を立てる．判定者による正解の作り方を決める |
| 2 | 購入検討者の側の参加の動機 | 使用経験者の側の知見は表11に整理したが，購入検討者が軽い反応をする動機は調査していない | 研究3の前に追加で調査する |
| 3 | 他の文書への用語の反映 | 「共感の軸」「充足の軸」は本書だけで用いている．設計図と研究1・研究2の全体像は「検証」と「補完」で整理している | 表14の2行目の対応に従って，設計図と研究2の全体像に追記する．研究1の文書は別の作業で管理しているので，調整してから反映する |
| 4 | 文献の書誌 | Kim and Yoo（2024），Liu and Jansen，Paolillo（2023）の書誌が未確認である | 保留．論文に引用する前に原典で確認する |

表14　整理済みの点

| | 点 | 整理の結果 |
| --- | --- | --- |
| 1 | 使用経験者の問2（条件によって異なる） | 任意の深掘りとして残す．研究1の設計と一致する．用途を6.2節に，根拠を表8に整理した |
| 2 | 「検証」「補完」と診断性の対応 | 検証は共感の軸と適用条件の明示に，補完は充足の軸と情報要求の充足に対応する |
| 3 | 研究1の成果の用途 | 集計を購入検討者に示すことに加え，評価そのものをデータとして用いる（6.1節）．研究1の主張（表10）は変えない |
| 4 | 記述の誤りの扱い | 記述の真偽は判定しない．「誤り」とは表現せず，「当てはまらない使用条件」と表現する |
| 5 | 到達点の検証の範囲 | 修士論文の主張は表10の範囲とし，補完的なレビューの投稿は研究3で扱う |
| 6 | 使用経験者の参加の動機 | 表11の知見を研究3の設計に用いる |

## 参考文献

- Allen, J., Arechar, A.A., Pennycook, G. and Rand, D.G.: Scaling up Fact-Checking Using the Wisdom of Crowds, Science Advances, Vol.7, No.36, eabf4393 (2021).
- Amazon Japan：Amazonの生成AIを搭載した対話型ショッピングアシスタント Rufus（ルーファス），日本のすべてのお客様が利用可能に，About Amazon Japan．<https://www.aboutamazon.jp/news/retail/amazon-ai-shopping-assistant-rufus>（2026年9月29日参照）．
- Anderson, A., Huttenlocher, D., Kleinberg, J. and Leskovec, J.: Steering User Behavior with Badges, Proc. WWW 2013, pp.95–106 (2013).
- Beenen, G., Ling, K., Wang, X., Chang, K., Frankowski, D., Resnick, P. and Kraut, R.E.: Using Social Psychology to Motivate Contributions to Online Communities, Proc. CSCW 2004, pp.212–221 (2004).
- Belkin, N.J., Oddy, R.N. and Brooks, H.M.: ASK for Information Retrieval: Part I. Background and Theory, Journal of Documentation, Vol.38, No.2, pp.61–71 (1982).
- Burtch, G., Hong, Y., Bapna, R. and Griskevicius, V.: Stimulating Online Reviews by Combining Financial Incentives and Social Norms, Management Science, Vol.64, No.5, pp.2065–2082 (2018).
- Cai, H., Xia, R. and Yu, J.: Aspect-Category-Opinion-Sentiment Quadruple Extraction with Implicit Aspects and Opinions, Proc. ACL-IJCNLP 2021, pp.340–350 (2021).
- Clark, H.H. and Brennan, S.E.: Grounding in Communication, Resnick, L.B., Levine, J.M. and Teasley, S.D. (eds.), Perspectives on Socially Shared Cognition, American Psychological Association, pp.127–149 (1991).
- Cosley, D., Frankowski, D., Terveen, L. and Riedl, J.: SuggestBot: Using Intelligent Task Routing to Help People Find Work in Wikipedia, Proc. IUI 2007, pp.32–41 (2007).
- Danescu-Niculescu-Mizil, C., Kossinets, G., Kleinberg, J. and Lee, L.: How Opinions Are Received by Online Communities: A Case Study on Amazon.com Helpfulness Votes, Proc. WWW 2009, pp.141–150 (2009).
- Deng, Y., Zhang, W., Yu, Q. and Lam, W.: Product Question Answering in E-Commerce: A Survey, Proc. ACL 2023, pp.11951–11964 (2023).
- Diaz, G.O. and Ng, V.: Modeling and Prediction of Online Product Review Helpfulness: A Survey, Proc. ACL 2018, pp.698–708 (2018).
- Federal Trade Commission: Federal Trade Commission Announces Final Rule Banning Fake Reviews and Testimonials, press release（2024年8月14日）．<https://www.ftc.gov/news-events/news/press-releases/2024/08/federal-trade-commission-announces-final-rule-banning-fake-reviews-testimonials>（2026年9月29日参照）．
- Gamzu, I., Gonen, H., Kutiel, G., Levy, R. and Agichtein, E.: Identifying Helpful Sentences in Product Reviews, Proc. NAACL-HLT 2021, pp.678–691 (2021).
- Goes, P.B., Lin, M. and Au Yeung, C.: "Popularity Effect" in User-Generated Content: Evidence from Online Product Reviews, Information Systems Research, Vol.25, No.2, pp.222–238 (2014).
- Gupta, M., Kulkarni, N., Chanda, R., Rayasam, A. and Lipton, Z.C.: AmazonQA: A Review-Based Question Answering Task, Proc. IJCAI-19, pp.4996–5002 (2019).
- He, J., Wang, X.S., Vandenbosch, M.B. and Nault, B.R.: Revealed Preference in Online Reviews: Purchase Verification in the Tablet Market, Decision Support Systems, Vol.132, 113281 (2020).
- He, S., Hollenbeck, B. and Proserpio, D.: The Market for Fake Reviews, Marketing Science, Vol.41, No.5, pp.896–921 (2022).
- Hennig-Thurau, T., Gwinner, K.P., Walsh, G. and Gremler, D.D.: Electronic Word-of-Mouth via Consumer-Opinion Platforms: What Motivates Consumers to Articulate Themselves on the Internet?, Journal of Interactive Marketing, Vol.18, No.1, pp.38–52 (2004).
- Hu, M. and Liu, B.: Mining and Summarizing Customer Reviews, Proc. KDD 2004, pp.168–177 (2004).
- Hu, N., Zhang, J. and Pavlou, P.A.: Overcoming the J-shaped Distribution of Product Reviews, Communications of the ACM, Vol.52, No.10, pp.144–147 (2009).
- Kim, J. and Yoo, S.: The Helpful Review Paradox: How Review Helpfulness Discourages Word of Mouth Volume, Proc. 53rd EMAC Annual Conference (2024)．書誌は原典で確認する．
- Kraut, R.E. and Resnick, P.: Building Successful Online Communities: Evidence-Based Social Design, MIT Press (2012).
- Liu, Z. and Jansen, B.J.: Analysis of Question and Answering Behavior in Question Routing Services．掲載先と年は原典で確認する．
- Locke, E.A. and Latham, G.P.: Building a Practically Useful Theory of Goal Setting and Task Motivation: A 35-Year Odyssey, American Psychologist, Vol.57, No.9, pp.705–717 (2002).
- Luther, K., Tolentino, J.-L., Wu, W., Pavel, A., Bailey, B.P., Agrawala, M., Hartmann, B. and Dow, S.P.: Structuring, Aggregating, and Evaluating Crowdsourced Design Critique, Proc. CSCW 2015, pp.473–485 (2015).
- McAuley, J.J. and Yang, A.: Addressing Complex and Subjective Product-Related Queries with Customer Reviews, Proc. WWW 2016, pp.625–635 (2016).
- Meng, W., Harvey, J., Goulding, J., Carter, C.J., Lukinova, E., Smith, A., Frobisher, P., Forrest, M. and Nica-Avram, G.: Large Language Models as 'Hidden Persuaders': Fake Product Reviews are Indistinguishable to Humans and Machines, arXiv:2506.13313v1 (2025).
- Mudambi, S.M. and Schuff, D.: What Makes a Helpful Online Review? A Study of Customer Reviews on Amazon.com, MIS Quarterly, Vol.34, No.1, pp.185–200 (2010).
- Naylor, R.W., Lamberton, C.P. and Norton, D.A.: Seeing Ourselves in Others: Reviewer Ambiguity, Egocentric Anchoring, and Persuasion, Journal of Marketing Research, Vol.48, No.3, pp.617–631 (2011).
- Nelson, P.: Information and Consumer Behavior, Journal of Political Economy, Vol.78, No.2, pp.311–329 (1970).
- Paolillo, J.C.: The Awkward Semantics of Facebook Reactions, First Monday (2023)．巻号は原典で確認する．
- Park, S., Shin, W. and Xie, J.: Disclosure in Incentivized Reviews: Does It Protect Consumers?, Management Science, Vol.69, No.11, pp.7009–7021 (2023).
- Pontiki, M., Galanis, D., Papageorgiou, H., Androutsopoulos, I., Manandhar, S., AL-Smadi, M., Al-Ayyoub, M., Zhao, Y., Qin, B., De Clercq, O., Hoste, V., Apidianaki, M., Tannier, X., Loukachevitch, N., Kotelnikov, E., Bel, N., Jiménez-Zafra, S.M. and Eryiğit, G.: SemEval-2016 Task 5: Aspect Based Sentiment Analysis, Proc. SemEval-2016, pp.19–30 (2016).
- Rubin, E. and Benbasat, I.: Using Toulmin's Argumentation Model to Enhance Trust in Analytics-Based Advice Giving Systems, ACM Transactions on Management Information Systems, Vol.14, No.3, pp.1–28 (2023).
- Schermerhorn, V.: How Amazon Continues to Improve the Customer Reviews Experience with Generative AI, About Amazon（2023年8月14日）．<https://www.aboutamazon.com/news/amazon-ai/amazon-improves-customer-reviews-with-generative-ai>（2026年9月29日参照）．
- Schmalz, M., Carter, M. and Lee, J.H.: It's Not You, It's Me: Identity, Self-Verification, and Amazon Reviews, The DATA BASE for Advances in Information Systems, Vol.49, No.2, pp.79–92 (2018).
- Taylor, R.S.: Question-Negotiation and Information Seeking in Libraries, College & Research Libraries, Vol.29, No.3, pp.178–194 (1968).
- Vedula, N., Rokhlenko, O. and Malmasi, S.: Question Suggestion for Conversational Shopping Assistants Using Product Metadata, Proc. SIGIR 2024, pp.2960–2964 (2024).
- Wojcik, S., Hilgard, S., Judd, N., Mocanu, D., Ragain, S., Hunzaker, M.B.F., Coleman, K. and Baxter, J.: Birdwatch: Crowd Wisdom and Bridging Algorithms can Inform Understanding and Reduce the Spread of Misinformation, arXiv:2210.15723 (2022).
- Xu, A., Rao, H., Dow, S.P. and Bailey, B.P.: A Classroom Study of Using Crowd Feedback in the Iterative Design Process, Proc. CSCW 2015, pp.1637–1648 (2015).
- Yuan, A., Luther, K., Krause, M., Vennix, S.I., Dow, S.P. and Hartmann, B.: Almost an Expert: The Effects of Rubrics and Expertise on Perceived Value of Crowdsourced Design Critiques, Proc. CSCW 2016, pp.1005–1017 (2016).
- 佐々木海地，佐藤究：センテンス単位の選択式リアクションを用いたオンラインレビュー評価システムの提案，情報処理学会研究報告，Vol.2026-CN-127，No.7，pp.1–8（2026）．
- 消費者庁：令和8年版 消費者白書（2026年6月12日公表）．第1部第2章「デジタル化とAI技術の進展で変化する，私たちの消費取引」．<https://www.caa.go.jp/policies/policy/consumer_research/white_paper/>（2026年9月29日参照）．
