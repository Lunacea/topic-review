# 実験準備と購入検討者の処理フロー

更新日：2026-10-05

　図とデータモデルは現行試作の実装を示している．現在の提案では使用条件の説明を任意としているが，試作の研究1と研究2の回答者画面には最初の条件入力が残っている．提案どおりに改修済みとは扱わない．差は[実装状態](implementation-status.md)に記載している．

　研究者による準備，商品ページの提示，反応の記録と質問の作成を示す．回答と研究1の処理は[回答・判断のフロー](answer-flow.md)にある．

<a id="section-4-1"></a>

## 研究者の準備からエクスポートまで

　研究2の実験は，図1の順に準備して実施します．括弧内はコマンドラインの操作です．要約と質問項目は言語モデルで草案を生成できますが，研究者が確認してからインポートします．

```mermaid
flowchart TB
  I["素材をインポートする<br/>（study import）"] --> M["言及と記述のないトピック，条件の語彙をインポートする<br/>（study mentions，study vocab）"]
  I --> D["要約とトピックを生成し，確認してインポートする<br/>（study digest generate / import / show）"]
  I --> G["質問項目を生成し，確認して公開する<br/>（study generate，study publish）"]
  I --> SC["購入検討者の状況説明と事前に設定した質問内容をインポートする<br/>（study scenario）"]
  M --> PL["計画を作成する．商品ページの内容を snapshot に固定する<br/>（study plan create．画面の設定：対象の単位，追加できる情報，確認，推定の方式）"]
  D --> PL
  G --> PL
  SC --> PL
  PL --> IV["招待を作成する<br/>購入検討者：study plan invites（層ごと，方式と商品の順をそろえる）<br/>使用経験者：study answer invites（商品ごと）"]
  IV --> SV["画面を起動する（study serve）"]
  SV --> S1["第一段階：購入検討者が /p で記録する"]
  S1 --> S2["第二段階：使用経験者が /a で質問に回答する"]
  S2 --> EX["エクスポートする<br/>requests.csv，answers.csv，参加者ごとの集計（study compare），<br/>ZIP（study export）"]
  EX --> SC3["第三段階：採点者がエクスポートした表で採点する"]
```

<a id="figure-1"></a>

図1　研究者の準備からエクスポートまで

<a id="section-4-2"></a>

## 購入検討者のセッションの段階

　購入検討者のセッションは，図2の段階を順に進みます．保存する操作は，いまの段階と方式に合っているかをサーバ側で確認します．前半を確定したあとは，前半には記録できません．

```mermaid
stateDiagram-v2
  [*] --> intro: 招待コードを入力する（POST /p）
  intro --> task1: 説明を読む
  task1 --> rating: 前半を確定する（購入検討者の状況説明で指定した知りたい情報）
  rating --> task2: 記録のしかたを5段階で評価する
  task2 --> recall: 後半を確定する（自分の関心）
  recall --> reflection: 知りたかったことを書き出す
  reflection --> profile: 記録ごとの理由に回答する
  profile --> done: 属性に回答する
  done --> [*]
```

<a id="figure-2"></a>

図2　購入検討者のセッションの段階

<a id="section-4-3"></a>

## 反応から質問を生成する処理

　購入検討者が言及に「もっと詳しく知りたい」を付与してから，質問が確定するまでの処理を図3に示します．画面のフォームは通常の送信として実装し，JavaScript（`static/app.js`）があるときは，送信の結果のページから特定の領域だけを置換します．

```mermaid
sequenceDiagram
  actor B as 購入検討者
  participant JS as ブラウザ（app.js）
  participant W as web/app.py
  participant T as trial.py
  participant Q as requests.py
  participant L as llm.py（model のときだけ）
  participant DB as SQLite
  B->>JS: 言及を押し，「もっと詳しく知りたい」を押す
  JS->>W: POST /p/task/1/buyer-detail（target，任意で場合と情報の形）
  W->>T: set_buyer_detail
  T->>T: 段階と方式を確認し，場合の値が語彙にあるかを確認する
  T->>DB: trial_record を追加（反応と追加した情報）
  T->>Q: candidates_for（反応，言及のトピックと文脈，場合，情報の形）
  alt 推定の方式が template
    Q-->>T: 規則による候補（三つまで）
  else 推定の方式が model
    Q->>L: 候補を生成させる（指示文の版，出力の形式を指定）
    L->>DB: llm_run を追加（採用しなかった出力も記録する）
    L-->>Q: 候補
    Q->>Q: 入力にない場合の値を含む候補を除外する．使用できなければ規則の候補にする
    Q-->>T: 候補と，実際に使用した方式（model か fallback:理由）
  end
  T->>DB: request を追加（確認する計画では origin = pending）
  W-->>JS: 303 /p/task/1（反応した言及の位置へ戻す）
  JS->>W: GET /p/task/1
  W-->>JS: 新しいページ
  JS->>B: 記録の欄と候補のカードだけを置換する（開いていたカードは開いたまま）
  opt 購入検討者が確認する（任意）
    B->>JS: 候補を選択するか，「どれでもない」を選択して短く記述する
    JS->>W: POST /p/task/1/request
    W->>T: confirm_request
    T->>DB: request を追加（origin = confirmed か own_text）
  end
  B->>W: POST /p/task/1/confirm（前半を確定）
  W->>T: confirm_task
  T->>DB: 確認していない質問に，先頭の候補を使用した request を追加（origin = unconfirmed）
  W-->>B: 次の段階（記録のしかたの評価）へ
```

<a id="figure-3"></a>

図3　反応から質問を生成する処理

　汎用の反応では，「詳細希望」と「難解／不自然」を付与した時点で，同じ推定で候補を一つ生成し，確認せずに質問にします（origin = inferred）．自由記述では，記述した質問をそのまま質問にします（origin = written）．

　「判断材料になった」は記録するだけで質問を生成しない．未掲載のトピックを選択した場合は，トピックと商品情報から候補を生成する．図3は原文のある記述に対する処理であり，未掲載のトピックへの入力を原文への反応として扱わない．実際に提示する質問は確認後の質問文または未確認の先頭候補である．
