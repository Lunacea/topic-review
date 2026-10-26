# arXiv版と学会・論文誌掲載版の照合

確認日：2026-10-26（日本時間）

　arXivは公開場所であり，そのリンクだけで査読の有無を判断しない．題名・著者・版の履歴と掲載先の記録を照合し，掲載版が特定できる場合はその書誌を基本にする．登録年と発表年の前後は文献ごとに確認する．同じ研究の版や短報・拡張版を独立した証拠として数えない．

## 照合した11文献

表1　arXivへの参照と掲載版の対応

| 文献 | arXivへの参照 | 掲載先の確認と扱い |
| --- | --- | --- |
| [E09](../notes/E09.md) | [1908.04364](https://arxiv.org/abs/1908.04364) | [IJCAI 2019](https://www.ijcai.org/proceedings/2019/694)の掲載版を維持 |
| [E11](../notes/E11.md) | [1512.06863](https://arxiv.org/abs/1512.06863)（2015） | [WWW 2016の掲載PDF](https://archives.iw3c2.org/www2016/WWW2016-Proceedings/proceedings/p625.pdf)を取得．引用年は2016 |
| [E12](../notes/E12.md) | [2405.01738](https://arxiv.org/abs/2405.01738) | [SIGIR 2024](https://doi.org/10.1145/3626772.3661371)の書誌を維持．著者機関から掲載版PDFを取得 |
| [E56](../notes/E56.md) | [2303.00923](https://arxiv.org/abs/2303.00923) | [Findings of EACL 2023](https://aclanthology.org/2023.findings-eacl.125/)の掲載版を取得．arXivだけの参照先を補った |
| [E58](../notes/E58.md) | [1907.06554v1](https://arxiv.org/abs/1907.06554v1) | [SIGIR 2019](https://doi.org/10.1145/3331184.3331265)の掲載情報を維持．読んだ本文は保存したarXiv v1と明記 |
| [E65](../notes/E65.md) | [2403.03952v1](https://arxiv.org/abs/2403.03952v1)（2024），[v2](https://arxiv.org/abs/2403.03952v2)（2026） | [ACL 2026](https://aclanthology.org/2026.acl-long.147/)の掲載版を取得．題名・著者・主な評価が変更されているため，v1と掲載版の双方を保存 |
| [N01](../notes/N01.md) | [2603.07070](https://arxiv.org/abs/2603.07070)（2026） | [SIGDIAL 2024](https://aclanthology.org/2024.sigdial-1.37/)の掲載版を維持．学会発表後にarXivへ登録された例 |
| [N02](../notes/N02.md) | [1610.08095](https://arxiv.org/abs/1610.08095) | arXivにICDM 2016採択の記載あり．[著者公開の会議本文](https://cseweb.ucsd.edu/~jmcauley/pdfs/icdm16c.pdf)と既存のICDM書誌を維持 |
| [N10](../notes/N10.md) | [2111.13463v2](https://arxiv.org/abs/2111.13463v2)（2025） | [ACM ToRS 2024](https://doi.org/10.1145/3629981)の掲載版を維持．旧短報E14との関係も別の証拠として重複計上しない |
| [E33](../notes/E33.md) | [2210.15723v1](https://arxiv.org/abs/2210.15723v1) | 今回の題名・著者検索と版の履歴では対応する掲載版を同定できず．未発表とは断定しない |
| [E38](../notes/E38.md) | [2506.13313v1](https://arxiv.org/abs/2506.13313v1) | 今回の題名・著者検索と版の履歴では対応する掲載版を同定できず．未発表とは断定しない |

　E33・E38の検索では題名，著者と学会・論文誌を組み合わせて照会した．別題名での掲載や索引への未反映は除外できていない．未確認の掲載版の不存在を結論付けない．今回の版の照合だけで，全方法・結果の確認範囲を引き上げない．

## E65の変更

　2024年のv1は6著者の「Bridging Language and Items for Retrieval and Recommendation」である．2026年の掲載版はFuを含む7著者で，題名末尾に「Benchmarking LLMs as Semantic Encoders」が追加されている．書誌はACLの論文集第1巻，pp.3251–3265，DOI: 10.18653/v1/2026.acl-long.147へ更新した．

　v1のBLaIRモデルの提案と，掲載版の意味表現モデルを比較するベンチマークを同じ結果として置き換えない．Amazon Reviews 2023の出典には掲載版を基本にし，試作のデータ配布ファイルと取得時点は別に記録する．詳細は[ノートE65](../notes/E65.md)にある．

　PDFの取得状況と未取得の文献は[本文の取得記録](fulltext-status.md)にある．2026-10-02の精査記録は当時の版・確認範囲として保持する．

## N28の草稿と掲載版

　2026-10-26にJMR掲載版を大学リポジトリから取得した．題名・著者・DOIを照合し，購入前の判定83%，中立の判定90%，小売サイトによる回答約80%を掲載版p.746で再確認した．トピックの表は草稿の表3から掲載版の表2へ変わっている．全文の差分やWeb Appendixの照合は未実施である．詳細は[ノートN28](../notes/N28.md)に集約した．
