# 毎朝の予報をページの HTML に書き込む（GitHub Actions で公開の直前に動かす。標準ライブラリだけ）
# ・都市ページ /<slug>/        … <!--DAILY-->〜<!--/DAILY--> に「今日・明日の服装」
# ・洗濯ページ /sentaku/<slug>/ … 同じ印に「今日・明日、洗濯物・布団を外に干せるか」
# ・トップ / と /sentaku/       … <!--DAILY_ALL-->〜 に全国50都市の一覧
# ・気温別 /kion/<t>/ と /kion/ … <!--TODAY-->〜 に「今日、最高気温が t℃前後の都市」
# 予報は hibitool の中継（push.hibitool.com/wx：気象庁＋MET Norway）から。失敗した都市はとばす
import io, os, re, json, time, datetime, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime.now(JST)
WD = "月火水木金土日"
CITIES = json.load(io.open(os.path.join(ROOT, 'data', 'cities.json'), encoding='utf-8'))  # [[名前, 緯度, 経度, slug], ...]

def band(t, cuts):
    for i, c in enumerate(cuts):
        if t >= c:
            return i
    return len(cuts)
TOPS = ["半袖", "半袖か薄手の長袖", "長袖1枚", "長袖＋薄手のニット", "ニット・スウェット", "厚手のニット＋保温インナー", "厚手のニット＋保温インナー2枚"]
OUTERS = ["いらない", "カーディガンなど薄い羽織り", "ジャケット・トレンチコート", "ウールのコート", "ダウン・厚手のコート", "ダウン＋マフラー・手袋"]
KTOPS = ["半袖Tシャツ", "半袖Tシャツ", "長袖Tシャツ", "長袖Tシャツ・トレーナー", "トレーナー・薄手のフリース", "トレーナー＋あったか肌着", "厚手のトレーナー＋あったか肌着"]
KOUT = ["いらない", "薄手のパーカー", "パーカー・ウインドブレーカー", "フリース・薄手のダウン", "ダウンジャケット", "ダウン＋帽子・手袋"]
def wword(c):
    if c is None: return '—'
    if c in (0, 1): return '晴れ'
    if c == 2: return '晴れ時々くもり'
    if c == 3: return 'くもり'
    if c in (45, 48): return '霧'
    if c in (71, 73, 75, 77, 85, 86): return '雪'
    if c >= 95: return '雷雨'
    if c >= 51: return '雨'
    return 'くもり'

def get(lat, lon):
    u = f'https://push.hibitool.com/wx?lat={lat:.2f}&lon={lon:.2f}&past_days=0&forecast_days=2'
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'hibitool-fukuso-daily/1.0'}), timeout=30) as r:
                return json.load(r)
        except Exception as e:
            time.sleep(3 * (k + 1))
    return None

def avg(a):
    a = [x for x in a if x is not None]
    return sum(a) / len(a) if a else None

import math
def hour_score(T, RH, ws, rad, pp, pr):
    """ページ（sentaku/index.html の hourScore）と同じ乾きやすさ"""
    if pr >= 0.3 or pp >= 60: return 0, True
    es = 0.6108 * math.exp(17.27 * T / (T + 237.3))
    vpd = es * (1 - RH / 100)
    sc = min(vpd / 1.6, 1) * 45 + min(ws / 4, 1) * 20 + min(rad / 650, 1) * 35
    if pp >= 40: sc *= 0.45
    elif pp >= 30: sc *= 0.7
    return sc, pp >= 50

def futon_judge(H, s, d):
    """ページの布団干しの判定と同じ（花粉・黄砂の割り引きは除く）：9時〜取り込み目安で、雨なし・乾きやすさ35以上・湿度65%未満が続く一番長い区間"""
    m = (NOW + datetime.timedelta(days=d)).month
    last = 15 if m in (11, 12, 1) else 16
    best = cur = None
    for h in range(9, last):
        i = s + h
        g = lambda k: (H.get(k) or [None] * (i + 1))[i]
        T, RH, ws, rad, pp, pr = g('temperature_2m'), g('relative_humidity_2m'), g('wind_speed_10m'), g('shortwave_radiation'), g('precipitation_probability') or 0, g('precipitation') or 0
        ok = False
        if None not in (T, RH, ws, rad):
            sc, rain = hour_score(T, RH, ws, rad, pp, pr)
            ok = (not rain) and pr < 0.3 and pp < 40 and sc >= 35 and RH < 65
        if ok:
            if not cur: cur = [h, h, 0, 0]
            cur[1] = h; cur[2] += RH; cur[3] += 1
        else:
            if cur and (not best or cur[3] > best[3]): best = cur
            cur = None
    if cur and (not best or cur[3] > best[3]): best = cur
    if best and best[3] >= 4 and best[2] / best[3] < 60:
        return f'◎ 干せる（{best[0]}〜{min(best[1] + 1, 15)}時）', 'ok'
    if best and best[3] >= 2:
        return f'○ 短めなら干せる（{best[0]}〜{best[1] + 1}時）', 'mid'
    return '× 干さないほうがいい', 'ng'

def summarize(w, d):
    """d 日目（0=今日・1=明日）の要点"""
    H, Dl = w['hourly'], w['daily']
    s = d * 24
    hv = lambda k, a, b: H[k][s + a:s + b + 1]
    hi, lo = Dl['temperature_2m_max'][d], Dl['temperature_2m_min'][d]
    if hi is None or lo is None: return None
    pop = max([x for x in hv('precipitation_probability', 6, 21) if x is not None] or [0])
    at = 'apparent_temperature'
    day = avg(hv(at, 10, 17)) or hi - 2
    outs = [x for x in (avg(hv(at, 7, 9)), avg(hv(at, 18, 21))) if x is not None]
    outer = min(outs) if outs else lo + 0.35 * (hi - lo)
    rh = avg(hv('relative_humidity_2m', 10, 14)) or 60
    wet = any((x or 0) >= 0.2 for x in hv('precipitation', 9, 15))
    if wet or pop >= 50: wash = '部屋干し'
    elif pop >= 30: wash = '外干しは午前中に（急な雨に注意）'
    elif rh < 60 and hi >= 15: wash = '外干しOK・よく乾く'
    else: wash = '外干しOK'
    futon, fl = futon_judge(H, s, d)
    ti, oi = band(day, [27, 23, 19, 15, 11, 6]), band(outer, [21, 17, 13, 9, 4])
    kti, koi = band(day + 3, [27, 23, 19, 15, 11, 6]), band(outer + 3, [21, 17, 13, 9, 4])
    kasa = '傘を持って' if pop >= 50 else '折りたたみ傘があると安心' if pop >= 30 else 'いらない'
    return dict(hi=round(hi), lo=round(lo), pop=pop, wx=wword(Dl['weather_code'][d]), top=TOPS[ti], outer=OUTERS[oi], ktop=KTOPS[kti], kout=KOUT[koi], kasa=kasa, wash=wash, futon=futon, fl=fl, rh=round(rh))

def dlabel(d):
    t = NOW + datetime.timedelta(days=d)
    return f'{t.month}月{t.day}日（{WD[t.weekday()]}）'

def put(path, mark, html):
    p = os.path.join(ROOT, path)
    if not os.path.exists(p): return False
    s = io.open(p, encoding='utf-8').read()
    a, b = f'<!--{mark}-->', f'<!--/{mark}-->'
    if a not in s or b not in s: return False
    s2 = re.sub(re.escape(a) + r'.*?' + re.escape(b), lambda m: a + html + b, s, count=1, flags=re.S)
    if s2 != s:
        io.open(p, 'w', encoding='utf-8', newline='\n').write(s2)
    return True

STYLE = '<style>.dly{background:var(--paper,#fff);border:1px solid var(--line,#cfd9e0);padding:12px 14px;margin:0}.dly h2{font-size:18px;margin:0 0 6px}.dly table{border-collapse:collapse;width:100%;font-size:14px}.dly th,.dly td{padding:6px 8px;border-bottom:1px solid var(--line,#cfd9e0);text-align:left;vertical-align:top}.dly th{white-space:nowrap;color:var(--muted,#5b6a76);font-size:13px}.dly p{margin:6px 0 0;font-size:13px;color:var(--muted,#5b6a76)}.dly .s{font-size:15px;color:inherit}</style>'
UPD = f'<p>{NOW.month}月{NOW.day}日 {NOW.hour}時ごろ更新。気象庁などの予報をもとに自動で作成しています（時間ごとの最新の予報は上の表示で）。</p>'

def esc(x):
    return x.replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;')

def set_meta(path, title, desc):
    """検索結果に出る見出しと説明文を、その日の予報入りに書きかえる"""
    p = os.path.join(ROOT, path)
    if not os.path.exists(p): return
    s = io.open(p, encoding='utf-8').read()
    t, d = esc(title), esc(desc)
    s2 = re.sub(r'<title>.*?</title>', lambda m: f'<title>{t}</title>', s, count=1, flags=re.S)
    s2 = re.sub(r'<meta name="description" content="[^"]*">', lambda m: f'<meta name="description" content="{d}">', s2, count=1)
    s2 = re.sub(r'<meta property="og:title" content="[^"]*">', lambda m: f'<meta property="og:title" content="{t}">', s2, count=1)
    s2 = re.sub(r'<meta property="og:description" content="[^"]*">', lambda m: f'<meta property="og:description" content="{d}">', s2, count=1)
    if s2 != s:
        io.open(p, 'w', encoding='utf-8', newline='\n').write(s2)

# 夕方の更新（15時以降）は「明日」を見出しにする（夜に「明日の服装」で調べる人が多いため）
TD = 1 if NOW.hour >= 15 else 0
TDW = '明日' if TD else '今日'
def mday(d):
    t = NOW + datetime.timedelta(days=d)
    return f'{t.month}/{t.day}（{WD[t.weekday()]}）'
def mshort(d):
    t = NOW + datetime.timedelta(days=d)
    return f'{t.month}/{t.day}'
WASH_S = {'部屋干し': '部屋干し向き', '外干しは午前中に（急な雨に注意）': '外干しは午前中', '外干しOK・よく乾く': '外干しOK・よく乾く', '外干しOK': '外干しOK'}

def city_meta(name, slug, R):
    x = R[TD] or R[0]
    d = TD if R[TD] else 0
    w = '明日' if d else '今日'
    wear = f'{x["top"]}でOK' if x['outer'] == 'いらない' else f'上着は{x["outer"].split("・")[0].split("＋")[0]}'
    title = f'{name}の{w}の服装 {mshort(d)}｜{x["wx"]}{x["hi"]}℃、{wear}'
    desc = f'{name}の{w}{mday(d)}は{x["wx"]}、最高{x["hi"]}℃・最低{x["lo"]}℃、降水確率{x["pop"]}%。日中は{x["top"]}、朝晩の上着は{x["outer"]}。傘は{x["kasa"]}。子どもの服や1週間の天気、時間ごとの気温も。'
    set_meta(f'{slug}/index.html', title, desc)

def sentaku_meta(name, slug, R):
    x = R[TD] or R[0]
    d = TD if R[TD] else 0
    w = '明日' if d else '今日'
    fu = {'ok': '布団も干せる', 'mid': '布団は短めに', 'ng': '布団は干さない方がいい'}[x['fl']]
    title = f'{name}の洗濯指数 {mshort(d)}｜{w}は{WASH_S.get(x["wash"], x["wash"])}・{fu}'
    desc = f'{name}で{w}{mday(d)}、洗濯物を外に干しても大丈夫？ 答えは「{x["wash"]}」。布団は{x["futon"]}。{x["wx"]}、最高{x["hi"]}℃、降水確率{x["pop"]}%、昼の湿度{x["rh"]}%。干せる時間帯・乾く時間・取り込む時刻も表示。'
    set_meta(f'sentaku/{slug}/index.html', title, desc)

def futon_meta(name, slug, R):
    x = R[TD] or R[0]
    d = TD if R[TD] else 0
    w = '明日' if d else '今日'
    title = f'{name}の布団干し指数 {mshort(d)}｜{w}は' + {'ok': '布団を干せる', 'mid': '短めなら干せる', 'ng': '布団を干さない方がいい'}[x['fl']] + ('' if x['fl'] == 'ng' else x['futon'][x['futon'].index('（'):])
    desc = f'{name}で{w}{mday(d)}、布団を外に干しても大丈夫？ 答えは「{x["futon"]}」。{x["wx"]}、最高{x["hi"]}℃、降水確率{x["pop"]}%、昼の湿度{x["rh"]}%。干していい時間帯や花粉・黄砂の注意も表示。'
    set_meta(f'sentaku/futon/{slug}/index.html', title, desc)

def futon_block(name, slug, R):
    t, m = R[0], R[1]
    s = f'<section class="dly" id="daily">{STYLE}<h2>{name}で今日（{dlabel(0)}）布団を外に干せる？</h2>'
    s += f'<p class="s">{name}の今日の布団干しは<b>{t["futon"]}</b>。{t["wx"]}、最高{t["hi"]}℃、降水確率は最大{t["pop"]}%、昼の湿度は{t["rh"]}%くらいです。</p>'
    s += '<table><tr><th></th><th>今日</th>' + ('<th>明日</th>' if m else '') + '</tr>'
    for lab, f in [('布団の外干し', lambda x: x['futon']), ('天気', lambda x: x['wx']), ('最高気温', lambda x: f'{x["hi"]}℃'), ('降水確率', lambda x: f'{x["pop"]}%'), ('昼の湿度', lambda x: f'{x["rh"]}%')]:
        s += f'<tr><th>{lab}</th><td>{f(t)}</td>' + (f'<td>{f(m)}</td>' if m else '') + '</tr>'
    s += f'</table>{UPD}</section>'
    return s

def city_block(name, slug, R):
    t, m = R[0], R[1]
    s = f'<section class="dly" id="daily">{STYLE}<h2>{name}の{dlabel(0)}の服装</h2>'
    s += f'<p class="s">{name}は今日{t["wx"]}、最高{t["hi"]}℃・最低{t["lo"]}℃、降水確率は最大{t["pop"]}%。日中は<b>{t["top"]}</b>、朝晩の上着は<b>{t["outer"]}</b>。傘は{t["kasa"]}。</p>'
    s += '<table><tr><th></th><th>今日 ' + dlabel(0) + '</th>' + (f'<th>明日 {dlabel(1)}</th>' if m else '') + '</tr>'
    rows = [('天気', 'wx'), ('最高／最低', None), ('降水確率', 'pop'), ('日中の服（大人）', 'top'), ('朝晩の上着', 'outer'), ('子どもの服', None), ('傘', 'kasa')]
    for lab, k in rows:
        def cell(x):
            if lab == '最高／最低': return f'{x["hi"]}℃／{x["lo"]}℃'
            if lab == '降水確率': return f'{x["pop"]}%'
            if lab == '子どもの服': return f'{x["ktop"]}（上着：{x["kout"]}）'
            return x[k]
        s += f'<tr><th>{lab}</th><td>{cell(t)}</td>' + (f'<td>{cell(m)}</td>' if m else '') + '</tr>'
    s += f'</table><p>気温ごとの服装は<a href="../kion/{max(0, min(35, t["hi"]))}/">{t["hi"]}度の服装</a>も参考に。洗濯物を外に干せるかは<a href="../sentaku/{slug}/">{name}の洗濯指数</a>で。</p>{UPD}</section>'
    return s

def sentaku_block(name, slug, R):
    t, m = R[0], R[1]
    s = f'<section class="dly" id="daily">{STYLE}<h2>{name}で今日（{dlabel(0)}）洗濯物・布団を外に干せる？</h2>'
    s += f'<p class="s">{name}の今日の洗濯は<b>{t["wash"]}</b>、布団は<b>{t["futon"]}</b>。{t["wx"]}、最高{t["hi"]}℃、降水確率は最大{t["pop"]}%、昼の湿度は{t["rh"]}%くらいです。</p>'
    s += '<table><tr><th></th><th>今日</th>' + ('<th>明日</th>' if m else '') + '</tr>'
    for lab, f in [('洗濯物', lambda x: x['wash']), ('布団の外干し', lambda x: x['futon']), ('天気', lambda x: x['wx']), ('最高気温', lambda x: f'{x["hi"]}℃'), ('降水確率', lambda x: f'{x["pop"]}%'), ('昼の湿度', lambda x: f'{x["rh"]}%')]:
        s += f'<tr><th>{lab}</th><td>{f(t)}</td>' + (f'<td>{f(m)}</td>' if m else '') + '</tr>'
    s += f'</table><p>今日なにを着るかは<a href="../../{slug}/">{name}の今日の服装</a>で。</p>{UPD}</section>'
    return s

def main():
    res = {}
    for name, lat, lon, slug in CITIES:
        w = get(lat, lon)
        if not w: print('skip', slug); continue
        try:
            R = [summarize(w, 0), summarize(w, 1)]
        except Exception as e:
            print('err', slug, e); continue
        if not R[0]: continue
        res[slug] = (name, R)
        put(f'{slug}/index.html', 'DAILY', city_block(name, slug, R))
        put(f'sentaku/{slug}/index.html', 'DAILY', sentaku_block(name, slug, R))
        put(f'sentaku/futon/{slug}/index.html', 'DAILY', futon_block(name, slug, R))
        city_meta(name, slug, R); sentaku_meta(name, slug, R); futon_meta(name, slug, R)
        time.sleep(0.3)
    # 全国の一覧
    rows = ''.join(f'<tr><th><a href="{s}/">{n}</a></th><td>{R[0]["wx"]}</td><td>{R[0]["hi"]}℃／{R[0]["lo"]}℃</td><td>{R[0]["pop"]}%</td><td>{R[0]["top"]}</td><td>{R[0]["outer"]}</td></tr>' for s, (n, R) in res.items())
    allc = f'<section class="dly" id="daily">{STYLE}<h2>全国50都市の今日（{dlabel(0)}）の服装</h2><div style="overflow-x:auto"><table><tr><th>都市</th><th>天気</th><th>最高／最低</th><th>降水確率</th><th>日中の服</th><th>朝晩の上着</th></tr>{rows}</table></div>{UPD}</section>'
    put('index.html', 'DAILY_ALL', allc)
    srows = ''.join(f'<tr><th><a href="{s}/">{n}</a></th><td>{R[0]["wash"]}</td><td>{R[0]["futon"]}</td><td>{R[0]["pop"]}%</td></tr>' for s, (n, R) in res.items())
    put('sentaku/index.html', 'DAILY_ALL', f'<section class="dly" id="daily">{STYLE}<h2>全国の今日（{dlabel(0)}）の洗濯・布団干し</h2><div style="overflow-x:auto"><table><tr><th>都市</th><th>洗濯物</th><th>布団</th><th>降水確率</th></tr>{srows}</table></div>{UPD}</section>')
    # 気温別：今日の最高気温が t℃（±0.5）の都市
    by = {}
    for s, (n, R) in res.items():
        by.setdefault(R[0]['hi'], []).append((n, s, R[0]))
    for t in range(0, 36):
        lst = by.get(t, [])
        if lst:
            html = f'<p>{dlabel(0)}、最高気温が{t}℃前後の予報の都市：</p><ul>' + ''.join(f'<li><a href="../../{s}/">{n}</a>（{x["wx"]}、最高{x["hi"]}℃／最低{x["lo"]}℃、朝晩の上着：{x["outer"]}）</li>' for n, s, x in lst) + f'</ul><p class="small">{NOW.month}月{NOW.day}日 {NOW.hour}時ごろ更新</p>'
        else:
            near = sorted(res.items(), key=lambda kv: abs(kv[1][1][0]['hi'] - t))[:3]
            html = f'<p>{dlabel(0)}は、最高気温がちょうど{t}℃の予報の都市はありません。近いのは ' + '・'.join(f'<a href="../../{s}/">{n}</a>（{R[0]["hi"]}℃）' for s, (n, R) in near) + f' です。</p><p class="small">{NOW.month}月{NOW.day}日 {NOW.hour}時ごろ更新</p>'
        put(f'kion/{t}/index.html', 'TODAY', html)
    krows = ''.join(f'<tr><th><a href="../{s}/">{n}</a></th><td><a href="{max(0, min(35, R[0]["hi"]))}/">{R[0]["hi"]}℃</a></td><td>{R[0]["top"]}</td><td>{R[0]["outer"]}</td></tr>' for s, (n, R) in sorted(res.items(), key=lambda kv: -kv[1][1][0]['hi']))
    put('kion/index.html', 'TODAY', f'<div class="tbl"><table><tr><th>都市</th><th>今日の最高</th><th>日中の服</th><th>朝晩の上着</th></tr>{krows}</table></div><p class="small">{NOW.month}月{NOW.day}日 {NOW.hour}時ごろ更新</p>')
    # サイトマップの更新日
    sp = os.path.join(ROOT, 'sitemap.xml')
    if os.path.exists(sp):
        s = io.open(sp, encoding='utf-8').read()
        io.open(sp, 'w', encoding='utf-8', newline='\n').write(re.sub(r'<lastmod>[^<]*</lastmod>', f'<lastmod>{NOW.date().isoformat()}</lastmod>', s))
    print('ok', len(res), 'cities')

if __name__ == '__main__':
    main()
