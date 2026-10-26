# 購入検討者の立場に応じた選択式リアクションによる情報要求の表明

## ── レビューの記述の不足と書かれていない事柄への要求の受け取り ──

佐々木 海地†1　佐藤 究†1

†1 岩手県立大学大学院ソフトウェア情報学研究科

---

概要：ネットショッピングでは購入前に現物を確かめにくいため，購入検討者はレビューを参照して購入を判断する．レビューを読んだ人の反応は，どの記述が判断に用いられ，何が欠けているかを示すデータとなりうる．しかし，既存の「役に立った」の投票や筆者らが先行研究で提案した文単位の選択式の反応は，反応するときの立場を区別せず，欠けている情報の種類も表さない．本論文では，購入検討者の立場に応じた選択式の反応を提案する．購入検討者の要求を，商品ページの記述との関係で，答えが書かれている要求，書かれているが足りない要求，書かれていない要求の三種類に分け，それぞれを表現する操作を設計する．評価実験では，状況の文で指定した要求を，提案の反応，先行研究の反応，自由記述のいずれかで記録してもらう．課題を知らない受け手が記録を読んで書いた解釈を採点し，要求の種類ごとの再現率を，欠けている情報の種類まで伝わったかと，具体的な条件まで伝わったかに分けて比較する．あわせて課題時間を比較する．（結果の要約は実験後に記述する．）

キーワード：オンラインレビュー，選択式リアクション，情報要求，ユーザ実験

---

英文題目：Expressing Information Needs through Role-Specific Selective Reactions for Prospective Buyers: Capturing Insufficient Statements and Unwritten Topics in Online Reviews

Kaichi Sasaki†1　Kiwamu Sato†1

†1 Graduate School of Software and Information Science, Iwate Prefectural University

Abstract: Readers' reactions to online reviews can indicate which statements informed a purchase decision and what information is still missing. Existing helpfulness votes and the sentence-level selective reactions of our previous work neither distinguish the role in which a person reacts nor express the type of missing information. We propose selective reactions designed for prospective buyers. Buyers' information needs are classified relative to the product page into needs answered by existing statements, needs whose statements are insufficient, and needs about unwritten topics, and an operation is designed for each. In the experiment, participants record needs specified in a scenario using the proposed reactions, our previous reactions, or free text. Receivers unaware of the scenario interpret the records, and we compare recall per need type at two levels, the type of missing information and the specific condition, together with task time. (Results will be added after the experiment.)

Keywords: online reviews, selective reactions, information needs, user study

---

## 1. はじめに

　電子商取引は消費生活に定着している．国内の消費者向け電子商取引の市場規模は，2020年の19.3兆円から2024年の26.1兆円へと約1.4倍になった［1］．ネットショッピングでは，多くの場合，購入前に現物を手に取って確かめることができない．過去1年間にインターネットで商品を購入・申し込んだ人の45.1%が返品を考えたことがあり，返品の条件のために希望どおりに返品できなかった人もいる［1］．そのため，購入前には確かめられない性質（経験属性［2］）について，購入検討者は他者の報告を参照する．消費者庁の2025年度の調査では，一般人によるレビューやクチコミを信頼する側の回答（2選択肢の合計）は40.9%であり，販売事業者自身が発信する情報の35.4%より多かった［1］．

　レビューの参照のしかたは，生成AIの普及によって変化しつつある．一部のECサイトは，レビューの本文から生成した要約と，特徴ごとにレビューを絞り込むボタンを商品ページに表示している［3］．購買支援AIは，商品情報，レビュー，商品Q＆A，Web上の情報を用いて質問に回答し，関連する質問の候補を示す［4］．前述の調査では，AIをよく，または時々使い，購入の支援に利用している人（N=167）のうち53.3%が，レビューやクチコミの要約や分析に利用していた［1］．要約や回答は元のレビューの記述を材料の一つとして生成される．元の記述が購入の判断に用いられたか，判断にはなお何が欠けているかが分かれば，要約や回答を判断に用いる際の手がかりになる．この情報は，記述を読んだ購入検討者の反応から得ることができる．

　購入検討者がレビューを読む目的は，購入の判断に必要な情報を得ることである．有用なレビューとは購入の判断を助けるレビューであり［5］，同じレビューでも読み手の目的や属性によって有用さの評価は変わる［6］［7］．購入検討者の反応にはさまざまな意味がありうるが，本論文は，判断に用いた記述の表明と，なお必要な情報の表明を対象とする．この二つは購入の判断という読む目的に直接関わり，追加の記述の依頼に用いることができる．必要な情報が満たされないと，読み手の知識には欠けが残る［8］［9］．購入検討者の要求は，商品ページの記述との関係で三種類に分けられる．例えば，レビューに「弱運転は静か」とあるとき，「弱運転の音は大きいか」は答えが書かれている要求であり，「寝室で就寝中に弱運転の音が気にならないか」は関連する記述はあるが使用した場面が欠けている要求である．「羽根の掃除にどれくらい手間がかかるか」は，どの記述にも触れられていなければ書かれていない要求である．追加の記述の依頼に反応を用いるには，三種類を区別して収集する必要がある．欠けているものが既存の記述の条件か，新しい記述かによって，補うべき内容が異なるためである．

　既存の仕組みは，三種類の区別を利用者が短い操作で明示する設計ではない．「役に立った」の投票はレビュー全体への二値の反応であり，どの記述がなぜ役に立ったかを表さない．また投票は，同じ商品に付いたほかの意見との関係［10］や，読んだ人自身の考えとの一致［11］にも左右される．文章によるコメントや商品Q＆Aへの質問は任意の内容を記述できるが，文を書く負担があり，利用者は自分の知識の欠けを的確に言語化できないことが多い［8］［12］．筆者らの先行研究［13］は，レビューを文に分割し，6種類の選択式の反応（わかりやすい，共感できる，難解・不自然，詳細希望，不適切，興味深い）を付与できるシステムを提案した．大学生9名を対象とする実験で，選択式の反応は「役に立った」の投票より表現しやすく，文章のコメントより操作しやすいと評価された．しかし，この反応には三つの課題が残る．第一に，反応するときの立場を区別していない．例えば「不適切」は，使用経験との食い違いの指摘にも，表現の不適切さの指摘にも使われうる．第二に，「詳細希望」は，欠けているのが使用した場面か，期間か，数値かを表さない．第三に，文への反応は，対象となる文がない事柄，すなわち書かれていない事柄への要求を表現できない．

　本論文では，購入検討者の立場に応じた選択式の反応を提案する．ここでの立場は人の種類ではなく，反応するときの役割である．要求の三種類ごとに，それを表現する操作を設計し，その反応によって，購入検討者の要求が記録を読んだ他者にどこまで伝わり，課題にどの程度の時間を要するかを，先行研究の反応と自由記述と比較する．伝わり方は，欠けている情報の種類までが伝わったか（種類の水準）と，具体的な条件の値までが伝わったか（条件の水準）に分けて測定する．本論文の貢献は次の三点である．

1. 購入検討者の立場に応じて，判断に用いた記述と三種類の要求を区別して表現できる選択式の反応を設計する．
2. その反応が，先行研究の反応と自由記述と比べて，要求の種類ごとに，種類の水準と条件の水準のどこまで他者に伝わり，課題にどの程度の時間を要するかを示す．
3. 記録の形式が異なる方式を，課題を知らない受け手の解釈によって比較する手順を示す．

　本論文の構成は次のとおりである．2章で関連研究を述べ，3章で提案手法を述べる．4章で評価実験の方法を，5章で結果を，6章で考察を述べ，7章でまとめる．

## 2. 関連研究

### 2.1 レビューの評価

　レビューの評価に関する研究は，記述の側の性質を推定するものが中心である．「役に立った」の投票数の予測［14］，購入の判断に役立つ文の抽出［15］，トピックごとの意見の抽出［16］に加え，有用さを複数の観点（評価の根拠がある，実際に使用したと推測できる，など）に分けて判定する研究がある［17］［18］．レビューの論証の構造に着目した研究では，トゥールミンモデルを簡略化した注釈体系［19］や，論証の特徴を用いた有用性の予測［20］が提案されている．投稿の履歴から推定した書き手の専門性を有用性の予測に用いる研究もある［21］．読み手の側では，読み手の目的によって有用さに効く手がかりが異なること［6］や，読み手の区分によってレビューとレビュアーの属性の影響が異なること［7］が示されている．これらは記述や人の違いを有用性の分析や予測に用いるものであり，読み手が反応として何を求めたかを収集するものではない．先行研究［13］は，投票を文単位の選択式の反応に置き換えたが，反応するときの立場は区別していない．

### 2.2 要求を受け取る仕組み

　レビューに基づく商品の質問応答は，質問文が入力されることを前提とする［22］［23］．AmazonQA［24］は，レビューで答えられない質問をコミュニティに回す構成を示した．商品の質問応答の調査論文は，回答のない質問が多数残ることや，利用者の生成した文章の主観性と信頼性を課題に挙げている［25］．質問文を記述させない仕組みとして，対話型検索の聞き返しの質問［26］や，商品の情報から購買支援の質問候補を生成する研究［27］がある．後者は，入力した情報の中に答えがあることを候補の品質の条件の一つとしている．本論文の質問項目は，商品ページに答えがない事柄を他者に要求するために用いる点が異なる．これらの研究は候補の品質や検索の性能によって評価されており，候補を用いて要求を他者に伝えたときに何が伝わるかは測定していない．

### 2.3 構造化したフィードバック

　作品へのフィードバックを非専門家から集める研究では，評価の観点や定型の批評文を示して構造化すると，自由な記述より具体的で解釈しやすいフィードバックが得られることが報告されている［28］［29］．評価項目を示すことで，非専門家のフィードバックの価値が専門家に近づくという報告もある［30］．本論文の「欠けている情報の種類」は，購入検討者の反応を構造化する観点にあたる．ただし，これらの研究の対象は作品への批評であり，購入の判断に必要な情報の過不足ではない．また，質問紙の研究では，自由回答と選択式とで得られる回答が異なることが知られている［31］．本論文は選択式を，要求の表現のしかたを変える方法として扱い，選択式で保持される情報と失われる情報を分けて測定する．

### 2.4 本論文の位置づけ

　既存の方法と本論文の方法を表1に示す．選択式の反応や質問候補の仕組み自体は新規性ではない．本論文の新しさは，反応を購入検討者の立場に限って設計し直し，三種類の要求を区別して表現できるようにしたことと，それによって要求が他者にどこまで伝わるかを，種類の水準と条件の水準に分けて，課題を知らない受け手の解釈によって測定することにある．

表1　既存の方法と本論文の位置づけ
Table 1　Existing methods and the position of this paper.

| 方法 | 表現できる内容 | 利用者が明示する区別 | 入力の負担 |
| --- | --- | --- | --- |
| 「役に立った」の投票 | レビュー全体が役に立ったか | なし | 押す |
| コメント，商品Q＆A | 任意の内容 | 文の中で表す | 文を書く |
| 購買支援AIの質問候補［4］［27］ | 候補か入力の範囲の問い | 他者に伝えることは目的としない | 選ぶか入力する |
| 先行研究の反応［13］ | 文への6種類の反応 | 不足は「詳細希望」のみ | 文ごとに選ぶ |
| 本論文の反応 | 文を判断に用いたこと，欠けている情報の種類，質問項目の範囲の事柄 | 要求の三種類と欠けている情報の種類 | 文ごとに選ぶ，質問項目を選ぶ |

## 3. 提案手法

### 3.1 要求の三種類と操作

　本論文では，要求を，対象の属性（例：弱運転の音）と，判断に必要な条件や詳しさ（例：寝室で就寝中に）の組で表す．要求の三種類は，閲覧できる商品ページ（商品説明，要約と特徴のボタン，レビュー）を基準とした操作上の分類である．提案手法では，三種類ごとに，それを表現する操作を用意する（表2）．記述が自分の経験と一致するかは，使用経験に基づいて示す反応なので，購入検討者の反応からは除く．

表2　要求の三種類と，それを表現する操作
Table 2　Three types of information needs and the operations for expressing them.

| 要求の種類 | 例 | 表現する操作 |
| --- | --- | --- |
| 答えが書かれている | 「弱運転は静か」とあり，弱運転の音の大きさを知りたい | 文に「判断材料になった」を付与する |
| 書かれているが足りない | 同じ記述があり，寝室で就寝中も気にならないかを知りたい | 文に「もっと詳しく知りたい」を付与し，欠けている情報の種類を選択する |
| 書かれていない | 羽根の掃除の手間に触れた記述がない | トピックごとに示す質問項目から選択する |

### 3.2 反応の選択肢

　反応の選択肢を表3に示す．先行研究の6種類のうち，記述の読みやすさや感情を表すもの（わかりやすい，難解・不自然，共感できる，興味深い）は本論文の対象に含まれないので除く．「詳細希望」は「もっと詳しく知りたい」とし，欠けている情報の種類を選択できるようにする．「判断材料になった」と「もっと詳しく知りたい」は同じ文に両方を付与でき，種類は複数選択できる．種類は，トゥールミンモデル［32］において主張が成り立つ条件を表す限定（Qualifier）と根拠（Data，Backing），および経験属性の結果が人によって異なる理由（使用する条件，使用した期間）を参考に作成し，予備調査で理解しやすさを確かめて固定する．

表3　購入検討者の反応の選択肢
Table 3　Reaction options for prospective buyers.

| 対象 | 選択肢 | 伝える内容 |
| --- | --- | --- |
| 書かれた文 | 判断材料になった | この記述を購入の判断に用いた |
| 書かれた文 | もっと詳しく知りたい：使用した場面・条件 | どこで，どのような環境や設定で使った経験かが欠けている |
| 書かれた文 | もっと詳しく知りたい：使用した期間 | どれだけの期間使った後の経験かが欠けている |
| 書かれた文 | もっと詳しく知りたい：数値や具体例 | 程度を判断する量や例が欠けている |
| 書かれた文 | もっと詳しく知りたい：理由や根拠 | そう判断した理由が欠けている |
| 書かれていない事柄 | 質問項目を選ぶ | その事柄についての記述が欠けている |
| 書かれていない事柄 | 該当するものがない | 質問項目にない要求がある |

### 3.3 画面

　商品ページには，上から商品説明，要約と特徴のボタン，レビュー，書かれていない事柄の欄を配置する（図1）．要約と特徴のボタンは一部のECサイトが提供している機能［3］であり，実験では比較するどの方式にも同じものを表示する．レビューの文を押すと反応の選択肢が表示される．書かれていない事柄の欄では，トピックの見出しを押すと質問項目が開く．記録した内容への回答は表示しない．

```mermaid
flowchart TB
  A["商品説明<br/>商品名，評価の平均と件数，仕様，説明文"]
  B["要約と特徴のボタン"]
  C["レビュー<br/>文を押すと反応を選択<br/>（判断材料になった／もっと詳しく知りたい＋種類）"]
  D["書かれていない事柄の欄<br/>トピックの見出しを押すと質問項目が開く"]
  A --> B --> C --> D
```

図1　提案手法の商品ページの構成
Fig. 1　Layout of the product page in the proposed method.

### 3.4 質問項目の生成

　質問項目は，言語モデルに商品説明を入力して生成し，研究者が確認したものだけを表示する．未確認の事柄を前提とする問いは生成させない．例えば「半年で劣化するが，なぜか」ではなく，「半年以上使用した後に，異音が出るようになることはあるか」と記述させる．トピックは，使用する場面と条件，使い始め，日常の使い心地，長期間使用したとき，使用する人による違い，その種類の商品に特有の懸念の観点から，購入の判断に関わるものだけを立てさせる．言語モデルの名前と版，指示文，入力，出力，研究者による修正と選定は保存し，実験の期間中は更新しない．

### 3.5 収集したデータの集計

　提案手法で収集したデータは，記述ごと，質問項目ごとに集計できる．例えば「弱運転は静かです」という文について，「判断材料になった」の件数と，「もっと詳しく知りたい：使用した場面・条件」の件数を求められる．この集計は，どの記述にどの条件を補うよう使用経験者に依頼するかを決める材料になる．集計した件数が購入検討者全体の要求を代表するかは，利用者の多い環境でなければ評価できないので，本論文では扱わない．

## 4. 評価実験

### 4.1 目的と仮説

　評価実験の目的は，提案手法が，要求の種類ごとに，種類の水準と条件の水準のどこまで他者に伝わり，課題にどの程度の時間を要するかを，先行研究の反応と自由記述と比較することである．仮説は次のとおりである．

- 仮説1：書かれているが足りない要求の，種類の水準の再現率は，提案手法のほうが先行研究の反応より高い．
- 仮説2：書かれていない要求のうち質問項目にあるものの再現率について，提案手法は自由記述を下回らない．
- 仮説3：課題全体の所要時間は，提案手法のほうが自由記述より短い．

　仮説1の根拠は，構造化した観点を示すとフィードバックが具体的になるという報告［28］［29］である．先行研究の反応には種類を表す操作がないので，仮説1は，受け手が種類の選択肢を読み取れるかの確認と，差の大きさの推定に意味がある．次の差は，方向を仮定せずに推定する．書かれているが足りない要求における提案手法と自由記述の差（種類の水準と条件の水準のそれぞれ），適合率の差，提案手法と先行研究の反応の課題時間の差である．提案手法は条件の値を表さないので，条件の水準の差は選択式で失われる情報の大きさを示す．

### 4.2 実験計画

　提案手法，先行研究の反応，自由記述（レビューへのコメントと商品への質問）の三方式を参加者間で比較する．参加者は一つの方式だけを用い，2商品を前半と後半に1件ずつ閲覧する（図2）．商品の順序は参加者ごとに入れ替える．参加者は，ECサイトの利用頻度で層に分けたうえで，方式に無作為に割り当てる．参加者の属性（年代，ECサイトの利用頻度，レビューを読む頻度，対象商品と同じ種類の製品の使用経験）は5章に示す．

```mermaid
flowchart LR
  I["説明"] --> F["前半<br/>状況の文で要求を指定し，<br/>その人物の代わりに記録"]
  F --> R["5段階の評価<br/>とその理由"]
  R --> S["後半<br/>自分が購入する立場で記録"]
  S --> V["振り返り<br/>記録ごとの理由，<br/>気になった時点，重要さ"]
  V --> A["属性"]
```

図2　実験の手順
Fig. 2　Experimental procedure.

　前半では，要求を指定した状況の文を示し，その人物が購入の判断に用いた記述と，まだ分からないことを，回答する人に伝わるように記録してもらう．研究者だけが知る要求の一覧を正解にしないために要求を指定する．前半は，要求の言語化の一部を実験者が支援した条件である．後半では，自分が購入する立場で記録してもらい，記録ごとに理由，気になった時点，重要さを尋ねる．後半の結果は，候補にない要求と，候補を見た後に初めて気になったと報告された要求を探索するために用いる．課題時間は，前半の商品ページを表示した時刻から記録を確定した時刻までとし，画面を離れた時間も記録する．

### 4.3 指定要求と状況の文

　指定要求は1商品あたり8件とする．答えが書かれている要求2件は対照とし，再現率の分母に含めない．書かれているが足りない要求3件と，書かれていない要求3件（そのうち2件は質問項目にあり，1件はない）を再現率の分母とする．複数のレビューが矛盾する事柄と，記述の信頼性が争点になる事柄は選ばない．状況の文では，指定要求の対象の属性と条件を明示し，質問の形にだけはしない．質問の形で示すと，自由記述では書き写すだけになるためである．情報検索の利用者実験で用いられる simulated work task［33］は利用者の解釈を許す枠組みであるので，本論文は解釈の違いを採点の誤差に含めないよう，属性と条件を明示する．要求の種類は研究者以外が確認し，指定要求は質問項目を見ていない人が作成する．方式を知らない別の人が状況の文から書き出した要求が指定要求と対応することも確かめる．例を表4に示す．

表4　指定要求の例
Table 4　Examples of specified needs.

| 指定要求 | 要求の種類 | 種類の水準で必要な要素 | 条件の水準で加える要素 |
| --- | --- | --- | --- |
| 弱運転の音の大きさ | 答えが書かれている（対照） | 再現率には含めない | — |
| 寝室で就寝中に弱運転の音が気にならないか | 書かれているが足りない | 弱運転の音の記述と，使用した場面が欠けていること | 寝室，または就寝中 |
| 羽根の掃除の手間 | 書かれていない | 羽根と，掃除の手間 | — |

### 4.4 採点

　記録は二段階で採点する．まず受け手2名が，商品名，対象の文，記録だけを見て，何を求められていると受け取ったかを記述する．次に採点者2名が，元の記録と方式を伏せて，解釈が各指定要求に一致するかを判断し，指定要求に一致しない要求の数を数える．正解を知っている人が記録を対応付けられるかではなく，正解を知らない人に伝わったかを測定するためである．採点の主な規則を表5に示す．受け手2名の解釈はそれぞれ別の観測として扱う．採点者2名の不一致は，合議の前の一致度を報告したうえで合議により確定する．再現率は，指定要求のうち受け手の解釈が一致したものの割合とし，種類の水準と条件の水準で求める．適合率は，解釈に含まれる要求のうち指定要求に一致するものの割合とする．対照の2件への記録は，適切な肯定の反応，追加の要求の付与，記録なしに分けて方式ごとに報告する．

表5　採点の主な規則
Table 5　Main coding rules.

| 項目 | 規則 |
| --- | --- |
| 要求の最小単位 | 一つの対象の属性と，それに付く条件や詳しさの組 |
| 種類の水準 | 書かれているが足りない要求では，対象の記述と欠けている情報の種類が一致する．書かれていない要求では，対象の属性が一致する |
| 条件の水準 | 種類の水準の要素に加えて，条件の値が一致する．条件の値を含む解釈は種類の水準でも一致とする |
| 一部一致 | 対象だけが一致し，種類が欠ける．再現率では不一致に数え，件数を別に報告する |
| 指定外の要求 | 適合率の分母に加える．誤りとみなすのは前半の課題の中だけとする |
| 記録0件 | 再現率は0とし，適合率は定義しない |

### 4.5 質問紙

　前半の後に，先行研究［13］と同じ観点（表現しやすかったか，負担だったか，実際のECサイトでも使いたいか）を5段階で尋ね，それぞれの理由を任意で記述してもらう．先行研究は7段階で尋ねたので，数値は直接比べない．理由の問いは web probing［34］の方法に従う．記録ごとの理由は，回答の方向を決めつけない中立的な質問［35］の形式で尋ねる．属性の質問は最後に置く［36］．質問紙は予備調査で認知面接［37］にかけて修正する．

### 4.6 分析

　分析は仮説ごとに対象と対比を定める（表6）．方式の操作では表現できない組み合わせは，モデルに入れず件数を記述する．再現率の差はモデルから求めた確率の尺度での差とし，95%信頼区間をパラメトリック・ブートストラップで求める．各仮説は片側の有意水準2.5%で検定し，三つの p 値を Holm 法で調整する．非劣性の許容幅は，利用上許容できる損失から実験前に定める．選択式による書かれていない要求の全体の再現率は候補の網羅率を超えないので，網羅率とともに報告する．課題時間は，すべての指定要求の再現率と並べて示す．割り当てた全員の人数と方式ごとの完了率を報告し，前半を確定しなかった参加者を含める感度分析を行う．参加者数は，最小限意味のある差，基準の再現率，許容幅，指定要求と受け手による変動，脱落率を入力とするシミュレーションで定める［38］．

表6　仮説ごとの分析
Table 6　Analysis for each hypothesis.

| 仮説 | 分析の対象 | 対比と検定 | モデル |
| --- | --- | --- | --- |
| 仮説1 | 書かれているが足りない要求の，種類の水準の一致 | 提案手法−先行研究の反応．片側 | ロジスティック混合モデル．固定効果は方式，前半の商品，層，受け手．変量効果は参加者と指定要求 |
| 仮説2 | 書かれていない要求のうち質問項目にあるものの一致 | 提案手法−自由記述．片側の非劣性 | 仮説1と同じ形のモデル |
| 仮説3 | 課題時間 | 提案手法と自由記述の比．片側 | 対数をとった線形回帰．説明変数は方式，前半の商品，層 |

### 4.7 倫理的配慮

　参加者には実験の目的と手順，同意の撤回，謝礼，個人情報の扱いを説明し，同意を得る．実験は所属機関の倫理審査の手続を経て行う．

## 5. 結果

　（実験後に記述する．）

## 6. 考察

　（実験後に記述する．）

### 6.1 限界

　本論文の結果には次の限界がある．第一に，前半の要求は指定したものであり，潜在的な関心を取りこぼさずに受け取れることは示さない．第二に，書かれていない要求の再現率は候補の網羅率に上限を定められ，網羅率は課題の作り方によって変わる．第三に，受け手と採点者は記録の形式から方式を推測できる．受け手は2名で固定しており，広い受け手の集団への一般化はできない．第四に，記録ごとの理由は事後に組み立てた説明である［39］．第五に，参加者には記録を依頼したので，自発的に反応する人が増えるかは判断できない．第六に，提案手法は，立場に応じた選択肢，種類の選択，質問項目を同時に変えた方式であり，立場の区別そのものが効果の原因であることは示さない．第七に，結果は要求の伝達までにとどまり，使用経験者による補足や購入の改善は評価しない．

## 7. おわりに

　本論文では，購入検討者の立場に応じた選択式の反応を提案し，判断に用いた記述と三種類の要求を区別して表現できるようにする．評価実験では，その反応によって要求が種類の水準と条件の水準のどこまで他者に伝わり，課題にどの程度の時間を要するかを，先行研究の反応と自由記述と比較する．（結果の要約は実験後に記述する．）今後は，使用経験者の立場に応じた反応を設計し，両者の反応を用いて，欠けている記述を該当する条件の使用経験者に依頼する仕組みを評価する．

謝辞　（実験後に記述する．）

## 参考文献

- ［1］消費者庁：令和8年版 消費者白書（2026）．
- ［2］Nelson, P.: Information and Consumer Behavior, Journal of Political Economy, Vol.78, No.2, pp.311–329 (1970).
- ［3］Schermerhorn, V.: How Amazon Continues to Improve the Customer Reviews Experience with Generative AI, About Amazon（2023年8月14日）．<https://www.aboutamazon.com/news/amazon-ai/amazon-improves-customer-reviews-with-generative-ai>（2026年9月29日参照）．
- ［4］Amazon Japan：Amazonの生成AIを搭載した対話型ショッピングアシスタント Rufus（ルーファス），日本のすべてのお客様が利用可能に，About Amazon Japan．<https://www.aboutamazon.jp/news/retail/amazon-ai-shopping-assistant-rufus>（2026年9月29日参照）．
- ［5］Mudambi, S.M. and Schuff, D.: What Makes a Helpful Online Review? A Study of Customer Reviews on Amazon.com, MIS Quarterly, Vol.34, No.1, pp.185–200 (2010).
- ［6］Baek, H., Ahn, J. and Choi, Y.: Helpfulness of Online Consumer Reviews: Readers' Objectives and Review Cues, International Journal of Electronic Commerce, Vol.17, No.2, pp.99–126 (2012).
- ［7］Raoofpanah, I., Zamudio, C. and Groening, C.: Review Reader Segmentation Based on the Heterogeneous Impacts of Review and Reviewer Attributes on Review Helpfulness: A Study Involving ZIP Code Data, Journal of Retailing and Consumer Services, Vol.72, 103300 (2023).
- ［8］Belkin, N.J., Oddy, R.N. and Brooks, H.M.: ASK for Information Retrieval: Part I. Background and Theory, Journal of Documentation, Vol.38, No.2, pp.61–71 (1982).
- ［9］Dervin, B.: Sense-Making Theory and Practice: An Overview of User Interests in Knowledge Seeking and Use, Journal of Knowledge Management, Vol.2, No.2, pp.36–46 (1998).
- ［10］Danescu-Niculescu-Mizil, C., Kossinets, G., Kleinberg, J. and Lee, L.: How Opinions Are Received by Online Communities: A Case Study on Amazon.com Helpfulness Votes, Proc. WWW 2009, pp.141–150 (2009).
- ［11］Schmalz, M., Carter, M. and Lee, J.H.: It's Not You, It's Me: Identity, Self-Verification, and Amazon Reviews, The DATA BASE for Advances in Information Systems, Vol.49, No.2, pp.79–92 (2018).
- ［12］Taylor, R.S.: Question-Negotiation and Information Seeking in Libraries, College & Research Libraries, Vol.29, No.3, pp.178–194 (1968).
- ［13］佐々木海地，佐藤究：センテンス単位の選択式リアクションを用いたオンラインレビュー評価システムの提案，情報処理学会研究報告，Vol.2026-CN-127，No.7，pp.1–8（2026）．
- ［14］Diaz, G.O. and Ng, V.: Modeling and Prediction of Online Product Review Helpfulness: A Survey, Proc. ACL 2018, pp.698–708 (2018).
- ［15］Gamzu, I., Gonen, H., Kutiel, G., Levy, R. and Agichtein, E.: Identifying Helpful Sentences in Product Reviews, Proc. NAACL-HLT 2021, pp.678–691 (2021).
- ［16］Hu, M. and Liu, B.: Mining and Summarizing Customer Reviews, Proc. KDD 2004, pp.168–177 (2004).
- ［17］曽田颯人，白井清昭：商品レビューの複数の観点からの有用性の評価，言語処理学会第27回年次大会発表論文集，pp.518–522（2021）．
- ［18］屋比久博文，當間愛晃：レビューの多角的な有用性判別のための分析と分類モデルの構築，言語処理学会第30回年次大会発表論文集，pp.83–87（2024）．
- ［19］Habernal, I. and Gurevych, I.: Argumentation Mining in User-Generated Web Discourse, Computational Linguistics, Vol.43, No.1, pp.125–179 (2017).
- ［20］Chen, Z., Verdi do Amarante, D., Donaldson, J., Jo, Y. and Park, J.: Argument Mining for Review Helpfulness Prediction, Proc. EMNLP 2022, pp.8914–8922 (2022).
- ［21］Nayeem, M.T. and Rafiei, D.: On the Role of Reviewer Expertise in Temporal Review Helpfulness Prediction, Findings of the Association for Computational Linguistics: EACL 2023, pp.1684–1692 (2023).
- ［22］McAuley, J.J. and Yang, A.: Addressing Complex and Subjective Product-Related Queries with Customer Reviews, Proc. WWW 2016, pp.625–635 (2016).
- ［23］Kulkarni, A., Mehta, K., Garg, S., Bansal, V., Rasiwasia, N. and Sengamedu, S.H.: ProductQnA: Answering User Questions on E-Commerce Product Pages, Companion Proc. WWW 2019, pp.354–360 (2019).
- ［24］Gupta, M., Kulkarni, N., Chanda, R., Rayasam, A. and Lipton, Z.C.: AmazonQA: A Review-Based Question Answering Task, Proc. IJCAI-19, pp.4996–5002 (2019).
- ［25］Deng, Y., Zhang, W., Yu, Q. and Lam, W.: Product Question Answering in E-Commerce: A Survey, Proc. ACL 2023, pp.11951–11964 (2023).
- ［26］Aliannejadi, M., Zamani, H., Crestani, F. and Croft, W.B.: Asking Clarifying Questions in Open-Domain Information-Seeking Conversations, Proc. SIGIR 2019, pp.475–484 (2019).
- ［27］Vedula, N., Rokhlenko, O. and Malmasi, S.: Question Suggestion for Conversational Shopping Assistants Using Product Metadata, Proc. SIGIR 2024, pp.2960–2964 (2024).
- ［28］Luther, K., Tolentino, J.-L., Wu, W., Pavel, A., Bailey, B.P., Agrawala, M., Hartmann, B. and Dow, S.P.: Structuring, Aggregating, and Evaluating Crowdsourced Design Critique, Proc. CSCW 2015, pp.473–485 (2015).
- ［29］Xu, A., Rao, H., Dow, S.P. and Bailey, B.P.: A Classroom Study of Using Crowd Feedback in the Iterative Design Process, Proc. CSCW 2015, pp.1637–1648 (2015).
- ［30］Yuan, A., Luther, K., Krause, M., Vennix, S.I., Dow, S.P. and Hartmann, B.: Almost an Expert: The Effects of Rubrics and Expertise on Perceived Value of Crowdsourced Design Critiques, Proc. CSCW 2016, pp.1005–1017 (2016).
- ［31］Schuman, H. and Presser, S.: Questions and Answers in Attitude Surveys: Experiments on Question Form, Wording, and Context, Academic Press (1981).
- ［32］Rubin, E. and Benbasat, I.: Using Toulmin's Argumentation Model to Enhance Trust in Analytics-Based Advice Giving Systems, ACM Transactions on Management Information Systems, Vol.14, No.3, pp.1–28 (2023).
- ［33］Borlund, P.: The IIR Evaluation Model: A Framework for Evaluation of Interactive Information Retrieval Systems, Information Research, Vol.8, No.3, paper 152 (2003).
- ［34］Behr, D., Meitinger, K., Braun, M. and Kaczmirek, L.: Web Probing – Implementing Probing Techniques from Cognitive Interviewing in Web Surveys with the Goal to Assess the Validity of Survey Questions, GESIS Survey Guidelines, GESIS – Leibniz Institute for the Social Sciences (2017).
- ［35］Dervin, B. and Dewdney, P.: Neutral Questioning: A New Approach to the Reference Interview, RQ, Vol.25, No.4, pp.506–513 (1986).
- ［36］Dillman, D.A., Smyth, J.D. and Christian, L.M.: Internet, Phone, Mail, and Mixed-Mode Surveys: The Tailored Design Method, 4th ed., Wiley (2014).
- ［37］Willis, G.B.: Cognitive Interviewing: A Tool for Improving Questionnaire Design, Sage (2005).
- ［38］Lakens, D.: Sample Size Justification, Collabra: Psychology, Vol.8, No.1, 33267 (2022).
- ［39］Nisbett, R.E. and Wilson, T.D.: Telling More Than We Can Know: Verbal Reports on Mental Processes, Psychological Review, Vol.84, No.3, pp.231–259 (1977).
