"""研究2の参加者内比較の規模を試算する（D37・D38）．

二つの設計を比べる．
- sim: 購入検討者の半数が提案と自由記述，残りが提案と記述に結びつかない候補の選択を，別の商品で使う
- sim3: 購入検討者全員が三方式を三つの商品で使う
仮説4（課題時間）と仮説2（関連する記述はあるが不足する質問内容での優越）をHolm法で調整して検定し，
仮説3は提案と自由記述の差の95%信頼区間の半幅（中央値）を示す．持ち越しの影響は表さない．
仮定は予備調査前の暫定値であり，review_study.legacy.power の Scenario の分散の既定値を用いる．

実行：uv run --package review-study python study/scripts/power_within.py
"""
import math, numpy as np
from review_study.legacy.power import _fulfilled
from review_study.legacy.power import paired_upper
from review_study.legacy.power import holm
from review_study.legacy.power import Scenario
from review_study.legacy.power import ALPHA
def sim(n_half, k_ins=3, k_unw=3, p_P=0.55, p_F=0.55, p_C=0.40, time_ratio=0.75, reps=2000, seed=7, sc=Scenario()):
    rng=np.random.default_rng(seed); k=k_ins+k_unw
    owners=max(2, math.ceil(2*2*n_half*k/sc.answers_per_owner))
    # half A: P vs F ; half B: P vs C. Products differ -> separate need effects
    res={}
    out=[]
    for comp,p_c in (('F',p_F),('C',p_C)):
        buyer=rng.normal(0,sc.sd_buyer,(reps,n_half,1))
        needP=rng.normal(0,sc.sd_need,(reps,k)); needX=rng.normal(0,sc.sd_need,(reps,k))
        P=_fulfilled(rng,reps,n_half,[p_P]*k,needP,sc,owners,buyer)
        base=[p_c]*k_ins+[p_F if comp=='C' else p_c]*k_unw  # C only differs on insufficient needs
        X=_fulfilled(rng,reps,n_half,base,needX,sc,owners,buyer)
        out.append((comp,P,X))
    (_,P1,F),(_,P2,C)=out
    # H3 estimate: paired diff P-F over all needs
    d=P1.mean(axis=2)-F.mean(axis=2)
    half=1.96*d.std(axis=1,ddof=1)/math.sqrt(n_half)
    # H4 time paired (P vs F)
    own=rng.normal(0,sc.sd_log_time_buyer,(reps,n_half)); rest=math.sqrt(sc.sd_log_time**2-sc.sd_log_time_buyer**2)
    p_h4=paired_upper((own+rng.normal(0,rest,(reps,n_half)))-(own+rng.normal(math.log(time_ratio),rest,(reps,n_half))))
    # H2 paired on insufficient needs
    p_h2=paired_upper(P2[:,:,:k_ins].mean(axis=2)-C[:,:,:k_ins].mean(axis=2))
    rej=holm(np.stack([p_h2,p_h4],axis=1))
    return dict(buyers=2*n_half, owners=owners, H2=rej[:,0].mean(), H4=rej[:,1].mean(), H3_halfwidth=float(np.median(half)))
for pc in (0.40,0.45):
  for n in (8,10,12,15,20):
    r=sim(n,p_C=pc); print(f"p_C={pc} n_half={n} buyers={r['buyers']} owners={r['owners']} H2={r['H2']:.2f} H4={r['H4']:.2f} H3±={r['H3_halfwidth']:.3f}")

def sim3(n, k_ins=3, k_unw=3, p_P=0.55, p_F=0.55, p_C=0.40, time_ratio=0.75, reps=2000, seed=11, sc=Scenario()):
    rng=np.random.default_rng(seed); k=k_ins+k_unw
    owners=max(2, math.ceil(3*n*k/sc.answers_per_owner))
    buyer=rng.normal(0,sc.sd_buyer,(reps,n,1))
    mk=lambda base: _fulfilled(rng,reps,n,base,rng.normal(0,sc.sd_need,(reps,k)),sc,owners,buyer)
    P=mk([p_P]*k); F=mk([p_F]*k); C=mk([p_C]*k_ins+[p_F]*k_unw)
    d=P.mean(axis=2)-F.mean(axis=2); half=1.96*d.std(axis=1,ddof=1)/math.sqrt(n)
    own=rng.normal(0,sc.sd_log_time_buyer,(reps,n)); rest=math.sqrt(sc.sd_log_time**2-sc.sd_log_time_buyer**2)
    p_h4=paired_upper((own+rng.normal(0,rest,(reps,n)))-(own+rng.normal(math.log(time_ratio),rest,(reps,n))))
    p_h2=paired_upper(P[:,:,:k_ins].mean(axis=2)-C[:,:,:k_ins].mean(axis=2))
    rej=holm(np.stack([p_h2,p_h4],axis=1))
    return dict(owners=owners,H2=rej[:,0].mean(),H4=rej[:,1].mean(),H3=float(np.median(half)))
print('--- all three methods per buyer')
for pc in (0.40,0.45):
  for n in (12,16,20,24,30):
    r=sim3(n,p_C=pc); print(f"p_C={pc} buyers={n} owners={r['owners']} H2={r['H2']:.2f} H4={r['H4']:.2f} H3±={r['H3']:.3f}")
print('--- all three, k_ins=4,k_unw=2')
for n in (12,16,20,24,30):
    r=sim3(n,k_ins=4,k_unw=2); print(f"buyers={n} owners={r['owners']} H2={r['H2']:.2f} H4={r['H4']:.2f} H3±={r['H3']:.3f}")
