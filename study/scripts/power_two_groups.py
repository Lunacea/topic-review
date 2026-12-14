"""研究2の第一の群（提案と自由記述）の規模を試算する（D42）．

購入検討者は提案と自由記述を2商品で使う．使用経験者20人が一人12件まで回答する前提で，
1商品で回答を得る質問内容の数を購入検討者の人数に応じて減らし，必要な回答数を約240件に保つ．
仮説4（課題時間）は片側2.5%の対応のある t 検定で近似した検出力を，
仮説3は提案と自由記述の差の95%信頼区間の半幅（中央値）を示す．持ち越しの影響は表さない．
仮定は予備調査前の暫定値であり，review_study.legacy.power の Scenario の分散の既定値を用いる．

実行：uv run --package review-study python study/scripts/power_two_groups.py
"""
import math, numpy as np
from review_study.legacy.power import _fulfilled
from review_study.legacy.power import paired_upper
from review_study.legacy.power import Scenario
sc=Scenario()
def run(n, k=6, answered=6, p=0.55, reps=2000, seed=3):
    rng=np.random.default_rng(seed); owners=20
    buyer=rng.normal(0,sc.sd_buyer,(reps,n,1))
    P=_fulfilled(rng,reps,n,[p]*k,rng.normal(0,sc.sd_need,(reps,k)),sc,owners,buyer)[:,:,:answered]
    F=_fulfilled(rng,reps,n,[p]*k,rng.normal(0,sc.sd_need,(reps,k)),sc,owners,buyer)[:,:,:answered]
    d=P.mean(axis=2)-F.mean(axis=2); half=1.96*d.std(axis=1,ddof=1)/math.sqrt(n)
    own=rng.normal(0,sc.sd_log_time_buyer,(reps,n)); rest=math.sqrt(sc.sd_log_time**2-sc.sd_log_time_buyer**2)
    p4=paired_upper((own+rng.normal(0,rest,(reps,n)))-(own+rng.normal(math.log(0.75),rest,(reps,n))))
    return (p4<=0.025).mean(), float(np.median(half)), n*2*answered
for n,a in [(20,6),(30,4),(40,3),(30,6)]:
    h4,h3,q=run(n,answered=a); print(f"buyers={n} answered/product={a} answers_needed={q} owners@12={math.ceil(q/12)} H4={h4:.2f} H3±={h3:.3f}")
