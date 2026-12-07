# -*- coding: utf-8 -*-
"""形态警报（晨报合成 D2 段）：地板型破位 / 天花板突破的一级警报
python3 alert.py <stock-feed 目录> <输出目录>
输出：<输出目录>/alerts.json、alert_<代码>.png、alert_summary.txt

规则（LMY 2026-12-07 定稿；改动前后都要跑 test_alert.py）
- 触点 = 针尾（最低价 / 最高价）；地板 = 触点里最深的那根针；破位 / 突破看收盘
- 加密（bars.json 里 -USD）：双向。K=7，回看 730，触点间隔 ≥15，跨度 ≥45，7% 内归簇，
  离 2 年高点 ≥25%，SMA24 ≤ SMA55×1.03 且收盘 ≤ SMA55×1.05；
  下跌另要求 200 日线 30 天斜率 <0；上涨 = 价格倒数序列跑同一套、不看 200 日线，
  突破确认失败后 10 天内再收盘站上可重新确认一次（规则 A）。一级：BTC 7%，其他 8%
- 股票（其余）：只看上涨（美股上涨 v2）。K=5，回看 500，间隔 ≥6，跨度 ≥32，一级 5%，
  另加三项过滤：200 日线 30 天跌幅 ≤1%、近 120 根内触点跨度 ≥20、55 日线 20 根涨幅 ≤6%；不加规则 A
- 确认：之后三天里两天收在外侧，第二天容忍 1%
- 显示：持续中的警报每天都显示；破位 / 突破确认后显示到回踩挂单期结束（第 7 天）
- 推送（push=true）：首次进入、离开 ≥3 天后重新进入、收盘跌破 / 站上、确认成功 / 失败、规则 A 二次站上 / 作废
- 执行：破位收盘进 1/3；地板 ×0.98–1.01 挂 2/3（1–7 天）；止损 地板 ×1.06（上涨版镜像）
- 走势预测：加密下跌 = 9 个认可破位案例；股票上涨 = 27 个认可突破案例（INTC 13 + NVDA 14）；
  加密上涨 = 加密下跌案例镜像、幅度 ×50%（暂无认可的加密上涨案例）
- 谢林点（LMY 2026-12-07）：地板下方 / 天花板上方 3% 以内若有整数档（100、200…1000、2000…10万、20万…100万，
  不含 1500 这类半档），在地板 / 天花板价右侧标 [谢林 X]；只做标注，不影响任何判断
"""
import json, math, os, sys, datetime as dt
import numpy as np

PC = dict(TOL=0.07, NMIN=2, SPAN=45, LOOK=730, DDPEAK=0.75, MAXPIERCE=5, K=7, MINGAP=15)   # 加密
PU = dict(TOL=0.07, NMIN=2, SPAN=32, LOOK=500, DDPEAK=0.75, MAXPIERCE=5, K=5, MINGAP=6)    # 股票
TH_CRYPTO, TH_CRYPTO_DEF, TH_STOCK = {"BTC": 0.07}, 0.08, 0.05
UP2 = dict(MA200_MIN=-1.0, RECWIN=120, RECSPAN=20, MA55_MAX=6.0)
GAP_OUT, WIN, REARM, LEAD, RETEST = 3, 45, 10, 3, 7
MIN_BARS = 280
SCH = 0.03      # 谢林点：地板下方 / 天花板上方 3% 以内的整数档，只做标注，不影响规则
CASES = json.loads(r'''{"crypto_down":[{"id":"BTC 2014-09-28","close":[0.9821,0.979,1.0232,1.0069,0.9803,0.9386,0.8535,0.8464,0.8597,0.876,0.9307,0.9524,0.9442,0.9471,0.9893,1.0272,1.0554,1.0322,1.0046,1.0038,1.0219,1.0139,0.9974,1.0094,0.9996,0.9345,0.9389,0.9123,0.9293,0.9157,0.9293],"ext":0.7195,"day":7},{"id":"BTC 2015-01-03","close":[0.9246,0.8656,0.9076,0.9639,0.9036,0.8734,0.8768,0.7443,0.562,0.6918,0.6821,0.6547,0.6946,0.7093,0.6907,0.7448,0.7675,0.7661,0.817,0.8371,0.901,0.8655,0.774,0.7731,0.7507,0.7112,0.7441,0.7819,0.7475,0.7443,0.7109],"ext":0.4997,"day":8},{"id":"BTC 2018-11-16","close":[0.9836,0.9788,0.9847,0.8539,0.7928,0.8106,0.76,0.7688,0.6839,0.7106,0.6717,0.6739,0.7417,0.7471,0.7028,0.7287,0.7237,0.6755,0.6872,0.6556,0.6102,0.5919,0.5932,0.6166,0.597,0.5879,0.5991,0.5743,0.5607,0.5586,0.5615],"ext":0.5489,"day":29},{"id":"BTC 2020-03-12","close":[0.8348,0.9702,0.8995,0.9324,0.8746,0.9239,0.9379,1.0717,1.0797,1.076,1.0115,1.1247,1.173,1.1613,1.1717,1.1059,1.0846,1.0229,1.1121,1.1149,1.1553,1.1816,1.1711,1.1925,1.1779,1.2748,1.2517,1.2802,1.2667,1.1929,1.196],"ext":0.6578,"day":1},{"id":"BTC 2022-05-18","close":[0.9969,1.0526,1.0137,1.0222,1.0517,1.0106,1.0295,1.0256,1.0138,0.9939,1.0079,1.023,1.1017,1.104,1.0347,1.0572,1.0311,1.0368,1.0387,1.0892,1.0806,1.0486,1.0453,1.01,0.9868,0.9226,0.7807,0.7685,0.784,0.7083,0.7106],"ext":0.6118,"day":31},{"id":"BTC 2022-06-12","close":[0.9953,0.8422,0.8291,0.8458,0.7641,0.7666,0.7105,0.7706,0.7706,0.7762,0.7486,0.7906,0.7954,0.8049,0.7879,0.7769,0.7596,0.7537,0.7469,0.7221,0.7211,0.7234,0.7579,0.7556,0.7702,0.8099,0.8088,0.8087,0.7814,0.7477,0.7239],"ext":0.66,"day":6},{"id":"BTC 2022-11-09","close":[0.9061,1.0016,0.9714,0.9567,0.9293,0.9458,0.9618,0.9482,0.9499,0.9504,0.9504,0.9265,0.8981,0.9234,0.9448,0.9446,0.9402,0.9366,0.9349,0.9226,0.9357,0.9767,0.9661,0.9727,0.9609,0.9734,0.9655,0.9725,0.9581,0.9802,0.9747],"ext":0.8807,"day":12},{"id":"BTC 2026-02-04","close":[0.982,0.8443,0.9473,0.93,0.9439,0.9413,0.9239,0.9003,0.8895,0.9241,0.9371,0.9238,0.9246,0.906,0.892,0.8993,0.9129,0.9123,0.9079,0.8678,0.8597,0.9125,0.9057,0.8841,0.8989,0.8828,0.9238,0.9172,0.9753,0.9515,0.9142],"ext":0.8053,"day":2},{"id":"ETH 2018-08-08","close":[0.996,1.0179,0.9297,0.8901,0.8907,0.7952,0.7801,0.7877,0.8046,0.8896,0.8241,0.8389,0.7579,0.7879,0.7588,0.7733,0.7879,0.7777,0.7685,0.8061,0.8278,0.8081,0.7954,0.7885,0.8286,0.8277,0.81,0.7994,0.6403,0.6436,0.603],"ext":0.4688,"day":35}],"us_up":[{"id":"INTC 1996-08-02","close":[1.0048,0.9968,1.0191,1.0508,1.0303,1.051,1.0478,1.0239,1.0431,1.0431,1.0335,1.0303,1.0144,1.0239,1.059,1.0415,1.0367,1.0399,1.0367,1.0383,1.0183,1.0415,1.0494,1.0287,1.0367,1.0654,1.0758,1.0845,1.0893,1.1244,1.1308],"ext":1.4561,"day":51,"full":true},{"id":"INTC 1996-09-09","close":[1.003,1.0128,1.021,1.0255,1.0586,1.0646,1.1321,1.1486,1.1652,1.1697,1.1502,1.1592,1.1682,1.1697,1.1637,1.1464,1.1502,1.1892,1.1952,1.2215,1.2583,1.2207,1.2117,1.1997,1.2658,1.2928,1.3348,1.3529,1.3303,1.3213,1.2943],"ext":1.5541,"day":60,"full":true},{"id":"INTC 1997-05-27","close":[1.0261,1.0129,0.9925,0.9182,0.9076,0.8788,0.8636,0.8675,0.8848,0.9045,0.8799,0.8939,0.8706,0.8773,0.8924,0.9072,0.8883,0.8875,0.8894,0.8799,0.897,0.889,0.8708,0.8621,0.8595,0.8428,0.8667,0.8784,0.8932,0.9068,0.925],"ext":1.2364,"day":50,"full":true},{"id":"INTC 1998-11-11","close":[1.0165,1.0067,1.0172,1.0478,1.0637,1.0772,1.1066,1.0987,1.1134,1.0827,1.076,1.0784,1.0551,1.1275,1.1134,1.0735,1.1403,1.1661,1.1771,1.1685,1.1238,1.1415,1.0938,1.1366,1.1189,1.1458,1.1765,1.2028,1.1673,1.2255,1.2255],"ext":1.4087,"day":46,"full":true},{"id":"INTC 2000-01-11","close":[1.0021,1.0196,1.0175,1.1515,1.1411,1.118,1.0684,1.0943,1.1041,1.1348,1.0782,1.0964,1.0503,1.1054,1.1334,1.118,1.1641,1.1704,1.206,1.2158,1.169,1.2025,1.183,1.2277,1.2514,1.1976,1.2291,1.1774,1.1927,1.2186,1.2765],"ext":1.6243,"day":49,"full":true},{"id":"INTC 2011-10-24","close":[1.0092,1.0108,1.0137,1.0313,1.0252,1.0071,0.9808,0.9788,0.9932,0.9743,0.9964,1.0157,0.9784,0.9874,1.0198,1.0108,1.0399,1.0235,0.9989,0.9969,0.9673,0.9538,0.9316,0.9328,0.9628,0.9677,1.0223,1.0227,1.0112,1.0264,1.0404],"ext":1.0863,"day":60,"full":true},{"id":"INTC 2014-06-06","close":[1.0151,1.0058,1.0177,1.0065,1.0076,1.0764,1.0814,1.0793,1.0786,1.0843,1.0883,1.0894,1.0991,1.1128,1.1092,1.1146,1.1135,1.1164,1.1164,1.1222,1.1182,1.1095,1.1132,1.1265,1.1261,1.1348,1.1427,1.2486,1.2144,1.2144,1.2274],"ext":1.2685,"day":54,"full":true},{"id":"INTC 2017-10-02","close":[1.0153,1.0242,1.0231,1.0281,1.0307,1.0367,1.0312,1.0221,1.0192,1.0317,1.0341,1.0349,1.0468,1.0427,1.0515,1.0619,1.065,1.0606,1.0754,1.1547,1.154,1.1831,1.2148,1.225,1.2052,1.2146,1.2166,1.2146,1.2042,1.1854,1.1899],"ext":1.239,"day":56,"full":true},{"id":"INTC 2019-12-26","close":[1.0039,1.0082,1.0005,1.0044,1.021,1.0086,1.0057,0.9889,0.9896,0.9951,0.9891,1.0,0.9973,0.9891,1.0012,1.0002,1.0161,1.0527,1.0626,1.149,1.1024,1.1296,1.1131,1.1155,1.0728,1.0811,1.0985,1.1301,1.1259,1.1079,1.1141],"ext":1.1628,"day":19,"full":true},{"id":"INTC 2025-08-15","close":[1.0276,0.99,1.059,0.9849,0.9833,1.0377,1.0272,1.0188,1.0397,1.0431,1.0188,1.013,1.0042,1.0297,1.0247,1.0243,1.0226,1.0364,1.0297,1.0075,1.0364,1.0573,1.0418,1.2791,1.2377,1.2033,1.2276,1.3063,1.4222,1.4854,1.4427],"ext":1.7774,"day":51,"full":true},{"id":"INTC 2025-09-18","close":[1.1096,1.0737,1.0439,1.065,1.1332,1.2338,1.2886,1.2515,1.2178,1.3045,1.3539,1.3368,1.3281,1.3492,1.3586,1.3721,1.3201,1.351,1.2933,1.3485,1.3372,1.3434,1.3829,1.3837,1.3401,1.3851,1.3895,1.4352,1.5074,1.5005,1.4577],"ext":1.5978,"day":53,"full":true},{"id":"INTC 2026-01-13","close":[1.0142,1.0449,1.0363,1.0071,1.0414,1.1635,1.165,0.9666,0.9113,0.9421,1.0462,1.0436,0.9966,1.0468,1.0562,1.0423,1.0346,1.085,1.0775,1.0108,1.0357,0.9968,1.0035,0.9904,0.975,0.9569,0.946,0.9357,0.9891,1.0054,0.975],"ext":1.3595,"day":60,"full":true},{"id":"INTC 2026-04-08","close":[1.0797,1.1304,1.1425,1.1938,1.1687,1.1894,1.2546,1.2546,1.2033,1.2136,1.1954,1.2231,1.5117,1.5566,1.548,1.7353,1.7304,1.8245,1.7542,1.9808,2.0698,2.0077,2.2879,2.3707,2.209,2.2031,2.1233,1.9921,1.9811,2.0293,2.1788],"ext":2.6071,"day":57,"full":true},{"id":"NVDA 2001-05-01","close":[1.035,1.0113,1.0068,1.0207,1.0665,0.9893,0.943,0.9113,0.888,0.8956,0.9277,0.9715,0.9886,0.9807,1.025,1.0557,1.0467,1.0622,1.042,0.9993,0.9807,0.9728,1.0267,1.0108,1.0639,1.0684,1.1288,1.0994,1.0673,1.1028,1.0658],"ext":1.1364,"day":16,"full":true},{"id":"NVDA 2001-11-06","close":[1.0118,1.0126,0.995,1.064,1.0926,1.0836,1.0534,1.059,1.0498,1.0268,0.998,0.9852,0.999,1.0704,1.0818,1.0272,1.0722,1.0928,1.0762,1.1628,1.2566,1.2368,1.199,1.211,1.2544,1.2934,1.2562,1.3128,1.36,1.325,1.2888],"ext":1.4532,"day":40,"full":true},{"id":"NVDA 2005-02-18","close":[1.0187,1.0317,0.9982,1.0245,1.0393,1.0447,1.0422,1.0115,0.9978,0.9935,1.0036,0.9528,0.9279,0.9276,0.9067,0.9323,0.9135,0.898,0.889,0.871,0.9009,0.8847,0.9038,0.9056,0.8955,0.8757,0.8757,0.8562,0.8479,0.8429,0.8281],"ext":1.0667,"day":6,"full":true},{"id":"NVDA 2005-08-12","close":[1.0118,1.0375,1.0199,1.0199,0.9936,0.9865,0.9784,0.9848,0.9855,0.9922,0.977,0.9787,1.0139,1.0365,1.0368,1.0199,1.0284,1.0611,1.0736,1.0875,1.0838,1.1166,1.103,1.1226,1.1233,1.1074,1.1291,1.1193,1.0892,1.1051,1.1142],"ext":1.2145,"day":36,"full":true},{"id":"NVDA 2009-07-23","close":[1.0492,1.046,1.0508,1.0525,1.0315,1.0395,1.0436,1.0718,1.0791,1.0815,1.0589,1.1065,1.0702,1.0452,1.0839,1.1162,1.0831,1.0379,1.0759,1.0638,1.1057,1.1243,1.0928,1.1025,1.1154,1.1308,1.1889,1.1719,1.1324,1.1485,1.1759],"ext":1.3382,"day":37,"full":true},{"id":"NVDA 2014-02-13","close":[1.0272,1.0598,1.0592,1.0734,1.1112,1.103,1.1189,1.1089,1.1071,1.0947,1.0876,1.0822,1.0935,1.103,1.0876,1.0864,1.0704,1.0811,1.084,1.0497,1.0544,1.0544,1.0793,1.0979,1.0988,1.097,1.0917,1.0917,1.0669,1.0527,1.0592],"ext":1.1515,"day":48,"full":true},{"id":"NVDA 2014-09-04","close":[1.0152,1.0122,1.003,0.9904,0.9939,0.9838,0.9691,0.9559,0.9698,0.9706,0.9853,0.9671,0.9574,0.9534,0.9589,0.9382,0.9399,0.9384,0.9351,0.926,0.9219,0.924,0.9184,0.9085,0.9255,0.9078,0.8538,0.8507,0.8705,0.8839,0.8844],"ext":1.0689,"day":60,"full":true},{"id":"NVDA 2016-03-23","close":[1.0144,1.0159,1.0262,1.0427,1.0536,1.0498,1.0651,1.0548,1.0533,1.0548,1.0439,1.0507,1.0572,1.056,1.0825,1.0854,1.094,1.0893,1.0698,1.074,1.0728,1.0687,1.074,1.0748,1.0993,1.0666,1.0468,1.0607,1.048,1.0242,1.0303],"ext":1.4075,"day":58,"full":true},{"id":"NVDA 2018-05-09","close":[1.005,1.0221,1.0001,1.0034,0.9649,0.9666,0.9733,0.9664,0.9597,0.9536,0.9727,0.9732,0.9795,0.9768,0.9941,0.9909,1.0123,1.0407,1.0415,1.0418,1.033,1.0306,1.024,1.0317,1.031,1.0488,1.0423,1.0416,1.0223,1.0307,1.0103],"ext":1.0578,"day":25,"full":true},{"id":"NVDA 2021-02-10","close":[1.0025,1.0356,1.0159,1.041,1.0122,1.0069,1.0136,0.9748,0.9603,0.9845,0.9036,0.9313,0.9399,0.9103,0.8695,0.84,0.8462,0.7872,0.8502,0.8466,0.8823,0.873,0.8957,0.9025,0.9059,0.8639,0.8723,0.8954,0.8876,0.8585,0.8512],"ext":1.101,"day":44,"full":true},{"id":"NVDA 2021-05-28","close":[1.0019,1.0031,1.0348,1.0466,1.0841,1.0866,1.0767,1.0706,1.0747,1.0994,1.1113,1.0971,1.0984,1.1507,1.1495,1.1365,1.1648,1.1753,1.1845,1.1737,1.2326,1.2351,1.2336,1.2466,1.2635,1.2766,1.2564,1.2275,1.2366,1.2651,1.2489],"ext":1.3567,"day":59,"full":true},{"id":"NVDA 2023-11-20","close":[1.0028,0.9936,0.9692,0.9505,0.9597,0.9514,0.9577,0.9305,0.9304,0.9054,0.9264,0.9052,0.927,0.9451,0.9276,0.9481,0.9567,0.9619,0.9726,0.9962,0.9868,0.9571,0.9746,0.9714,0.9804,0.9831,0.9852,0.9852,0.9583,0.9463,0.9549],"ext":1.4843,"day":56,"full":true},{"id":"NVDA 2024-10-21","close":[1.021,1.0201,0.9915,0.9975,1.0055,0.9983,1.0035,0.9899,0.9432,0.9619,0.9665,0.994,1.0345,1.0577,1.0488,1.032,1.0535,1.0391,1.0426,1.0087,0.9957,1.0444,1.0364,1.042,1.0085,0.9663,0.9727,0.9615,0.9822,0.9849,0.9964],"ext":1.0879,"day":53,"full":true},{"id":"NVDA 2025-06-25","close":[1.0077,1.0123,1.0302,1.0317,1.0011,1.0269,1.0406,1.0334,1.0449,1.0637,1.0716,1.077,1.0714,1.1147,1.1191,1.1298,1.1259,1.1192,1.0908,1.1153,1.1346,1.133,1.1542,1.1462,1.1707,1.1616,1.1345,1.1755,1.1641,1.1717,1.1805],"ext":1.2047,"day":33,"full":true}]}''')


# ---------------- 规则底层（与回测代码逐行一致） ----------------
def sma(x, n):
    m = np.convolve(x, np.ones(n) / n, "full")[:len(x)]; m[:n - 1] = np.nan; return m


def clusters_at(t, l, piv, K, LOOK, MINGAP, TOL, NMIN, SPAN):
    P = [i for i in piv if t - LOOK <= i <= t - MINGAP and i + K <= t - 1]
    if len(P) < NMIN: return []
    P.sort(key=lambda i: l[i]); out = []; cur = [P[0]]
    for i in P[1:]:
        if math.log(l[i] / l[cur[0]]) <= 2 * TOL and math.log(l[i] / l[cur[-1]]) <= TOL: cur.append(i)
        else: out.append(cur); cur = [i]
    out.append(cur)
    return [cl for cl in out if len(cl) >= NMIN and max(cl) - min(cl) >= SPAN]


def floor_ok(X, t, S, LOOK, MAXP, upto):
    h, l, c = X["h"], X["l"], X["c"]
    top = max(0, t - LOOK) + int(np.argmax(h[max(0, t - LOOK):upto]))
    below = int((c[top:upto] < S * 0.97).sum()); idx = np.where(l[top:upto] < S * 0.98)[0]; ep = 0; prev = -9
    for k in idx:
        if k - prev > 5: ep += 1
        prev = k
    return not (below > 2 or ep > 1 or len(idx) > MAXP)


def series(v, inv=False):
    o, h, l, c = (np.array(v[k], float) for k in "ohlc")
    if inv: o, h, l, c = 1 / o, 1 / l, 1 / h, 1 / c
    return dict(d=list(v["t"]), o=o, h=h, l=l, c=c, s24=sma(c, 24), s55=sma(c, 55), s200=sma(c, 200), n=len(c))


class Side:
    """一个方向。X = 价格序列（下跌）或价格倒数序列（上涨）；Xp = 价格序列（股票过滤用）"""

    def __init__(self, X, Xp, side, stock, th):
        self.X, self.Xp, self.side, self.stock, self.th = X, Xp, side, stock, th
        self.P = PU if stock else PC
        self.use200, self.rearm = (side == "down"), (side == "up" and not stock)
        self.c, self.h, self.l, self.n = X["c"], X["h"], X["l"], X["n"]; K = self.P["K"]
        self.pv = [i for i in range(K, self.n - K) if self.l[i] == self.l[i - K:i + K + 1].min()]
        self._z = {}

    def cl_at(self, t):
        P = self.P
        return clusters_at(t, self.l, self.pv, P["K"], P["LOOK"], P["MINGAP"], P["TOL"], P["NMIN"], P["SPAN"])

    def conds(self, u, prev):          # prev=True：破位规则看前一天；False：预警当天
        X, c, h, P = self.X, self.c, self.h, self.P; j = u - 1 if prev else u
        hi = h[max(0, u - P["LOOK"]):(u if prev else u + 1)].max()
        why = []
        if not c[j] / hi <= P["DDPEAK"]: why.append("离高点不够远" if self.side == "down" else "离低点不够远")
        if not (X["s24"][j] <= X["s55"][j] * 1.03 and c[j] <= X["s55"][j] * 1.05): why.append("均线条件不满足")
        if self.use200 and not (X["s200"][j] / X["s200"][j - 30] - 1 < 0): why.append("200日线向上")
        return why

    def stock_filters(self, t, cl):     # 美股上涨 v2 三项过滤；t = 被判断的那根（预警日 +1 / 突破日）
        if not self.stock: return []
        s55, s200, f = self.Xp["s55"], self.Xp["s200"], []
        sl200 = (s200[t - 1] / s200[t - 31] - 1) * 100
        if sl200 < UP2["MA200_MIN"]: f.append("200日线向下")
        rec = [i for i in cl if t - i <= UP2["RECWIN"]]
        if ((max(rec) - min(rec)) if len(rec) >= 2 else 0) < UP2["RECSPAN"]: f.append("近半年天花板没被反复测试")
        if (s55[t - 1] / s55[t - 21] - 1) * 100 > UP2["MA55_MAX"]: f.append("55日线太陡")
        return f

    def zone(self, u):
        """收盘 u 时处在一级区的地板 / 天花板（只用 ≤u 的数据）"""
        if u in self._z: return self._z[u]
        c, out = self.c, []
        for cl in self.cl_at(u + 1):
            S = self.l[cl].min()
            if c[max(0, u - 20):u + 1].min() < S: continue
            if not floor_ok(self.X, u, S, self.P["LOOK"], self.P["MAXPIERCE"], u + 1): continue
            dist = c[u] / S - 1
            if dist <= self.th and not self.conds(u, False) and not self.stock_filters(u + 1, cl):
                out.append(dict(S=float(S), dist=float(dist), cl=sorted(int(i) for i in cl)))
        self._z[u] = out; return out

    def confirm(self, b, S, t):
        c = self.c
        if b + 1 > t: return "pending", None
        if not c[b + 1] < S * 1.01: return "fail", b + 1
        if c[b + 1] < S: return "ok", b + 1
        if b + 2 > t: return "pending", None
        return ("ok", b + 2) if c[b + 2] < S else ("fail", b + 2)

    def chains(self, t):
        """第一根收盘跌破 / 站上发生在最近 13 根内的合格信号，以及它们在 t 时的进度"""
        c, out = self.c, []
        for b in range(max(260, t - 12), t + 1):
            for cl in self.cl_at(b):
                S = self.l[cl].min()
                if not (c[b] < S and c[b - 20:b].min() >= S): continue
                why = ([] if floor_ok(self.X, b, S, self.P["LOOK"], self.P["MAXPIERCE"], b) else ["地板不干净"]) \
                    + self.conds(b, True) + self.stock_filters(b, cl)
                ch = dict(b=b, S=float(S), cl=sorted(int(i) for i in cl), why=why)
                if not why:
                    ch["st"], ch["sd"] = self.confirm(b, S, t)
                    if ch["st"] == "fail" and self.rearm:
                        u = next((u for u in range(b + 2, min(t, b + REARM) + 1) if c[u] < S), None)
                        ch["u"] = u
                        if u is not None: ch["st2"], ch["sd2"] = self.confirm(u, S, t)
                out.append(ch)
        return out


# ---------------- 状态 ----------------
def add_days(d, k, stock):
    """挂单到期日：加密 +k 自然日，股票 +k 个工作日（不算节假日）"""
    if stock:
        return str(np.busday_offset(np.datetime64(d), k, roll="forward"))
    return str(dt.date.fromisoformat(d) + dt.timedelta(days=k))


same = lambda a, b: abs(math.log(a / b)) < 0.01


def zone_run(Z, S, t):
    """同一地板（±1%）最近 WIN 天在区内的日子 → (本段起点, 上一段最后一天, 离开天数)"""
    days = [u for u in range(max(0, t - WIN), t) if any(same(z["S"], S) for z in Z.zone(u))] + [t]
    start = days[-1]
    for a, b in reversed(list(zip(days[:-1], days[1:]))):
        if b - a - 1 >= GAP_OUT: return start, a, b - a - 1
        start = a
    return start, None, None


def item_for(sym, v, Z, t, stock):
    """一个方向在 t 时的警报（没有就返回 []）"""
    side, Xp = Z.side, Z.Xp; D = Xp["d"]; pc = Xp["c"]; out = []
    lvn, crs, dirn = ("地板", "跌破", "下跌") if side == "down" else ("天花板", "站上", "上涨")
    L = lambda S: S if side == "down" else 1 / S
    for z in Z.zone(t):
        start, last, gap = zone_run(Z, z["S"], t)
        it = base(sym, v, Z, t, z["S"], z["cl"], stock)
        it.update(stage="pre", since=D[start], days=t - start + 1)
        if start == t and last is None:
            it.update(state="首次进入", chip="🔔 首次进入", push=True)
        elif start == t:
            far = max(abs(pc[u] / L(z["S"]) - 1) for u in range(last + 1, t)) * 100
            it.update(state="离开后重新进入", chip=f"🔁 离开 {gap} 天后重新进入", push=True, gap=gap, far=round(far, 1))
        else:
            it.update(state="持续中", chip=f"持续第 {t - start + 1} 天", push=False)
        out.append(it)
    for ch in Z.chains(t):
        if ch["why"]: continue
        b, S = ch["b"], ch["S"]; st, sd = ch["st"], ch["sd"]
        it = base(sym, v, Z, t, S, ch["cl"], stock)
        pre = [u for u in range(max(0, b - WIN), b) if any(same(y["S"], S) for y in Z.zone(u))]
        it.update(since=D[zone_run(Z, S, pre[-1])[0]] if pre else None, brk=D[b], brk_close=float(pc[b]))
        ent = b; tag = ""
        if st == "fail" and Z.rearm:
            u = ch.get("u")
            if u is None:
                if t < b + REARM:
                    it.update(state="确认失败", chip=f"⚠️ 确认失败 · 等二次站上（剩 {b + REARM - t} 天）", push=(sd == t), stage="wait")
                elif t == b + REARM:
                    it.update(state="规则A作废", chip="⏹ 规则A 作废", push=True, stage="void")
                else:
                    continue
                out.append(it); continue
            ent, tag, st, sd = u, "（规则A）", ch.get("st2"), ch.get("sd2")
            if st == "pending":
                it.update(state="规则A二次站上", chip="🟢 规则A 二次站上 · 待确认", push=(u == t), stage="brk"); it["entry"] = D[u]; it["entry_close"] = float(pc[u])
                out.append(it); continue
        it.update(entry=D[ent], entry_close=float(pc[ent]), retest_until=add_days(D[ent], RETEST, stock))
        if st == "pending":
            it.update(state=f"收盘{crs}", chip=f"{'🔴' if side == 'down' else '🟢'} 收盘{crs} · 待确认", push=(ent == t), stage="brk")
        elif st == "ok":
            if t > ent + RETEST: continue
            left = ent + RETEST - t
            it.update(state="确认成功", chip=f"✅ {'破位' if side == 'down' else '突破'}已确认{tag} · " + (f"挂单剩 {left} 天" if left else "挂单最后一天"),
                      push=(sd == t), stage="conf", conf=D[sd])
        else:
            if sd != t: continue
            it.update(state="确认失败", chip="⚠️ 确认失败 · 信号作废", push=True, stage="fail")
        out.append(it)
    return out


def proj_cases(market, side):
    if market == "stock":
        cs = CASES["us_up"]; return [(c["close"], c["ext"], c["day"]) for c in cs], f"{len(cs)} 个认可突破案例：INTC 13 + NVDA 14"
    cs = CASES["crypto_down"]
    if side == "down":
        return [(c["close"], c["ext"], c["day"]) for c in cs], f"{len(cs)} 个认可破位案例：BTC 8 + ETH 1"
    return [([1 + 0.5 * (1 - x) for x in c["close"]], 1 + 0.5 * (1 - c["ext"]), c["day"]) for c in cs], \
        f"{len(cs)} 个认可破位案例镜像、幅度 ×50%"


def schelling(L, side):
    """谢林点 = 只有首位不是 0 的整数（100、200…1000、2000…10万、20万…100万）。
    下跌：地板及其下方 3% 以内最近的一档；上涨：天花板及其上方 3% 以内最近的一档；没有返回 None"""
    if not L or L < 1:
        return None
    e = 10 ** math.floor(math.log10(L) + 1e-9)
    if side == "down":
        r = math.floor(L / e + 1e-9) * e
        return float(r) if r >= L * (1 - SCH) - 1e-9 else None
    r = math.ceil(L / e - 1e-9) * e                 # 980 → 1000：进位到下一量级也是整数档
    return float(r) if r <= L * (1 + SCH) + 1e-9 else None


def fsch(v):
    """谢林点显示：10万以下写原数（1000、50000），10万起用「万」（10万、100万）"""
    return f"{v / 1e4:g}万" if v >= 1e5 else f"{v:.0f}"


def base(sym, v, Z, t, S, cl, stock):
    Xp, side = Z.Xp, Z.side; D = Xp["d"]; pc = Xp["c"]
    Lv = S if side == "down" else 1 / S
    cases, basis = proj_cases("stock" if stock else "crypto", side)
    ext = [e for _, e, _ in cases]; d30 = [p[30] for p, _, _ in cases]
    hi2 = Xp["h"][max(0, t - Z.P["LOOK"]):t + 1].max(); lo2 = Xp["l"][max(0, t - Z.P["LOOK"]):t + 1].min()
    if side == "down":
        ex = dict(trigger=Lv, retest=[Lv * 0.98, Lv * 1.01], stop=Lv * 1.06)
    else:
        ex = dict(trigger=Lv, retest=[Lv / 1.01, Lv / 0.98], stop=Lv / 1.06)
    tch = [dict(d=D[i], p=float(Xp["l"][i] if side == "down" else Xp["h"][i])) for i in cl]
    span = (dt.date.fromisoformat(D[cl[-1]]) - dt.date.fromisoformat(D[cl[0]])).days
    sch = schelling(float(Lv), side)
    return dict(sym=sym, code=sym.split(".")[0].replace("-USD", ""), name=v.get("name", ""), market="stock" if stock else "crypto",
                side=side, kind="地板型破位" if side == "down" else "天花板突破", th=Z.th, level=float(Lv),
                px=float(pc[t]), date=D[t], chg=float((pc[t] / pc[t - 1] - 1) * 100), dist=float((pc[t] / Lv - 1) * 100),
                touches=tch, span=span, ddx=float((pc[t] / (hi2 if side == "down" else lo2) - 1) * 100),
                sl200=float((Xp["s200"][t] / Xp["s200"][t - 30] - 1) * 100), exec=ex,
                proj=dict(basis=basis, n=len(cases), ext_med=float(np.median(ext)), ext_lo=float(min(ext)), ext_hi=float(max(ext)),
                          day_med=float(np.median([d for _, _, d in cases])), d30_med=float(np.median(d30))),
                sch=sch, sch_tag=f" [谢林 {fsch(sch)}]" if sch else "")


# ---------------- 显示文字 ----------------
def fp(v):
    v = float(v)
    if abs(v) >= 1e6: return f"{round(v / 1e4):,}万"
    if abs(v) >= 1e5: return f"{v / 1e4:.1f}".rstrip("0").rstrip(".") + "万"
    if abs(v) >= 50: return f"{v:,.0f}"
    return f"{v:.1f}".rstrip("0").rstrip(".")


pc_ = lambda x: f"{x:+.1f}%".replace("-", "−")
md = lambda d: d[5:] if d else "—"


def texts(it):
    dn = it["side"] == "down"; lvn, crs = ("地板", "跌破") if dn else ("天花板", "站上")
    L, e = it["level"], it["exec"]; r = f"{fp(e['retest'][0])}–{fp(e['retest'][1])}"
    sc = it.get("sch_tag", "")                     # [谢林 X]，写在地板 / 天花板价右侧
    pj = it["proj"]
    it["proj_line"] = (f"走势预测（按 {pj['basis']}）：{'破位' if dn else '突破'}后中位第 {pj['day_med']:.0f} 天"
                       f"{'见底' if dn else '到高点'} {pc_((pj['ext_med'] - 1) * 100)}（{pc_((pj['ext_hi' if dn else 'ext_lo'] - 1) * 100)} ~ "
                       f"{pc_((pj['ext_lo' if dn else 'ext_hi'] - 1) * 100)}）· 30 天中位 {pc_((pj['d30_med'] - 1) * 100)}")
    s = it["state"]
    if it["stage"] == "pre":
        lead = f"离开预警区 {it['gap']} 天后重新回到 {it['th'] * 100:.0f}% 以内。" if s == "离开后重新进入" else ""
        it["summary"] = (f"{lead}收盘离{lvn} {pc_(it['dist'])}，{md(it['since'])} 进入一级后第 {it['days']} 天。"
                         f"<b>收盘{crs} {fp(L)}</b> 且三天两天确认才算{'破位' if dn else '突破'}：{'破位' if dn else '突破'}收盘进 1/3，"
                         f"{r} 挂 2/3，止损 {fp(e['stop'])}；{lvn}{'守住' if dn else '压住'}就不动作。")
        it["r2"] = f"现价 <b>{fp(it['px'])}</b> · {lvn} <b>{fp(L)}</b>{sc}（{len(it['touches'])} 触点）· <span class=\"warn\">收盘{crs}即{'破位' if dn else '突破'}</span> · {'破位' if dn else '突破'}后：进 1/3，回踩 <b>{r}</b> 挂 2/3，损 <b>{fp(e['stop'])}</b>"
    else:
        ent = f"{md(it.get('entry'))} 收 {fp(it.get('entry_close', it['px']))}" if it.get("entry") else ""
        tail = {"brk": f"条件全部满足，等三天两天确认。按计划{crs}收盘进 1/3，{r} 挂 2/3（到 {md(it.get('retest_until'))}），止损 {fp(e['stop'])}。",
                "conf": f"已确认（{md(it.get('conf'))}）。回踩挂单 {r} 到 {md(it.get('retest_until'))}，止损 {fp(e['stop'])}。",
                "fail": f"确认失败，收回{lvn}{'上方' if dn else '下方'}，信号作废。",
                "wait": f"确认失败；规则A：{md(it['date'])} 起 10 天内再次收盘站上 {fp(L)} 可重新确认一次。",
                "void": "规则A 等待期结束，突破作废。"}[it["stage"]]
        it["summary"] = f"{md(it['brk'])} 收盘{crs}{lvn} {fp(L)}{sc}（收 {fp(it['brk_close'])}，{pc_((it['brk_close'] / L - 1) * 100)}）。{tail}"
        it["r2"] = f"现价 <b>{fp(it['px'])}</b> · {lvn} <b>{fp(L)}</b>{sc} · {crs} {ent} · 回踩 <b>{r}</b>（到 {md(it.get('retest_until'))}）· 损 <b>{fp(e['stop'])}</b>"
    tag = "下跌一级" if dn else "上涨一级"
    it["line"] = (f"{it['chip']}｜{it['code']} {tag}｜{lvn} {fp(L)}{sc}｜收 {fp(it['px'])}（距 {pc_(it['dist'])}）｜" +
                  it["summary"].replace("<b>", "").replace("</b>", ""))


# ---------------- 配图（风格对齐 pat.py） ----------------
def chart(it, Z, t, fn):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    import glob
    FP = (glob.glob("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc") + glob.glob("/usr/share/fonts/**/NotoSansCJK*Bold*", recursive=True)
          + glob.glob("/usr/share/fonts/**/NotoSansCJK*.tt[cf]", recursive=True) + glob.glob("/usr/share/fonts/**/*CJK*", recursive=True))
    if FP:
        fm.fontManager.addfont(FP[0]); matplotlib.rcParams["font.family"] = [fm.FontProperties(fname=FP[0]).get_name()]
    matplotlib.rcParams["axes.unicode_minus"] = False
    BG, GRID, TXT, UP, DN, Y_ = "#181a20", "#262a33", "#848e9c", "#8a8f98", "#f6465d", "#f0b90b"
    TEAL, PUR, GRY = "#26a69a", "#9b7bff", "#9aa1ab"
    dn = it["side"] == "down"; AC = DN if dn else "#0ecb81"
    Xp = Z.Xp; o, h, l, c, D = Xp["o"], Xp["h"], Xp["l"], Xp["c"], Xp["d"]; N = t + 1
    L, e = it["level"], it["exec"]
    s = max(0, N - 190); X = lambda i: i - s; tN = X(t)
    brk = D.index(it["brk"]) if it.get("brk") else None
    ent = D.index(it["entry"]) if it.get("entry") else brk
    anchor = X(ent) if ent is not None else tN + LEAD
    F = 33; xr = max(tN, anchor) + F
    cases, _ = proj_cases(it["market"], it["side"])
    paths = np.array([p for p, _, _ in cases]); q25, q50, q75 = np.percentile(paths, [25, 50, 75], axis=0)
    fig = plt.figure(figsize=(11.1, 6.2), dpi=100, facecolor=BG)
    ax = fig.add_axes([0.012, 0.075, 0.80, 0.86]); ax.set_facecolor(BG)
    ax.axvspan(tN + 0.5, xr + 0.5, color="#1f2229", zorder=0)
    for i in range(s, N):
        col = UP if c[i] >= o[i] else DN
        ax.vlines(X(i), l[i], h[i], color=col, lw=1.1, zorder=3)
        lo_, hi_ = min(o[i], c[i]), max(o[i], c[i])
        ax.add_patch(plt.Rectangle((X(i) - 0.33, lo_), 0.66, max(hi_ - lo_, hi_ * 0.0015), color=col, zorder=4))
    for p, colr in ((24, "#00bcd4"), (55, "#ff5252"), (120, "#4caf50")):
        mm = sma(c[:N], p)
        ax.plot([X(i) for i in range(s, N)], mm[s:N], color=colr, lw=1.5, alpha=0.8, zorder=2)
    ax.plot([-1, xr], [L, L], color=Y_, lw=2.2, ls=(0, (7, 4)), zorder=6)
    out_n = 0
    for k, tc in enumerate(it["touches"]):
        i = D.index(tc["d"])
        if i < s: out_n += 1; continue
        ax.annotate(f"触{k + 1}", (X(i), tc["p"]), xytext=(0, -24 if dn else 24), textcoords="offset points", ha="center", va="center",
                    fontsize=12, color="black", bbox=dict(boxstyle="round,pad=0.25", fc=Y_, ec="none"), zorder=8)
    if out_n:
        ax.text(1, L * (0.83 if dn else 1.2), f"← 触{'1' if out_n == 1 else '1–' + str(out_n)} 在图外：" + " / ".join(tc["d"][5:] for tc in it["touches"][:out_n]),
                color=Y_, fontsize=12.5, va="top" if dn else "bottom", alpha=0.9)
    band = (L, L * (1 + it["th"])) if dn else (L / (1 + it["th"]), L)
    stop_x = (brk - s) if brk is not None else tN
    ax.fill_between([-1, min(tN, stop_x) + 0.5], band[0], band[1], color=AC, alpha=0.10, lw=0, zorder=1)
    if it.get("since") and it["since"] in D:
        si = D.index(it["since"]); x0 = max(-0.5, X(si) - 0.5)
        ax.axvspan(x0, min(tN, stop_x) + 0.5, color=AC, alpha=0.16, lw=0, zorder=1)
        ax.annotate(f"{it['since'][5:]} 进入一级", (X(si), band[1]), xytext=(-6, 26 if dn else 34), textcoords="offset points",
                    ha="right", color=AC, fontsize=13, fontweight="bold", arrowprops=dict(arrowstyle="->", color=AC, lw=1.2))
    xb = [anchor + k for k in range(31)]
    if ent is None:
        ax.plot([tN, anchor], [c[t], L * q50[0]], color="white", lw=1.8, ls=(0, (4, 3)), zorder=6)
        ax.text(anchor - 0.5, L * (1.11 if dn else 0.9), f"若收盘{'跌破 ↓' if dn else '站上 ↑'}", color=AC, fontsize=13, fontweight="bold", ha="left",
                va="bottom" if dn else "top")
    ax.fill_between(xb, L * q25, L * q75, color=PUR, alpha=0.30, lw=0, zorder=2)
    ax.plot(xb, L * q50, color="white", lw=2, ls=(0, (4, 3)), zorder=6)
    for _, ex, dd in cases:
        if dd <= F - 1: ax.scatter([anchor + dd], [L * ex], marker="v" if dn else "^", s=34, color="#c3b2ff", zorder=7)
    rlo, rhi = e["retest"]
    ax.add_patch(plt.Rectangle((anchor + 0.6, rlo), RETEST, rhi - rlo, color=TEAL, alpha=0.45, zorder=5))
    ax.plot([anchor, xr], [e["stop"], e["stop"]], color=GRY, lw=1.6, ls=(0, (2, 2)), zorder=5)
    ax.scatter([anchor], [c[ent] if ent is not None else L * q50[0]], s=70, color=AC, edgecolor="white", zorder=9)
    ax.set_yscale("log"); ax.set_xlim(-1, xr + 0.5)
    ext = [L * ex for _, ex, _ in cases]
    if dn:
        ylo = max(min(l[s:N].min(), min(ext), L * q25.min()) * 0.97, L * 0.45); yhi = max(h[s:N].max(), e["stop"]) * 1.04
    else:
        ylo = min(l[s:N].min(), L * q25.min(), e["stop"]) * 0.97; yhi = max(h[s:N].max(), L * min(max(ext), 1.9), L * q75.max()) * 1.04
    ax.set_ylim(ylo, yhi)
    short = it["proj"]["basis"].split("：")[0].replace("个认可破位案例镜像、幅度 ×50%", "个破位案例镜像 ×50%")
    ax.text(anchor + 1, (yhi / 1.03) if dn else (ylo * 1.03), f"走势预测\n{short}", color="#d6ccff", fontsize=12,
            va="top" if dn else "bottom")
    ticks = [X(i) for i in range(max(s, 1), N) if D[i][:7] != D[i - 1][:7] and X(i) >= 7] + [anchor + 15]
    ax.set_xticks(ticks); ax.set_xticklabels([D[s + x][5:] if x <= tN else "+15天" for x in ticks], color=TXT, fontsize=14)
    ax.yaxis.set_major_locator(matplotlib.ticker.NullLocator()); ax.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.tick_params(axis="x", colors=TXT, length=0); ax.grid(axis="x", color=GRID, lw=0.8)
    for sp in ax.spines.values(): sp.set_visible(False)
    gut = fig.add_axes([0.815, 0.075, 0.185, 0.86]); gut.set_facecolor(BG); gut.set_ylim(ax.get_ylim()); gut.set_yscale("log"); gut.axis("off"); gut.set_xlim(0, 1)
    me = L * it["proj"]["ext_med"]; lvn = "地板" if dn else "天花板"
    labs = [(e["stop"], f"止损 {fp(e['stop'])}", GRY), (c[t], f"现价 {fp(c[t])}", Y_), (L, f"{lvn} {fp(L)}" + (f"\n[谢林 {fsch(it['sch'])}]" if it.get("sch") else ""), Y_),
            ((rlo * rhi) ** 0.5 * (0.995 if dn else 1.005), f"回踩 {fp(rlo)}–{fp(rhi)}", TEAL),
            (me, f"中位{'低点' if dn else '高点'} {fp(me)}", "#c3b2ff")]
    labs = sorted(labs, key=lambda z: z[0]); lo_, hi_ = np.log(ax.get_ylim()); minsep = (hi_ - lo_) * 0.075; ys = []
    nl = [txt.count("\n") + 1 for _, txt, _ in labs]          # 带谢林点的地板标签是两行，间距按行数加大
    for k, (p, *_) in enumerate(labs):
        y = np.log(min(max(p, ax.get_ylim()[0]), ax.get_ylim()[1])); y = max(y, ys[-1] + minsep * (nl[k - 1] + nl[k]) / 2) if ys else y; ys.append(y)
    for (p, txt, colr), y in zip(labs, ys):
        gut.plot([0, 0.06], [min(max(p, ax.get_ylim()[0]), ax.get_ylim()[1]), np.exp(y)], color=colr, lw=1.2)
        gut.text(0.08, np.exp(y), txt, color=colr, fontsize=14.5, va="center", ha="left", fontweight="bold")
    fig.text(0.012, 0.965, f"{it['code']} · {it['kind']} · {'下跌' if dn else '上涨'}一级 · {it['chip'].lstrip('🔔🔁🔴🟢✅⚠️⏹ ')}",
             color=AC, fontsize=19, fontweight="bold", va="center")
    fig.savefig(fn, facecolor=BG); plt.close(fig)


# ---------------- 主流程 ----------------
def scan(bars, t_of=None):
    """bars = bars.json 的 items；返回警报列表（未排序）。t_of(sym, v) 可指定回放用的最后一根下标"""
    out = []
    for sym, v in bars.items():
        stock = not sym.upper().endswith("-USD")
        if len(v.get("t", [])) < MIN_BARS: continue
        Xp = series(v); Xi = series(v, inv=True); t = Xp["n"] - 1 if t_of is None else t_of(sym, v)
        code = sym.split(".")[0].replace("-USD", "")
        th = TH_STOCK if stock else TH_CRYPTO.get(code, TH_CRYPTO_DEF)
        sides = [Side(Xi, Xp, "up", True, th)] if stock else [Side(Xp, Xp, "down", False, th), Side(Xi, Xp, "up", False, th)]
        for Z in sides:
            for it in item_for(sym, v, Z, t, stock):
                it["_Z"], it["_t"] = Z, t; out.append(it)
    return out


def main():
    feed, outd = sys.argv[1], sys.argv[2]
    os.makedirs(outd, exist_ok=True)
    bars = json.load(open(os.path.join(feed, "bars.json"), encoding="utf-8"))["items"]
    items = scan(bars)
    rank = {"brk": 0, "fail": 0, "void": 0, "wait": 1, "conf": 1, "pre": 2}
    items.sort(key=lambda x: (not x["push"], rank[x["stage"]], abs(x["dist"])))
    for k, it in enumerate(items, 1):
        it["id"] = f"A{k}"; texts(it)
        fn = f"alert_{it['code']}_{it['side']}.png"
        try:
            chart(it, it["_Z"], it["_t"], os.path.join(outd, fn)); it["chart"] = "charts/" + fn
        except Exception as ex:
            it["chart"] = ""; it["chart_err"] = str(ex)[:120]
    clean = [{k: v for k, v in it.items() if not k.startswith("_")} for it in items]
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    meta = dict(generated=now.isoformat(timespec="seconds"), n=len(clean), push=sum(it["push"] for it in clean),
                rules="2026-12-07 定稿：加密双向（BTC 7% / 其他 8%，上涨含规则A）；股票只看上涨 v2（5%）")
    json.dump(dict(meta=meta, items=clean), open(os.path.join(outd, "alerts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    lines = [f"形态警报 {now:%m-%d}：" + (f"{len(clean)} 条（今日推送 {meta['push']}）" if clean else "无")]
    lines += [("【推送】" if it["push"] else "【持续】") + it["line"] for it in clean]
    open(os.path.join(outd, "alert_summary.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    for it in clean:
        if it.get("chart_err"): print(f"（{it['code']} 配图失败：{it['chart_err']}）")


if __name__ == "__main__":
    main()
