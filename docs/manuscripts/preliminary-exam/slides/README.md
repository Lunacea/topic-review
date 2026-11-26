# 予備審査スライド

更新日：2026-11-26

　[スライドの構成案](../slides-outline.md)に沿って作成した予備審査のスライドである．本編39枚と付録13枚の計52枚，16:9．

- [編集用PowerPoint](preliminary-exam.pptx)
- [閲覧用PDF](preliminary-exam.pdf)

## 作り方

- 配色・書体・配置は，研究室の既存のスライド（[E15の論文紹介](../../../literature/slides/E15-dinosaurs/README.md)）に合わせた．背景`E8EDF3`，本文`263545`，強調`285F8F`，濃い面`173D5C`，書体はNoto Sans CJK JP．
- 節ごとにスライドマスター（`PRE_1`〜`PRE_9`，`PRE_Z`，`PRE_R`，`PRE_A`など）を定義し，節名，スライドの題名，主メッセージ，引用欄，ページ番号をマスターで共通に管理する．
- 図は修士論文の図（`../../thesis/figures/`）をそのまま使う．図14は(a)と(b)に分けた画像（`fig14a.png`，`fig14b.png`），付録の表1・表2は2つに分けた画像（`table1a.png`など）を使う．図12は，代表的な研究だけを残した簡略版をPowerPointの図形で作った．
- 文献はスライドで出現順に番号を付け直した（本編15件，付録7件）．文献の書誌は修士論文の参考文献（`thesis-refs.json`）から取る．
- 【要記入】【要確認】【要準備】は，予備審査までに埋める箇所である（表紙の氏名など，精度確認の結果，実装の画面，指示文，日程）．

## 再生成

```bash
npm install --prefix <作業用ディレクトリ> pptxgenjs@4.0.1
NODE_PATH=<作業用ディレクトリ>/node_modules node docs/manuscripts/preliminary-exam/slides/build.js
```

　修士論文の参考文献や図が変わった場合は，`thesis-refs.json`と図の画像を更新してから再生成する．
