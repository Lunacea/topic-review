# 現行試作のシステム構成

更新日：2026-10-05

　図とデータモデルは現行試作の実装を示している．現在の提案では使用条件の説明を任意としているが，試作の研究1と研究2の回答者画面には最初の条件入力が残っている．提案どおりに改修済みとは扱わない．差は[実装状態](implementation-status.md)に記載している．

　予備調査と本実験に使用する試作の構成を示す．設計した手法，実装された機能，評価済みの効果を区別する．実装の状態は[実装の確認](implementation-status.md)にある．

<a id="section-1"></a>

## 全体の構成

　システムは，画面（FastAPI と Jinja2 のテンプレート），研究ごとの処理のモジュール，SQLite のデータベース，言語モデルへの接続からなります（図1）．画面で行う操作はすべてコマンドライン（`study`）からも行えます．実験の準備を手順として記録できるようにするためです．

```mermaid
flowchart LR
  subgraph USERS["利用者"]
    U1["購入検討者"]
    U2["使用経験者"]
    U3["研究者"]
  end
  subgraph WEB["画面（web/app.py，templates，static/app.js）"]
    P["/p 研究2 第一段階<br/>反応・質問の記録"]
    A["/a 研究2 第二段階<br/>質問への回答"]
    O["/o 研究1 第一段階<br/>使用経験者の反応"]
    J["/j 研究1 第二段階<br/>記述が使用条件に当てはまるかの判断"]
    R["/research 研究者の画面<br/>計画，招待，集計，CSV"]
    L["/rate /judge /interpret /code<br/>以前の設計の画面<br/>（質問項目の評定，参照判定，受け手の解釈，採点）"]
  end
  CLI["コマンドライン cli.py<br/>インポート，計画，招待，<br/>集計，エクスポート，study power"]
  subgraph CORE["処理のモジュール"]
    T["trial.py<br/>研究2の計画，記録，集計"]
    Q["requests.py<br/>質問の候補の推定"]
    AN["answer.py<br/>質問の割り付けと回答"]
    TG["targets.py<br/>言及，記述のないトピック，条件の語彙"]
    DG["digest.py<br/>要約とトピック"]
    OW["owner.py<br/>研究1の二つの段階"]
    AS["assess.py，reference.py<br/>既存の記述に答えがあるかの判定"]
    GN["generate.py<br/>質問項目の草案の生成"]
    PW["power.py<br/>規模と検出力のシミュレーション"]
    IN["ingest.py，textseg.py，index.py<br/>素材のインポートと区間の分割"]
    EX["export.py<br/>CSV と ZIP のエクスポート"]
  end
  subgraph LLM["言語モデル"]
    LC["llm.py，prompts.py，schemas.py<br/>呼び出し，指示文の版，出力の検証"]
    AD["adapters<br/>ollama.py，offline.py"]
    SV["Ollama 互換のサーバ<br/>既定：qwen3:8b，bge-m3"]
  end
  DB[("SQLite（db.py）<br/>study.db，版14<br/>記録の表は更新と削除を拒否する")]
  U1 --> P
  U2 --> A
  U2 --> O
  U1 --> J
  U3 --> R
  U3 --> CLI
  P --> T
  A --> AN
  O --> OW
  J --> OW
  R --> T
  R --> OW
  T --> Q
  T --> TG
  T --> DG
  AN --> T
  CLI --> T
  CLI --> AN
  CLI --> OW
  CLI --> IN
  CLI --> EX
  CLI --> PW
  Q -. "inference が model のとき" .-> LC
  DG -. "要約の草案" .-> LC
  AS --> LC
  AS -. "関連する記述の検索（index.py の埋め込み）" .-> AD
  GN --> LC
  CLI --> GN
  CLI --> AS
  CLI --> DG
  LC --> AD --> SV
  T --> DB
  AN --> DB
  OW --> DB
  TG --> DB
  IN --> DB
  EX --> DB
  LC -. "呼び出しの記録（llm_run）" .-> DB
```

<a id="figure-1"></a>

図1　システムの全体の構成

　表1に，構成の要点を示します．

<a id="table-1"></a>

表1　構成の要点

| 部分 | 要点 |
| --- | --- |
| 画面 | サーバ側で表示を生成します．JavaScript は，ページを再読み込みせずに一部を置換することと，操作の時刻を送信することだけに使用します．JavaScript がない環境でも，通常のフォームの送信として同様に動作します |
| 保存 | 記録は追加と取り消しを行の追加で表し，更新と削除は SQLite のトリガーで拒否します．版の異なるデータベースのファイルは開きません |
| 実験の画面の固定 | 商品ページの内容（レビュー，要約，言及，記述のないトピック，語彙，画面の設定）は，計画を作成した時点で snapshot に固定します．実施中に素材を修正しても，その実験の画面は変わりません |
| 言語モデル | 接続先とモデルは環境変数（`STUDY_PROVIDER`，`STUDY_BASE_URL`，`STUDY_CHAT_MODEL` など）だけで切り替えます．失敗しても別のモデルへ自動では切り替えません．呼び出しは，採用しなかった出力も含めて `llm_run` に記録します |
| 言語モデルを使用する箇所 | 要約とトピックの草案（`digest.py`），質問項目の草案（`generate.py`），既存の記述に答えがあるかの判定（`assess.py`．関連する記述は `index.py` の埋め込みで検索する），質問の候補の推定（`requests.py`）の四つです．参加者の操作中に呼び出されうるのは，推定の方式が `model` の計画での質問の候補の推定だけです．要約と質問項目の草案は，研究者が確認してから画面に表示します |
| 質問の候補の推定 | 規則による方式（`template`）では言語モデルを呼び出しません．言語モデルによる方式（`model`）で使用できない出力が返ったときは規則の候補を使用し，実際に使用した方式を `fallback:理由` として記録します |
| 研究者の画面 | 合言葉で閉じます．既定の合言葉は `review-study` で，参加者と同じサーバで運用する場合は `STUDY_RESEARCH_TOKEN` で変えます（空にすると誰でも開けます）．実験ごとに手順・研究の論理・締め切りを示し，締め切るまで条件の比較を表示しません（D54） |
