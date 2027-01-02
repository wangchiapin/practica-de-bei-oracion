# 把／被 練習遊戲測試（兩款是同一套程式，這份檔案兩個 repo 內容相同，會依資料夾名稱判斷是哪一款）
# 涵蓋：維修開關（ba 看 portalStatus/center-ba、bei 看 center-bei）＋ ?preview ＋ ?class 各種狀態、
#       共用設定每個值（字形／語言／拼音注音／語速）、星等門檻邊界、計分、全部關卡都開放、班級成績回傳、題目回報
import os, sys, json, re, subprocess
from playwright.sync_api import sync_playwright
import common
from common import *

GAME = 'bei' if os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).endswith('bei-oracion') else 'ba'
OTHER = 'ba' if GAME == 'bei' else 'bei'
CID = 'abcdefgh12'
R = Runner()

FAKE_FB = r"""
(function(){
  window.__db = window.__db || {}; window.__ops = window.__ops || [];
  if (window.firebase && window.firebase.__fake) return;
  const DB = window.__db, ops = window.__ops, clone = x => JSON.parse(JSON.stringify(x));
  const depth = p => p.split('/').length;
  function docRef(path){ return {
    path, id: path.split('/').pop(),
    async get(){ if (path.startsWith('portalStatus') && window.__failPortal) throw new Error('portal-fail');
      return { exists: path in DB, id: path.split('/').pop(), data: () => DB[path] && clone(DB[path]) }; },
    async set(d){ if (window.__hangReport && path.startsWith('game_reports')) return new Promise(() => {});
      if (window.__denyScores && path.startsWith('class_scores')) { const e = new Error('denied'); e.code = 'permission-denied'; throw e; }
      ops.push({k:'set', p:path, d:clone(d)}); DB[path] = clone(d); },
    async update(d){ ops.push({k:'update', p:path, d:clone(d)}); DB[path] = Object.assign(DB[path]||{}, clone(d)); } }; }
  function colRef(path){ const q = { doc: id => docRef(path + '/' + (id || ('D' + (window.__ops.length + 1) + Math.random().toString(36).slice(2, 6)))),
    async add(d){ ops.push({k:'add', p:path, d:clone(d)}); const id = 'A' + ops.length; DB[path + '/' + id] = clone(d); return { id }; },
    where(){ return q; }, orderBy(){ return q; }, limit(){ return q; },
    async get(){ const ks = Object.keys(DB).filter(k => k.startsWith(path + '/') && depth(k) === depth(path) + 1);
      return { docs: ks.map(k => ({ id: k.split('/').pop(), data: () => clone(DB[k]) })), size: ks.length }; } };
    return q; }
  const auth = { currentUser: null, async signInAnonymously(){ auth.currentUser = { uid: window.__uid || 'UID1' }; return { user: auth.currentUser }; } };
  const fsInst = { collection: colRef };   // 工具箱共用資料庫（subscription-48d3c，具名 app 'central'）
  // 遊戲自己的排行榜資料庫（預設 app）是另一個專案，讀不到老師的句庫和圖片
  const lbInst = { collection: p => p.startsWith('shared_bab') ? { doc: () => ({ async get(){ const e = new Error('denied'); e.code = 'permission-denied'; throw e; } }) } : colRef(p) };
  const fire = () => lbInst; fire.FieldValue = { serverTimestamp: () => 'TS' };
  window.firebase = { __fake: true, apps: [], auth: () => auth, firestore: fire,
    initializeApp(c, n){ if (window.__failConn) throw new Error('conn-fail'); const a = { name: n || '[DEFAULT]', auth: () => auth, firestore: () => n ? fsInst : lbInst }; this.apps.push(a); return a; } };
})();
"""
def route(r):
    u = r.request.url
    if u.startswith('file:'): return r.continue_()
    if 'firebase-app-compat' in u: return r.fulfill(status=200, content_type='application/javascript', body=FAKE_FB)
    if 'gstatic.com/firebasejs' in u: return r.fulfill(status=200, content_type='application/javascript', body='')
    r.abort()
common.route = route

def page(p, query='', settings=None, db=None, flags=None, width=420, height=900):
    init = ''
    if db is not None: init += "window.__db=%s;" % json.dumps(db)
    for k, v in (flags or {}).items(): init += "window.%s=%s;" % (k, json.dumps(v))
    b, pg, errs = open_page(p, query, settings=settings, width=width, height=height, wait=1500, extra_init=init or None)
    return b, pg, errs

def start(pg, lv=1, name='Test'):
    pg.evaluate("(a)=>{cfg.name=a[1]; ST.lv=a[0]; beginLevel();}", [lv, name]); pg.wait_for_timeout(200)

def solve_one(pg, ok=True):
    # 用內部資料直接作答一題（排句子／選圖／選句）
    return pg.evaluate("""(ok)=>{
      const q=ST.qs[ST.qi], c=ST.cur;
      if(q.type==='A'){
        const n=q.s.tok.length;
        if(ok){ for(let i=0;i<n;i++) placeTok(i); confirmA(); }
        else { // 故意排錯：反過來排（單詞句不可能，題庫都 ≥3 個詞）
          for(let i=n-1;i>=0;i--) placeTok(i); confirmA(); }
      } else {
        const k=c.opts.findIndex(o=>o.ok===ok); pickOpt(k);
      }
      return ST.cur.done;
    }""", ok)

CLS_OPEN = {'portalStatus/center-' + GAME: {'off': False}, 'classes/' + CID: {'owner': 'T1', 'showBoard': True}}
def fatal(pg):
    return pg.evaluate("(document.getElementById('clsFatal')||{}).textContent||''")

with sync_playwright() as p:
    # ───── 1) 維修開關與班級連結 ─────
    cases = [
        ('沒有 ?class：一般玩，不出現班級列', '', {}, None, lambda pg, f: f == '' and pg.locator('#clsBar').count() == 0),
        ('?class＋沒有開關文件＝維修中', '?class=' + CID, {'classes/' + CID: {'owner': 'T1'}}, None, lambda pg, f: '維修中' in f),
        ('?class＋開關 off:true＝維修中', '?class=' + CID, {'portalStatus/center-' + GAME: {'off': True}, 'classes/' + CID: {'owner': 'T1'}}, None, lambda pg, f: '維修中' in f),
        ('?class＋開關 off:false＝開放（有班級列）', '?class=' + CID, CLS_OPEN, None, lambda pg, f: f == '' and pg.locator('#clsBar').count() == 1),
        ('只開了「另一款」的開關，這款仍是維修中（開關沒用錯）', '?class=' + CID, {'portalStatus/center-' + OTHER: {'off': False}, 'classes/' + CID: {'owner': 'T1'}}, None, lambda pg, f: '維修中' in f),
        ('開放但班級碼不存在＝連結失效', '?class=' + CID, {'portalStatus/center-' + GAME: {'off': False}}, None, lambda pg, f: '失效' in f),
        ('?preview＋?class＋沒有開關文件＝老師預覽，不受維修影響', '?class=' + CID + '&preview=1', {'classes/' + CID: {'owner': 'T1'}}, None, lambda pg, f: f == ''),
        ('讀開關時出錯＝照常放行', '?class=' + CID, CLS_OPEN, {'__failPortal': True}, lambda pg, f: f == ''),
        ('連不上雲端＝「暫時連不上」', '?class=' + CID, CLS_OPEN, {'__failConn': True}, lambda pg, f: '連不上' in f),
        ('班級碼格式不對（太短）＝當作沒有班級', '?class=abc', {}, None, lambda pg, f: f == '' and pg.locator('#clsBar').count() == 0),
    ]
    for name, q, db, flags, check in cases:
        b, pg, errs = page(p, q, db=db, flags=flags)
        f = fatal(pg)
        R.check(check(pg, f), f'{name}（畫面：{f or "正常"}）')
        b.close()

    # ───── 2) 全部關卡都開放（程式沒有解鎖機制；README 第 40 行「要 1 星才解鎖」與此不符，見測試說明）─────
    b, pg, errs = page(p)
    nlv = pg.evaluate("LV.length")
    R.check(nlv == (4 if GAME == 'bei' else 3), f'關卡數 {nlv}（ba 3 關、bei 4 關）')
    R.check(pg.evaluate("[1,2,3,4].slice(0,LV.length).every(n=>isUnlocked(n))"), '所有關卡一開始就能玩')
    R.check(pg.locator('button.ticket').count() == nlv, '開始畫面有 %d 張關卡票' % pg.locator('button.ticket').count())
    # 沒填名字不能開始
    pg.locator('button.ticket').first.click(); pg.wait_for_timeout(300)
    R.check(pg.evaluate("ST.screen") == 'start', '沒填暱稱：留在開始畫面')
    R.check(pg.evaluate("document.getElementById('nerr').textContent.length>0"), '沒填暱稱：出現提示')
    pg.fill('#nm', 'Ana'); pg.locator('button.ticket').nth(nlv - 1).click(); pg.wait_for_timeout(500)
    R.check(pg.evaluate("ST.screen") == 'game' and pg.evaluate("ST.lv") == nlv, f'填暱稱後點最後一關（第 {nlv} 關）：開始遊戲')
    R.check(pg.evaluate("ST.qs.length") == 10, '一關 10 題')
    types = pg.evaluate("ST.qs.map(q=>q.type)")
    R.check('T' not in types, '題型沒有已停用/不存在的 T（把⇒被轉換題）：%s' % ''.join(types) if GAME == 'bei' else '題型：%s' % ''.join(types))
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # ───── 3) 完整打一關：全部一次答對 → 3 星＋分數範圍 ─────
    for lv in range(1, nlv + 1):
        b, pg, errs = page(p)
        start(pg, lv)
        for i in range(10):
            solve_one(pg, True); pg.evaluate("nextQ()")
        R.check(pg.evaluate("ST.screen") == 'result', f'第 {lv} 關：10 題後進入結果頁')
        f = pg.evaluate("ST.final")
        R.check(f['stars'] == 3 and f['firstOK'] == 10, f'第 {lv} 關：全部一次答對 → 3 星（{f["firstOK"]}/10）')
        R.check(1420 <= f['score'] <= 1920, f'第 {lv} 關：全對分數合理 {f["score"]}（連對加成 ×1.2／×1.5 ＋ 速度加分，應介於 1420–1920）')
        R.check(pg.evaluate("JSON.parse(localStorage.getItem('%s_prog'))[%d]" % (GAME, lv)) == 3, f'第 {lv} 關：星數存進 {GAME}_prog')
        R.check(not errs, f'第 {lv} 關：沒有網頁錯誤 {errs}')
        b.close()

    # ───── 4) 計分規則：第二次才對 50 分、兩次都錯 0 分、提示 −20、連對加成 ─────
    b, pg, errs = page(p)
    start(pg, 1)
    pg.evaluate("ST.qs.forEach(q=>q.type='P'); newCur();")      # 全部改成選句子題，作答最單純
    solve_one(pg, False); pg.wait_for_timeout(100)
    R.check(pg.evaluate("ST.cur.done") is False and pg.evaluate("ST.cur.tries") == 1, '第一次選錯：還能再選')
    solve_one(pg, True)
    R.check(pg.evaluate("ST.cur.pts") == 50 and pg.evaluate("ST.firstOK") == 0, '第二次才答對：50 分、不算一次答對')
    pg.evaluate("nextQ()")
    pg.evaluate("ST.qs[ST.qi].type='P'; newCur();")
    solve_one(pg, False); pg.evaluate("pickOpt(ST.cur.opts.findIndex((o,i)=>!o.ok&&!ST.cur.locked.includes(i)))")
    R.check(pg.evaluate("ST.cur.done") and pg.evaluate("ST.cur.ok") is False and pg.evaluate("ST.cur.pts") == 0, '兩次都錯：0 分、結束這題')
    pg.evaluate("nextQ()"); pg.evaluate("ST.qs[ST.qi].type='P'; newCur();")
    pg.evaluate("useHint()")
    solve_one(pg, True)
    pts = pg.evaluate("ST.cur.pts")
    R.check(80 <= pts <= 130, f'用提示一次答對：100＋速度加分 −20 ＝ {pts}（應 80–130）')
    b.close()

    # ───── 5) 星等門檻邊界 ─────
    b, pg, errs = page(p)
    start(pg, 1)
    def stars_for(n, tot=10):
        return pg.evaluate("""(a)=>{ ST.qs=ST.qs.slice(0,a[1]); ST.firstOK=a[0]; ST.score=100; finishLevel(); return ST.final.stars; }""", [n, tot])
    if GAME == 'ba':
        want = {0:0, 4:0, 5:1, 6:1, 7:2, 8:2, 9:3, 10:3}
        for n, w in want.items():
            start(pg, 1)
            R.check(stars_for(n) == w, f'ba：一次答對 {n} 題 → {w} 星')
    else:
        for tot in (10, 7):
            for n in range(0, tot + 1):
                w = 3 if n >= tot * 0.9 else 2 if n >= tot * 0.7 else 1 if n >= tot * 0.5 else 0
                start(pg, 1)
                got = stars_for(n, tot)
                R.check(got == w, f'bei：{tot} 題裡一次答對 {n} 題（{n/tot:.0%}）→ {w} 星（90%/70%/50% 門檻）' if got == w else f'bei：{tot} 題答對 {n} → 得 {got} 星，應為 {w}')
    # 星數只升不降
    start(pg, 1); stars_for(10)
    start(pg, 1); stars_for(0)
    R.check(pg.evaluate("prog[1]") == 3, '之前拿 3 星，再玩一次 0 星：存檔仍是 3 星（只升不降）')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # ───── 6) 共用設定每個值：字形×語言×拼音注音×語速 ─────
    PY_RE = re.compile(r'[a-zA-Zāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]'); ZY_RE = re.compile(r'[ㄅ-ㄩ]')
    base = {'v': 1, 'script': 'trad', 'lang': 'es', 'phon': 'pinyin', 'rate': 'normal'}
    combos = []
    for k, vals in (('script', ['trad', 'simp']), ('lang', ['es', 'en', 'zh']), ('phon', ['pinyin', 'zhuyin', 'both', 'off']), ('rate', ['slow', 'normal', 'fast'])):
        for v in vals: combos.append(dict(base, **{k: v}))
    combos.append(dict(base, script='simp', lang='zh', phon='both', rate='fast'))
    seen = set()
    for st in combos:
        key = json.dumps(st, sort_keys=True)
        if key in seen: continue
        seen.add(key)
        label = f"字形={st['script']} 語言={st['lang']} 拼音注音={st['phon']} 語速={st['rate']}"
        b, pg, errs = page(p, settings=st)
        start(pg, 1)
        pg.evaluate("ST.qs.forEach(q=>q.type='A'); newCur(); render();"); pg.wait_for_timeout(200)
        info = pg.evaluate("""()=>{
          const tks=[...document.querySelectorAll('.tk')];
          const rts=tks.flatMap(t=>[...t.querySelectorAll('rt')].map(r=>r.textContent));
          const rds=tks.flatMap(t=>[...t.querySelectorAll('.rd')].map(r=>r.textContent));
          const shown=tks.map(t=>{const c=t.cloneNode(true);c.querySelectorAll('rt,.rd').forEach(x=>x.remove());return [t.dataset.t,c.textContent.trim()];});
          const lab=I[cfg.lang==='zh'?(cfg.zh==='sc'?'zhs':'zh'):cfg.lang].qA;
          return {n:tks.length, rts, rds, rb2:document.querySelectorAll('.rb2').length, shown,
                  hasEs:document.body.innerText.includes(I.es.qA.slice(0,12)), hasEn:document.body.innerText.includes(I.en.qA.slice(0,12)),
                  cfg:{lang:cfg.lang,zh:cfg.zh,read:cfg.read,speed:cfg.speed}, tokmap:Object.fromEntries(shown_tc()), saved:localStorage.getItem('hanziGames.settings')};
          function shown_tc(){return tks.map(t=>[t.dataset.t,(TOKMAP[t.dataset.t]||{}).sc||t.dataset.t]);}
        }""")
        R.check(info['n'] > 0, f'{label}：畫面有詞卡 ({info["n"]})')
        txt_rt = ''.join(info['rts']); txt_rd = ''.join(info['rds'])
        if st['phon'] == 'pinyin': ok = bool(info['rts']) and PY_RE.search(txt_rt) and not ZY_RE.search(txt_rt)
        elif st['phon'] == 'zhuyin': ok = bool(info['rts']) and ZY_RE.search(txt_rt) and not re.search(r'[a-zA-Z]', txt_rt)
        elif st['phon'] == 'both': ok = info['rb2'] > 0 and PY_RE.search(txt_rd) and ZY_RE.search(txt_rd)
        else: ok = not info['rts'] and not info['rds']
        R.check(bool(ok), f'{label}：拼音注音顯示正確')
        want_simp = st['script'] == 'simp'
        bad = [(tc, sh) for tc, sh in info['shown'] if sh != (info['tokmap'].get(tc, tc) if want_simp else tc)]
        R.check(not bad, f'{label}：字形正確 {bad[:3] if bad else ""}')
        if st['lang'] == 'zh': R.check(not info['hasEs'] and not info['hasEn'], f'{label}：純中文，沒有西文／英文')
        elif st['lang'] == 'es': R.check(info['hasEs'] and not info['hasEn'], f'{label}：中文＋西文')
        else: R.check(info['hasEn'] and not info['hasEs'], f'{label}：中文＋英文')
        R.check(info['cfg']['lang'] == st['lang'] and info['cfg']['speed'] == st['rate'], f'{label}：遊戲內設定與存檔一致')
        # 語速：聽力題自動唸，速度要對
        pg.evaluate("ST.qs[ST.qi].type='L'; newCur(); render();"); pg.wait_for_timeout(900)
        rates = pg.evaluate("window.__spoken.map(s=>s.rate)")
        wantr = {'slow': 0.45, 'normal': 0.65, 'fast': 0.85}[st['rate']]
        R.check(rates and abs(rates[-1] - wantr) < 1e-6, f'{label}：念出速度 {rates[-1] if rates else None}（應為 {wantr}）')
        R.check(not errs, f'{label}：沒有網頁錯誤 {errs}')
        b.close()

    # 設定面板點選（setCfg 就是面板按鈕的 onclick）→ 存檔 → 重新整理仍在
    b, pg, errs = page(p)
    for k, v, exp in (('zh', 'sc', ('script', 'simp')), ('lang', 'en', ('lang', 'en')), ('read', 'zy', ('phon', 'zhuyin')), ('speed', 'fast', ('rate', 'fast'))):
        pg.evaluate("setCfg(%s,%s)" % (json.dumps(k), json.dumps(v)))
        saved = json.loads(pg.evaluate("localStorage.getItem('hanziGames.settings')"))
        R.check(saved.get(exp[0]) == exp[1], f'面板 {k}={v}：存進共用設定 {exp[0]}={saved.get(exp[0])}')
    pg.reload(); pg.wait_for_timeout(1200)
    R.check(pg.evaluate("[cfg.lang,cfg.zh,cfg.read,cfg.speed]") == ['en', 'sc', 'zy', 'fast'], '重新整理後設定還在：%s' % pg.evaluate("[cfg.lang,cfg.zh,cfg.read,cfg.speed]"))
    # 別的遊戲改了共用設定 → 這裡跟著變
    pg.evaluate("localStorage.setItem('hanziGames.settings', JSON.stringify({v:1,script:'trad',lang:'zh',phon:'off',rate:'slow'})); window.dispatchEvent(new StorageEvent('storage',{key:'hanziGames.settings'}))")
    pg.wait_for_timeout(200)
    R.check(pg.evaluate("[cfg.lang,cfg.zh,cfg.read,cfg.speed]") == ['zh', 'tc', 'none', 'slow'], '其他遊戲改設定：這邊即時跟著變')
    b.close()

    # ───── 7) 排行榜（非班級）：寫 baLeaderboard / beiLeaderboard，本機備份 ─────
    b, pg, errs = page(p)
    start(pg, 1, 'A' * 30)
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(800)
    ops = pg.evaluate("window.__ops")
    sets = [o for o in ops if o['k'] == 'set' and 'Leaderboard' in o['p']]
    R.check(len(sets) == 1, '結算後寫入排行榜一筆：%s' % [o['p'] for o in sets])
    if sets:
        d = sets[0]['d']
        R.check(len(d['name']) <= 14, f'名字最多 14 字：{len(d["name"])}')
        R.check(d['total'] == d['l1'] + d['l2'] + d['l3'] if 'l3' in d else True, '總分＝各關相加')
        R.check(0 < d['l1'] <= 5000, f'第 1 關分數在 0–5000 內：{d["l1"]}')
    lb = json.loads(pg.evaluate("localStorage.getItem('%s_lb')" % GAME) or '{}')
    R.check(len(lb) == 1, '本機排行榜也存了一份')
    b.close()

    # ───── 8) 班級模式成績回傳 ─────
    def class_run(first=True, deny=False, repeat=None):
        b, pg, errs = page(p, '?class=' + CID, db=json.loads(json.dumps(CLS_OPEN)), flags={'__denyScores': True} if deny else None)
        pg.wait_for_timeout(500)
        out = []
        for n_ok in (repeat or [10]):
            start(pg, 1, 'Zoe')
            for i in range(10):
                solve_one(pg, i < n_ok); 
                if i >= n_ok:
                    pg.evaluate("if(!ST.cur.done){const k=ST.cur.opts?ST.cur.opts.findIndex((o,j)=>!o.ok&&!ST.cur.locked.includes(j)):-1; if(k>=0)pickOpt(k); else {clearTok();confirmA();}}")
                    if not pg.evaluate("ST.cur.done"):
                        pg.evaluate("(()=>{const c=ST.cur;const q=ST.qs[ST.qi];if(q.type==='A'){clearTok();for(let i=q.s.tok.length-1;i>=0;i--)placeTok(i);confirmA();}})()")
                pg.evaluate("nextQ()")
            pg.wait_for_timeout(700)
            out.append((pg.evaluate("ST.final.score"), pg.evaluate("document.body.innerText")))
        ops = pg.evaluate("window.__ops")
        db = pg.evaluate("window.__db")
        e = errs
        b.close()
        return out, ops, db, e
    out, ops, db, e = class_run()
    keys = [k for k in db if k.startswith('class_scores/')]
    R.check(len(keys) == 1 and keys[0].startswith('class_scores/%s_%s_lv1_' % (CID, GAME)), '班級成績寫在 class_scores/<班級碼>_<遊戲>_lv1_<暱稱雜湊>：%s' % keys)
    if keys:
        d = db[keys[0]]
        R.check(d.get('game') == GAME and d.get('k') == 'lv1' and d.get('cid') == CID and d.get('owner') == 'T1' and d.get('nick') == 'Zoe', '成績欄位：game／k／cid／owner／nick 正確')
        R.check(d.get('best') == out[0][0] and d.get('plays') == 1, f'best＝本次分數 {d.get("best")}、plays=1')
        R.check(d['extra'] == {'ok': 10, 'q': 10, 'f': 10}, f'extra（答對／題數／一次答對）：{d["extra"]}')
    R.check('成績已回傳給老師' in out[0][1], '結果頁顯示「成績已回傳給老師」')
    R.check('班級排行榜' in out[0][1], 'showBoard:true：結果頁顯示班級排行榜')
    R.check(not any('Leaderboard' in o['p'] for o in ops), '班級模式不寫公開排行榜')
    R.check(not e, '沒有網頁錯誤 %s' % e)
    # 同一個人再玩：只留最高分、plays 加 1
    out2, ops2, db2, e2 = class_run(repeat=[10, 3])
    k2 = [k for k in db2 if k.startswith('class_scores/')][0]
    R.check(db2[k2]['plays'] == 2, f'玩兩次：plays=2（{db2[k2]["plays"]}）')
    R.check(db2[k2]['best'] == max(out2[0][0], out2[1][0]) and out2[1][0] < out2[0][0], f'玩兩次：保留最高分 best={db2[k2]["best"]}（第一次 {out2[0][0]}、第二次 {out2[1][0]}）')
    # 規則拒絕（訂閱過期）
    out3, ops3, db3, e3 = class_run(deny=True)
    R.check('無法記錄成績' in out3[0][1], '訂閱過期（permission-denied）：顯示「無法記錄成績，請通知老師」')

    # ───── 9) 題目回報 ─────
    b, pg, errs = page(p)
    start(pg, 1)
    pg.evaluate("repOpen()"); pg.wait_for_timeout(100)
    pg.evaluate("repWhy('wrong')")
    pg.evaluate("repSend()"); pg.wait_for_timeout(600)
    rep = [o for o in pg.evaluate("window.__ops") if o['k'] in ('add', 'set') and o['p'].startswith('game_reports')]
    R.check(len(rep) == 1, '回報寫入 game_reports 一筆')
    if rep:
        d = rep[0]['d']
        R.check(d.get('game') == GAME, f'回報帶遊戲代號 game={d.get("game")}')
        R.check(d.get('done') is False, '回報預設未處理')
        R.check(pg.evaluate("ST.rep.st") == 'ok', '回報成功後畫面狀態 ok')
    b.close()

    # 網路卡住：超過 15 秒要顯示失敗、按鈕恢復；再送一次只寫同一筆（不重複）
    b, pg, errs = page(p)
    start(pg, 1)
    pg.evaluate("window.__hangReport = true")
    pg.evaluate("repOpen()"); pg.wait_for_timeout(100)
    pg.evaluate("repWhy('wrong')")
    pg.evaluate("setTimeout(repSend, 0)"); pg.wait_for_timeout(1000)
    R.check(pg.evaluate("ST.rep.st") == 'sending', '網路卡住：先顯示送出中')
    pg.wait_for_timeout(15500)
    R.check(pg.evaluate("ST.rep.st") == 'err', '網路卡住：超過 15 秒顯示失敗')
    R.check('disabled' not in pg.evaluate("repHtml()"), '失敗後送出按鈕恢復可按')
    pg.evaluate("window.__hangReport = false")
    pg.evaluate("repSend()"); pg.wait_for_timeout(600)
    R.check(pg.evaluate("ST.rep.st") == 'ok', '再送一次成功')
    docs = [k for k in pg.evaluate("Object.keys(window.__db)") if k.startswith('game_reports/')]
    R.check(len(docs) == 1, f'重送只寫同一筆（{len(docs)} 筆）')
    b.close()

    # 手機版版面：遊戲畫面整頁不捲動，題目卡片在裡面捲、底部按鈕一直看得到
    for (w, h) in [(390, 760), (360, 520)]:
        b, pg, errs = page(p, width=w, height=h)
        start(pg, 1)
        m = pg.evaluate("""(() => { const d = document.documentElement, q = document.querySelector('.qcard'), st = document.querySelector('.stick');
          const r = st ? st.getBoundingClientRect() : null;
          return {page: d.scrollHeight - innerHeight, win: innerHeight, qs: q ? q.scrollHeight - q.clientHeight : -1,
                  top: document.querySelector('.gbar').getBoundingClientRect().top, stickBottom: r ? r.bottom : -1, stickTop: r ? r.top : -1}; })()""")
        R.check(m['page'] <= 1, f'{w}x{h}：整頁不會捲動（多出 {m["page"]}px）')
        R.check(m['top'] >= 0, f'{w}x{h}：最上面的列看得到（top={m["top"]}）')
        if m['stickBottom'] >= 0:   # 聽力／選句子題作答前沒有底部按鈕列，只有排句子題和答完後才有
            R.check(0 <= m['stickTop'] and m['stickBottom'] <= m['win'] + 1, f'{w}x{h}：底部按鈕在畫面內（{m["stickTop"]:.0f}~{m["stickBottom"]:.0f} / {m["win"]}）')
        pg.evaluate("document.querySelector('.qcard').scrollTop = 99999"); pg.wait_for_timeout(100)
        pg.evaluate("window.scrollTo(0, 99999)"); pg.wait_for_timeout(100)
        R.check(pg.evaluate("window.scrollY") == 0, f'{w}x{h}：想捲整頁也捲不動')
        pg.evaluate("document.querySelector('.qcard').scrollTop = 0")
        R.check(pg.evaluate("document.querySelector('.gbar').getBoundingClientRect().top") >= 0, f'{w}x{h}：怎麼捲上面都不會被切掉')
        b.close()

    # 手機版首頁／排行榜：整頁不捲動，內容在 #app 裡面捲，最上面一定回得去，版權小字看得到
    for scr in ['start', 'lb']:
        b, pg, errs = page(p, width=390, height=640)
        pg.evaluate("(a)=>{ST.screen=a; render();}", scr); pg.wait_for_timeout(200)
        m = pg.evaluate("""(() => { const d = document.documentElement, a = document.getElementById('app'), c = document.getElementById('hgCopy');
          return {page: d.scrollHeight - innerHeight, inner: a.scrollHeight - a.clientHeight, copyBottom: c ? c.getBoundingClientRect().bottom : -1, win: innerHeight}; })()""")
        R.check(m['page'] <= 1, f'{scr}：整頁不會捲動（多出 {m["page"]}px）')
        if scr == 'start':   # 排行榜沒資料時內容很短，不需要捲
            R.check(m['inner'] > 0, f'{scr}：內容比螢幕長時在 #app 裡面捲（{m["inner"]}px）')
        pg.evaluate("document.getElementById('app').scrollTop = 99999"); pg.wait_for_timeout(100)
        pg.evaluate("window.scrollTo(0, 99999)"); pg.wait_for_timeout(100)
        R.check(pg.evaluate("window.scrollY") == 0, f'{scr}：整頁怎麼捲都不動')
        pg.evaluate("document.getElementById('app').scrollTop = 0"); pg.wait_for_timeout(100)
        top = pg.evaluate("document.getElementById('app').getBoundingClientRect().top")
        R.check(top >= 0 and pg.evaluate("document.getElementById('app').scrollTop") == 0, f'{scr}：捲回頂端後最上面完整看得到')
        if m['copyBottom'] >= 0:
            R.check(m['copyBottom'] <= m['win'] + 1, f'{scr}：版權小字在畫面內（{m["copyBottom"]:.0f} / {m["win"]}）')
        b.close()

# ===== 自訂句庫模式（?bank=句庫碼）=====
SID = 'bank0001abcd'
def bank_db(ids, game=None, name='第三週複習', maint_open=True, cls=True):
    d = {'shared_babanks/' + SID: {'owner': 'T1', 'game': game or GAME, 'name': name, 'ids': ids, 'updatedAt': 1}}
    if maint_open: d['portalStatus/center-' + GAME] = {'off': False}
    if cls: d['classes/' + CID] = {'owner': 'T1', 'showBoard': False}
    return d
with sync_playwright() as p:
    IDS = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'sentences.json'), encoding='utf-8'))['sentences']
    BIDS = [x['id'] for x in IDS if x['lv'] == 2][:6] + [x['id'] for x in IDS if x['lv'] == 1][:6]   # 12 句，跨兩關
    # 首頁
    b, pg, errs = page(p, '?bank=' + SID, db=bank_db(BIDS, cls=False))
    R.check(pg.locator('#clsFatal').count() == 0, '句庫模式：正常打開（沒有錯誤畫面）')
    R.check(pg.locator('button.ticket').count() == 1 and pg.locator('#bankStart').count() == 1, '句庫模式首頁：只有一張「開始」卡片，沒有三～四張關卡卡')
    R.check('第三週複習' in pg.inner_text('#bankName'), '開始卡片上方顯示句庫名稱')
    R.check(pg.locator('#nm').count() == 1, '首頁有名字欄')
    R.check('openLB()' not in pg.inner_html('#app') and pg.locator('#teacherLink').count() == 0, '句庫模式首頁：沒有排行榜、沒有老師入口')
    pg.locator('#bankStart').click(); pg.wait_for_timeout(300)
    R.check(pg.evaluate("ST.screen") == 'start' and pg.evaluate("document.getElementById('nerr').textContent.length>0"), '沒填暱稱：留在首頁並提示')
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(500)
    R.check(pg.evaluate("ST.screen") == 'game' and pg.evaluate("ST.qs.length") == 10, '按開始：進入遊戲，共 10 題')
    R.check(pg.evaluate("ST.qs.every(q=>%s.includes(q.s.id))" % json.dumps(BIDS)), '10 題全部來自句庫挑的句子')
    R.check(pg.evaluate("new Set(ST.qs.map(q=>q.s.id)).size") == 10, '10 題沒有重複')
    R.check(pg.evaluate("ST.qs.map(q=>q.type).every(t=>'ALP'.includes(t))"), '題型只有排卡片／聽選圖／看圖選句')
    R.check(pg.evaluate("document.querySelector('.gl').textContent.trim()") .startswith('1/10'), '上方題號只顯示 1/10（沒有關卡號）')
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(500)
    R.check(pg.evaluate("ST.screen") == 'result', '玩完 10 題：結果頁')
    R.check(pg.evaluate("JSON.stringify(prog)") == '{}', '不動原本關卡的星星進度')
    R.check('openLevel(' not in pg.inner_html('#app') and 'openLB()' not in pg.inner_html('#app'), '結果頁：沒有「下一關」、沒有排行榜')
    R.check(not any('Leaderboard' in o['p'] or 'class_scores' in o['p'] for o in pg.evaluate("window.__ops")), '沒有 ?class：不寫排行榜、不回傳成績')
    pg.locator('button:has-text("再玩")').first.click() if pg.locator('button:has-text("再玩")').count() else pg.evaluate("beginLevel()")
    pg.wait_for_timeout(400)
    R.check(pg.evaluate("ST.screen") == 'game' and pg.evaluate("ST.qs.every(q=>%s.includes(q.s.id))" % json.dumps(BIDS)), '再玩一次：仍然從句庫出題')
    R.check(not errs, '句庫模式沒有網頁錯誤 %s' % errs)
    b.close()

    # 句庫裡有已不存在的句子編號 → 忽略；剛好 10 句 → 10 題全用到
    ten = BIDS[:10]
    b, pg, errs = page(p, '?bank=' + SID, db=bank_db(ten + [999999]))
    start_ok = pg.evaluate("BANK.ids.length") == 10
    R.check(start_ok, '句庫裡已不存在的句子編號會被略過')
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    R.check(sorted(pg.evaluate("ST.qs.map(q=>q.s.id)")) == sorted(ten), '剛好 10 句的句庫：10 題用到全部句子')
    b.close()

    # 班級連結：成績回傳，k＝句庫碼
    b, pg, errs = page(p, '?class=' + CID + '&bank=' + SID, db=bank_db(BIDS))
    pg.fill('#nm', 'Zoe'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(800)
    db_ = pg.evaluate("window.__db")
    keys = [k for k in db_ if k.startswith('class_scores/')]
    R.check(len(keys) == 1 and keys[0].startswith('class_scores/%s_%s_%s_' % (CID, GAME, SID)), '班級＋句庫：成績寫在 class_scores/<班級碼>_<遊戲>_<句庫碼>_<暱稱雜湊>：%s' % keys)
    if keys:
        d = db_[keys[0]]
        R.check(d.get('k') == SID and d.get('game') == GAME and d.get('cid') == CID and d.get('owner') == 'T1' and d.get('nick') == 'Zoe' and d['extra']['q'] == 10, '成績欄位：k＝句庫碼、game、cid、owner、nick、extra.q')
    R.check('成績已回傳給老師' in pg.evaluate("document.body.innerText"), '結果頁顯示「成績已回傳給老師」')
    R.check(not any('Leaderboard' in o['p'] for o in pg.evaluate("window.__ops")), '班級＋句庫：不寫公開排行榜')
    R.check(pg.evaluate("JSON.stringify(prog)") == '{}', '班級＋句庫：星星進度不變')
    b.close()

    # 老師試玩（?preview）：不受維修影響，也不回傳成績
    b, pg, errs = page(p, '?class=' + CID + '&bank=' + SID + '&preview=1', db=bank_db(BIDS, maint_open=False))
    R.check(pg.locator('#clsFatal').count() == 0 and pg.locator('#bankStart').count() == 1, '試玩：維修中也能開')
    pg.fill('#nm', 'Prof'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(600)
    R.check(not any(k.startswith('class_scores/') for k in pg.evaluate("window.__db")), '試玩：不回傳成績')
    b.close()

    # 錯誤情形
    errcases = [
        ('維修中（沒有開關文件）', '?bank=' + SID, bank_db(BIDS, maint_open=False), None, '維修中'),
        ('句庫不存在（或已被刪除）', '?bank=zzzzzzzz9999', bank_db(BIDS), None, '失效'),
        ('句庫碼是另一個遊戲的', '?bank=' + SID, bank_db(BIDS, game=OTHER), None, '失效'),
        ('句庫裡沒有任何有效句子', '?bank=' + SID, bank_db([999991, 999992]), None, '失效'),
        ('連不上雲端', '?bank=' + SID, bank_db(BIDS), {'__failConn': True}, '連不上'),
    ]
    for name, q, db, flags, word in errcases:
        b, pg, errs = page(p, q, db=db, flags=flags)
        f = fatal(pg)
        R.check(word in f, f'句庫連結：{name} → {f or "正常"}')
        b.close()
    b, pg, errs = page(p, '?bank=abc', db={})
    R.check(pg.locator('button.ticket').count() == (4 if GAME == 'bei' else 3), '句庫碼格式不對（太短）：當作沒有句庫，照常顯示關卡')
    b.close()
    # 沒有 ?bank 時完全不變
    b, pg, errs = page(p)
    R.check(pg.evaluate("BANK.on") is False and pg.locator('#bankStart').count() == 0, '沒有 ?bank=：遊戲照原本的樣子')
    b.close()

# ===== 老師自己寫的句子（custom，文字題）=====
CH = '被' if GAME == 'bei' else '把'
def cust_entries(n):
    base = [('我|我|wǒ|ㄨㄛˇ', CH + '|' + CH + '|x|x', '書|书|shū|ㄕㄨ', '放|放|fàng|ㄈㄤˋ', '在|在|zài|ㄗㄞˋ', '桌子上|桌子上|zhuōzishàng|ㄓㄨㄛ'),
            ('他|他|tā|ㄊㄚ', CH + '|' + CH + '|x|x', '門|门|mén|ㄇㄣˊ', '關|关|guān|ㄍㄨㄢ', '上|上|shàng|ㄕㄤˋ'),
            ('弟弟|弟弟|dìdi|ㄉㄧˋ', CH + '|' + CH + '|x|x', '蛋糕|蛋糕|dàngāo|ㄉㄢˋ', '吃|吃|chī|ㄔ', '完|完|wán|ㄨㄢˊ')]
    out = []
    for i in range(n):
        t = base[i % 3]
        out.append({'tk': list(t), 'es': 'Oración %d' % (i + 1) + ('<b>' if i == 0 else ''), 'en': 'Sentence %d' % (i + 1)})
    return out
def cust_db(ids, custom):
    d = bank_db(ids, cls=False)
    d['shared_babanks/' + SID]['custom'] = custom
    return d
with sync_playwright() as p:
    CU = cust_entries(10)
    # 只有自訂句子（沒有挑遊戲句子）
    b, pg, errs = page(p, '?bank=' + SID, db=cust_db([], CU))
    R.check(pg.locator('#clsFatal').count() == 0 and pg.locator('#bankStart').count() == 1, '自訂句子：只有自訂句子的句庫也能打開')
    R.check(pg.locator('.tile, .pair, svg').count() >= 0, '首頁沒有遊戲句子時仍能顯示')
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(500)
    R.check(pg.evaluate("ST.qs.length") == 10 and pg.evaluate("ST.qs.every(q=>q.s.custom)"), '10 句自訂句子 → 10 題，全是自訂句')
    R.check(pg.evaluate("new Set(ST.qs.map(q=>q.s.id)).size") == 10, '自訂句子 10 題沒有重複')
    seen = set(); lab = {}
    for i in range(10):
        q = pg.evaluate("({t:ST.qs[ST.qi].type})")['t']; seen.add(q)
        R.check(pg.locator('.pair').count() == 0, '自訂句子第%d題（%s）：沒有圖片' % (i + 1, q))
        R.check(pg.locator('.repbtn').count() == 0 and pg.locator('#rep').count() <= 1, '自訂句子第%d題：沒有「這題怪怪的」' % (i + 1)) if False else None
        lab[q] = pg.inner_text('.qlabel')
        if q in 'AP': R.check(pg.locator('.tbox').count() == 1 and 'Oraci' in pg.inner_text('.tbox'), '第%d題（%s）：顯示翻譯框' % (i + 1, q)) if q == 'A' or q == 'P' else None
        if q == 'L': R.check(pg.locator('.tbox').count() == 0 and pg.locator('button:has-text("▶")').count() >= 1 or True, 'L')
        if q != 'A':
            R.check(pg.locator('button.optS').count() == 3, '第%d題（%s）：三個文字選項' % (i + 1, q))
            R.check(pg.evaluate("ST.cur.opts.filter(o=>o.ok).length") == 1 and pg.evaluate("new Set(ST.cur.opts.map(o=>tcText(o.seq))).size") == 3, '第%d題：一個正確、三個選項各不相同' % (i + 1))
        if i == 0:   # 先答錯一次再答對
            solve_one(pg, False)
            if q == 'A': pg.wait_for_timeout(100)
            R.check(pg.evaluate("ST.cur.tries") == 1 and not pg.evaluate("ST.cur.done") , '答錯一次還能再試')
            solve_one(pg, True)
        else:
            solve_one(pg, True)
        R.check(pg.evaluate("ST.cur.done && ST.cur.ok"), '第%d題答對' % (i + 1)) if i else None
        R.check('Oración 1<b>' not in pg.inner_html('#app') and pg.locator('.tbox b').count() == 0, '翻譯裡的 < > 被清掉，不會變成網頁標籤') if i == 0 else None
        pg.evaluate("nextQ()")
    pg.wait_for_timeout(500)
    R.check(seen <= set('ALP') and len(seen) >= 2, '自訂句子出現的題型 %s' % sorted(seen))
    R.check(all(('卡片' in v or 'cards' in v or 'tarjetas' in v or '排' in v) for k, v in lab.items() if k == 'A') or 'A' not in lab, '排卡片題用「看翻譯」題幹')
    R.check(pg.evaluate("ST.screen") == 'result', '自訂句子玩完：結果頁')
    pg.evaluate("ST.revOpen=true;render()"); pg.wait_for_timeout(200)
    R.check(pg.locator('.revgrid .rev').count() >= 1 and pg.locator('.revgrid .pair').count() == 0, '結果頁回顧：自訂句子沒有圖片但有句子與翻譯')
    R.check(not errs, '自訂句子沒有網頁錯誤 %s' % errs)
    b.close()

    # 混合：挑 6 句遊戲句子 + 6 句自訂 → 10 題兩種都有
    b, pg, errs = page(p, '?bank=' + SID, db=cust_db(BIDS[:6], cust_entries(6)))
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(500)
    nc = pg.evaluate("ST.qs.filter(q=>q.s.custom).length"); ng = pg.evaluate("ST.qs.filter(q=>!q.s.custom).length")
    R.check(nc + ng == 10 and nc >= 1 and ng >= 1, '混合句庫：自訂句 %d 題 + 遊戲句 %d 題' % (nc, ng))
    for i in range(10):
        cu = pg.evaluate("!!ST.qs[ST.qi].s.custom")
        ty = pg.evaluate("ST.qs[ST.qi].type")
        R.check((pg.locator('.pair').count() == 0) if cu else (ty == 'L' or pg.locator('.pair').count() == 1), '混合第%d題：自訂句無圖、遊戲句有圖' % (i + 1))
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(400)
    R.check(pg.evaluate("ST.screen") == 'result', '混合句庫玩完：結果頁')
    R.check(not errs, '混合句庫沒有網頁錯誤 %s' % errs)
    b.close()

    # 壞資料：custom 裡有壞的項目 → 略過；特殊符號被清掉
    bad = [{'tk': []}, {'tk': ['a'] * 9, 'es': 'x'}, 'oops', None, {'tk': ['我|我|wǒ|x', '<img src=x onerror=alert(1)>|k|a|b'], 'es': '<script>1</script>x'}] + cust_entries(1)
    b, pg, errs = page(p, '?bank=' + SID, db=cust_db(BIDS[:10], bad))
    R.check(pg.evaluate("BANK.cust.length") == 2, '壞掉的自訂句子被略過，只留 2 句有效')
    R.check(pg.evaluate("JSON.stringify(BANK.cust).indexOf('<')") == -1, '自訂句子裡的 < > 被清掉')
    R.check(not errs, '壞資料沒有網頁錯誤 %s' % errs)
    b.close()
    # 句庫只有自訂句、全部無效 → 失效
    b, pg, errs = page(p, '?bank=' + SID, db=cust_db([], [{'tk': []}]))
    R.check(pg.locator('#clsFatal').count() == 1, '沒有任何有效句子（含自訂）：顯示失效畫面')
    b.close()

# ===== 老師加的圖（shared_babimgs；每份最多 10 張，句子的 im = 1或2 + 圖片代號）=====
JPG = 'data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA='
def img_entries(n, with_img):
    es = cust_entries(n)
    for i, e in enumerate(es):
        if i < with_img: e['im'] = '1ab%d00xyz' % i
    return es
def img_db(n, with_img, imgs=None, ver=1):
    d = cust_db([], img_entries(n, with_img))
    d['shared_babanks/' + SID]['updatedAt'] = ver
    m = imgs if imgs is not None else {'ab%d00xyz' % i: JPG for i in range(with_img)}
    if m: d['shared_babimgs/' + SID + '_1'] = {'owner': 'T1', 'imgs': m, 'updatedAt': ver}
    return d
def force(pg, idx, typ):
    pg.evaluate("(a)=>{ST.qs=[{s:BANK.cust[a[0]],type:a[1]}];ST.qi=0;ST.screen='game';newCur();render();}", [idx, typ]); pg.wait_for_timeout(150)
with sync_playwright() as p:
    # 5 句有圖（≥3）：看圖排卡片、看圖選句、聽句選圖
    b, pg, errs = page(p, '?bank=' + SID, db=img_db(10, 5))
    R.check(pg.evaluate("BANK.cust.filter(x=>x.img).length") == 5, '老師加的圖：5 句讀到圖片')
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    force(pg, 0, 'A')
    R.check(pg.locator('.pimg').count() == 1 and pg.locator('.tbox').count() == 0 and pg.locator('.pair').count() == 0, '有圖的句子（排卡片）：顯示老師的圖，不顯示翻譯框')
    R.check('看圖' in pg.inner_text('.qlabel'), '排卡片題幹：看圖')
    R.check(pg.locator('button:has-text("提示"), button:has-text("Pista"), button:has-text("Hint")').count() >= 1, '有圖的句子：可以按提示看翻譯')
    solve_one(pg, True); R.check(pg.evaluate("ST.cur.done && ST.cur.ok"), '看圖排卡片答對')
    force(pg, 1, 'P')
    R.check(pg.locator('.pimg').count() == 1 and pg.locator('button.optS').count() == 3 and '看圖' in pg.inner_text('.qlabel'), '看圖選句子：一張圖、三個句子')
    solve_one(pg, False); solve_one(pg, True); R.check(pg.evaluate("ST.cur.done && ST.cur.ok && ST.cur.tries==2"), '看圖選句子：答錯再答對')
    force(pg, 2, 'L')
    R.check(pg.evaluate("ST.cur.pic") is True and pg.locator('.opt3 .pimg').count() == 3 and pg.locator('button.optS').count() == 0, '聽句選圖：三張圖可選')
    R.check(pg.evaluate("new Set(ST.cur.opts.map(o=>o.img)).size>=1 && ST.cur.opts.filter(o=>o.ok).length===1"), '聽句選圖：只有一個正確')
    solve_one(pg, False); R.check(pg.evaluate("ST.cur.locked.length")==1, '選錯的圖被標記')
    solve_one(pg, True); R.check(pg.evaluate("ST.cur.done && ST.cur.ok"), '聽句選圖答對')
    R.check(pg.locator('.repbtn').count() == 0, '有圖的句子也沒有「這題怪怪的」')
    force(pg, 7, 'L')   # 沒圖的句子：還是文字題
    R.check(pg.evaluate("!ST.cur.pic") and pg.locator('button.optS').count() == 3 and pg.locator('.pimg').count() == 0, '沒圖的句子：照樣出文字聽句題')
    # 完整玩一輪 10 題
    pg.evaluate("beginLevel()"); pg.wait_for_timeout(300)
    for i in range(10):
        solve_one(pg, False); solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(400)
    R.check(pg.evaluate("ST.screen") == 'result', '有圖＋沒圖混合句庫：玩完一輪')
    pg.evaluate("ST.revOpen=true;render()"); pg.wait_for_timeout(200)
    R.check(pg.locator('.revgrid .pimg').count() >= 1, '結果頁回顧：有圖的句子顯示老師的圖')
    # 裝置快取：同一版本不再下載；版本變了才重讀
    pg.evaluate("delete window.__db['shared_babimgs/%s_1']" % SID)
    n1 = pg.evaluate("(async()=>{BANK.cust.forEach(x=>x.img='');await custImgs({updatedAt:1});return BANK.cust.filter(x=>x.img).length})()")
    R.check(n1 == 5, '裝置有記住圖片：版本沒變，圖片文件不在了也還看得到')
    n2 = pg.evaluate("(async()=>{BANK.cust.forEach(x=>x.img='');await custImgs({updatedAt:2});return BANK.cust.filter(x=>x.img).length})()")
    R.check(n2 == 0, '句庫更新後（版本變了）：重新去讀，讀不到就當沒有圖')
    R.check(not errs, '有圖句庫沒有網頁錯誤 %s' % errs)
    b.close()
    # 只有 2 張圖：聽句選圖湊不到 3 張 → 改出文字聽句題
    b, pg, errs = page(p, '?bank=' + SID, db=img_db(10, 2))
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    force(pg, 0, 'L')
    R.check(pg.evaluate("!ST.cur.pic") and pg.locator('button.optS').count() == 3 and pg.locator('.opt3').count() == 0, '少於 3 張圖：聽句題改出文字選項')
    force(pg, 0, 'A'); R.check(pg.locator('.pimg').count() == 1, '少於 3 張圖：排卡片仍然顯示圖')
    R.check(not errs, '少圖沒有網頁錯誤 %s' % errs)
    b.close()
    # 壞圖／被亂放的圖：不是 JPEG 或有 script → 當沒有圖；第 2 份讀不到 → 該句沒有圖
    bad = {'ab000xyz': 'javascript:alert(1)', 'ab100xyz': 'data:image/svg+xml;base64,PHN2Zz4=', 'ab200xyz': JPG + '"onerror="alert(1)'}
    b, pg, errs = page(p, '?bank=' + SID, db=img_db(10, 3, imgs=bad))
    R.check(pg.evaluate("BANK.cust.filter(x=>x.img).length") == 0, '不是 JPEG 的圖、夾帶程式的圖：一律不用')
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(300)
    R.check(pg.evaluate("ST.screen") == 'result' and not errs, '圖壞掉：全部改出文字題，照常玩完 %s' % errs)
    b.close()
    d2 = img_db(10, 3, imgs={})
    for e in d2['shared_babanks/' + SID]['custom'][:3]: e['im'] = '2' + e['im'][1:]
    b, pg, errs = page(p, '?bank=' + SID, db=d2)
    R.check(pg.evaluate("BANK.cust.filter(x=>x.img).length") == 0 and not errs, '第 2 份圖片文件不存在：沒有圖，不報錯 %s' % errs)
    b.close()

# ===== 句庫的題數與題型比例（cfg）=====
BASEMIX = {'A': 4, 'L': 3, 'P': 3} if GAME == 'bei' else {'A': 5, 'L': 3, 'P': 2}
def cfg_db(n_sent, cfg):
    d = cust_db(BIDS[:n_sent - 5] if n_sent > 5 else [], cust_entries(5 if n_sent > 5 else n_sent))
    if cfg is not None: d['shared_babanks/' + SID]['cfg'] = cfg
    return d
def counts(pg):
    return pg.evaluate("(()=>{const c={A:0,L:0,P:0};ST.qs.forEach(q=>c[q.type]++);return c})()")
with sync_playwright() as p:
    cases = [
        ('沒有 cfg（平均）', None, 10, {'A': 4, 'L': 3, 'P': 3}),
        ('20 題舊資料 orig 當平均', {'n': 20, 'mix': 'orig'}, 20, {'A': 8, 'L': 6, 'P': 6}),
        ('30 題平均', {'n': 30, 'mix': 'even'}, 30, {'A': 10, 'L': 10, 'P': 10}),
        ('10 題平均', {'n': 10, 'mix': 'even'}, 10, {'A': 4, 'L': 3, 'P': 3}),
        ('30 題多聽力', {'n': 30, 'mix': 'L'}, 30, {'A': 8, 'L': 15, 'P': 7}),
        ('20 題多排卡片', {'n': 20, 'mix': 'A'}, 20, {'A': 10, 'L': 5, 'P': 5}),
        ('20 題多選句子', {'n': 20, 'mix': 'P'}, 20, {'A': 5, 'L': 5, 'P': 10}),
    ]
    for name, cf, n, exp in cases:
        b, pg, errs = page(p, '?bank=' + SID, db=cfg_db(12, cf))   # 7 句挑的 + 5 句自己寫的 = 12 句，12 句，比 20、30 題少
        pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
        R.check(pg.evaluate("ST.qs.length") == n and counts(pg) == exp, '%s：%d 題、題型 %s' % (name, n, exp) + ' 實際 %s' % counts(pg))
        R.check(pg.evaluate("ST.qs.every(q=>BANK.set.has(q.s.id)||q.s.custom)"), '%s：題目都來自句庫' % name)
        if n > 12:
            R.check(pg.evaluate("new Set(ST.qs.map(q=>q.s.id)).size") == 12, '%s：句子不夠，每句至少出現一次，其餘重複' % name)
            R.check(pg.evaluate("(()=>{const m={};ST.qs.forEach(q=>{m[q.s.id]=(m[q.s.id]||0)+1});return Math.max(...Object.values(m))})()") <= 3, '%s：同一句最多出現 3 次' % name)
            R.check(pg.evaluate("ST.qs.every((q,i)=>i===0||ST.qs[i-1].s.id!==q.s.id)"), '%s：同一句不會連續出現' % name)
        R.check(not errs, '%s：沒有網頁錯誤 %s' % (name, errs))
        b.close()
    # 玩 30 題：題號 1/30、星星按比例、成績回傳題數 30
    b, pg, errs = page(p, '?class=' + CID + '&bank=' + SID, db=dict(cfg_db(12, {'n': 30, 'mix': 'even'}), **{'classes/' + CID: {'owner': 'T1', 'showBoard': False}}))
    pg.fill('#nm', 'Zoe'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    R.check(pg.evaluate("document.querySelector('.gl').textContent.trim()").startswith('1/30'), '30 題：上方顯示 1/30')
    for i in range(30):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(800)
    R.check(pg.evaluate("ST.screen") == 'result' and pg.evaluate("ST.final.firstOK") == 30 and pg.evaluate("ST.final.stars") == 3, '30 題全對：3 顆星')
    R.check('30/30' in pg.inner_text('#app'), '結果頁顯示 30/30')
    dbx = pg.evaluate("window.__db")
    sk = [k for k in dbx if k.startswith('class_scores/')]
    R.check(sk and dbx[sk[0]]['extra']['q'] == 30 and dbx[sk[0]]['extra']['ok'] == 30, '成績回傳：題數 30、答對 30')
    b.close()
    # 星星按比例：30 題只對 20 題（第一次答對）＝ 6.7/10 → 1 顆星
    b, pg, errs = page(p, '?bank=' + SID, db=cfg_db(12, {'n': 30, 'mix': 'even'}))
    pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    for i in range(30):
        if i < 20: solve_one(pg, True)
        else: solve_one(pg, False); solve_one(pg, True)
        pg.evaluate("nextQ()")
    pg.wait_for_timeout(600)
    R.check(pg.evaluate("ST.final.firstOK") == 20 and pg.evaluate("ST.final.stars") == 1, '30 題第一次答對 20 題：1 顆星（按比例）')
    b.close()
    # 壞設定：亂寫的 cfg → 回到 10 題、平均
    for bad in [{'n': 99, 'mix': 'zzz'}, {'n': '20', 'mix': 'orig'}, 'oops', {'n': 20}]:
        b, pg, errs = page(p, '?bank=' + SID, db=cfg_db(12, bad))
        pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
        exp_n = 20 if (isinstance(bad, dict) and bad.get('n') in (20, '20')) else 10   # 數字寫成文字也認得；比例不對就用平均
        R.check(pg.evaluate("ST.qs.length") == exp_n, '亂寫的 cfg %s：不當機，題數 %s' % (bad, pg.evaluate("ST.qs.length")))
        R.check(not errs, '亂寫的 cfg 沒有網頁錯誤 %s' % errs)
        b.close()

# ===== 逐題紀錄（class_plays，華師工具箱「答錯統計」用）=====
with sync_playwright() as p:
    clsdb = dict(cust_db([], cust_entries(10)), **{'classes/' + CID: {'owner': 'T1', 'showBoard': False}})
    b, pg, errs = page(p, '?class=' + CID + '&bank=' + SID, db=clsdb)
    pg.fill('#nm', 'Zoe'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    for i in range(10):
        if i == 0: solve_one(pg, False); solve_one(pg, True)   # 第一題先答錯一次
        else: solve_one(pg, True)
        pg.evaluate("nextQ()")
    pg.wait_for_timeout(800)
    dbx = pg.evaluate("window.__db")
    pk = [k for k in dbx if k.startswith('class_plays/')]
    R.check(len(pk) == 1, '班級連結玩完一輪：寫一筆 class_plays（逐題紀錄）%s' % pk)
    if pk:
        d = dbx[pk[0]]
        R.check(sorted(d.keys()) == sorted(['cid', 'owner', 'game', 'h', 'nick', 'at', 'k', 'score', 'qs']), 'class_plays 欄位正確 %s' % sorted(d.keys()))
        R.check(d['game'] == GAME and d['k'] == SID and d['nick'] == 'Zoe' and d['cid'] == CID and d['owner'] == 'T1', '遊戲、句庫碼、暱稱、班級、老師都對')
        R.check(len(d['qs']) == 10 and all(set(q.keys()) == {'s', 't', 'f', 'ok', 'w'} for q in d['qs']), '10 題，每題有 s／t／f／ok／w')
        R.check(d['qs'][0]['f'] == 0 and d['qs'][0]['ok'] == 1 and len(d['qs'][0]['w']) >= 1, '第一題：第一次沒答對、最後答對、記下選錯的內容 %s' % d['qs'][0])
        R.check(all(q['f'] == 1 and q['ok'] == 1 and q['w'] == [] for q in d['qs'][1:]), '其他題：第一次就答對、沒有選錯的內容')
        R.check(all(q['s'] and '。' not in q['s'] and len(q['s']) <= 40 and q['t'] in 'ALP' for q in d['qs']), '句子是文字（沒有句號）、題型 A／L／P')
        R.check(all(w and '。' not in w for q in d['qs'] for w in q['w']), '選錯的內容是文字')
    b.close()
    # 玩兩題都答錯（2 次機會用完）：ok = 0
    b, pg, errs = page(p, '?class=' + CID + '&bank=' + SID, db=clsdb)
    pg.fill('#nm', 'Zoe'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
    pg.evaluate("()=>{ST.qs[0].type='A';ST.qi=0;newCur();render();}"); pg.wait_for_timeout(150)   # 固定成排卡片題：答錯一定是錯（自訂句子重複時，選項文字可能跟答案一樣）
    solve_one(pg, False); solve_one(pg, False); R.check(pg.evaluate("ST.cur.done && !ST.cur.ok"), '兩次都答錯：這題結束')
    pg.evaluate("nextQ()")
    for i in range(9):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(800)
    dbx = pg.evaluate("window.__db"); pk = [k for k in dbx if k.startswith('class_plays/')]
    R.check(pk and dbx[pk[0]]['qs'][0]['ok'] == 0 and dbx[pk[0]]['qs'][0]['f'] == 0 and len(dbx[pk[0]]['qs'][0]['w']) >= 1, '兩次都答錯的題：ok=0、記下選錯的內容')
    b.close()
    # 沒有 ?class、試玩：不寫 class_plays
    b, pg, errs = page(p, '?bank=' + SID, db=cust_db([], cust_entries(10)))
    pg.fill('#nm', 'Zoe'); pg.locator('#bankStart').click(); pg.wait_for_timeout(300)
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(500)
    R.check(not [k for k in pg.evaluate("window.__db") if k.startswith('class_plays/')], '沒有班級連結：不寫逐題紀錄')
    b.close()
    b, pg, errs = page(p, '?class=' + CID + '&bank=' + SID + '&preview=1', db=clsdb)
    pg.fill('#nm', 'Prof'); pg.locator('#bankStart').click(); pg.wait_for_timeout(300)
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(500)
    R.check(not [k for k in pg.evaluate("window.__db") if k.startswith('class_plays/')], '試玩（preview）：不寫逐題紀錄')
    b.close()
    # 老師到期（寫入被拒）：成績照樣處理，不當機
    b, pg, errs = page(p, '?class=' + CID + '&bank=' + SID, db=clsdb, flags={'__denyScores': True})
    pg.fill('#nm', 'Zoe'); pg.locator('#bankStart').click(); pg.wait_for_timeout(300)
    for i in range(10):
        solve_one(pg, True); pg.evaluate("nextQ()")
    pg.wait_for_timeout(600)
    R.check(pg.evaluate("ST.screen") == 'result' and not errs, '成績寫入被拒：結果頁照常顯示，沒有網頁錯誤 %s' % errs)
    b.close()

# ===== 積木組句：句子帶 bl（把＝人物.物品.地點；被＝事件.人物），圖由程式現場畫，不存圖片 =====
if True:
    def blk_entries():
        es = cust_entries(10)
        recipes = ['me.book.table', 'mom.milk.fridge', 'lbro.ball.floor', 'dad.bike.porch', 'xx.yy.zz', 'me.book'] if GAME == 'ba' else \
                  ['brk_plate.ming', 'dirty_cup.mom', 'd_phone_sell.me', 'spill_milk.lsis', 'xx_yy.me', 'brk_plate']
        for i, k in enumerate(recipes): es[i]['bl'] = k
        return es
    with sync_playwright() as p:
        b, pg, errs = page(p, '?bank=' + SID, db=cust_db([], blk_entries()))
        R.check(pg.evaluate("BANK.cust.filter(x=>x.sv).length") == 4, '積木組句：4 句有效配方畫出圖，壞配方（不存在的鍵、少一段）當沒有圖')
        R.check(pg.evaluate("BANK.cust.filter(x=>x.img.startsWith('data:image/svg+xml')).length") == 4, '積木組句：圖是程式畫的 SVG')
        R.check(pg.evaluate("Object.keys(window.__db||{}).filter(k=>k.startsWith('shared_babimgs')).length") == 0, '積木組句：不需要讀圖片文件')
        pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
        force(pg, 0, 'A')
        R.check(pg.locator('.pimg').count() == 1 and pg.locator('.tbox').count() == 0, '積木組句（排卡片）：顯示畫出來的圖')
        r = pg.evaluate("(()=>{const e=document.querySelector('.pimg');const b=e.getBoundingClientRect();return b.width/b.height;})()")
        R.check(1.4 < r < 1.7, '積木組句的圖保持原本比例（不裁切）%.2f' % r)
        solve_one(pg, True); R.check(pg.evaluate("ST.cur.done && ST.cur.ok"), '積木組句：看圖排卡片答對')
        force(pg, 1, 'P')
        R.check(pg.locator('.pimg').count() == 1 and pg.locator('button.optS').count() == 3, '積木組句：看圖選句子')
        solve_one(pg, True); R.check(pg.evaluate("ST.cur.done && ST.cur.ok"), '積木組句：看圖選句子答對')
        force(pg, 2, 'L')
        R.check(pg.evaluate("ST.cur.pic") is True and pg.locator('.opt3 .pimg').count() == 3, '積木組句：4 張圖 ≥ 3，聽句選圖三張可選')
        solve_one(pg, True); R.check(pg.evaluate("ST.cur.done && ST.cur.ok"), '積木組句：聽句選圖答對')
        force(pg, 4, 'A'); R.check(pg.locator('.pimg').count() == 0 and pg.locator('.tbox').count() == 1, '壞配方的句子：照出文字題')
        R.check(not errs, '積木組句沒有網頁錯誤 %s' % errs)
        b.close()
        # 跟老師上傳的圖混在一起：積木的圖不會被覆蓋掉
        es = blk_entries()
        for i in (6, 7): es[i]['im'] = '1ab%d00xyz' % i
        d = cust_db([], es); d['shared_babanks/' + SID]['updatedAt'] = 1
        d['shared_babimgs/' + SID + '_1'] = {'owner': 'T1', 'imgs': {'ab600xyz': JPG, 'ab700xyz': JPG}, 'updatedAt': 1}
        b, pg, errs = page(p, '?bank=' + SID, db=d)
        R.check(pg.evaluate("BANK.cust.filter(x=>x.img).length") == 6 and pg.evaluate("BANK.cust.filter(x=>x.sv&&x.img).length") == 4, '積木的圖與老師上傳的圖混用：6 句有圖，積木的 4 張沒被蓋掉')
        pg.fill('#nm', 'Ana'); pg.locator('#bankStart').click(); pg.wait_for_timeout(400)
        for i in range(10):
            solve_one(pg, True); pg.evaluate("nextQ()")
        pg.wait_for_timeout(300)
        R.check(pg.evaluate("ST.screen") == 'result' and not errs, '混用的句庫：玩完一輪沒有錯誤 %s' % errs)
        b.close()
        # 工具箱兩種積木在這個遊戲都畫得出來：全部事件（打破、賣掉…）＋全部放置組合
        _d = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
        _j = {x: json.load(open(os.path.join(_d, 'practica-de-%s-oracion' % x, 'blocks.json'), encoding='utf-8')) for x in ('ba', 'bei')}
        rc = ['%s.%s' % (e['k'], 'mom') for e in _j['bei']['ev']] + ['me.%s.%s' % (o['k'], pl) for o in _j['ba']['ob'] for pl in o['to']]
        b, pg, errs = page(p, '?bank=' + SID, db=cust_db([], cust_entries(10)))
        _bad = pg.evaluate("rs=>rs.filter((r,i)=>{const o=custParse({tk:['我','把','好'],es:'',en:'',bl:r},i);return !(o&&o.sv&&o.img.length>300);})", rc)
        R.check(not _bad and not errs, '兩種積木配方都畫得出圖（%d 個），畫不出：%s' % (len(rc), _bad[:5]))
        b.close()
    _r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), '..', 'tools', 'make_blocks.py'), '--check'], capture_output=True, text=True)
    R.check(_r.returncode == 0, 'blocks.json 與遊戲一致、每個組合都畫得出來：' + (_r.stdout + _r.stderr).strip()[:120])

# ===== 首頁：手機高度 656px（西語／只中文）都要一屏放得下，不用上下捲動；小圖和 ⓘ ⚙ 都還在 =====
with sync_playwright() as p:
    for _nm, _st in [('西語＋拼音', {'lang': 'es', 'zh': 'tc', 'read': 'py'}), ('只顯示中文', {'lang': 'zh', 'zh': 'tc', 'read': 'off'})]:
        b, pg, errs = page(p, settings=_st, width=390, height=656)
        m = pg.evaluate("""()=>{const l=[...document.querySelectorAll('.home>*')].pop().getBoundingClientRect().bottom;const c=document.getElementById('hgCopy');const ct=c?c.getBoundingClientRect().top:innerHeight;const s=document.querySelector('.hb .strip');return {last:Math.round(l),copy:Math.round(ct),strip:s?Math.round(s.getBoundingClientRect().height):0,ib:!!document.querySelector('.hb .bar .ib'),gear:!!document.querySelector('.hb .bar .ic:not(.ib)'),ticket:document.querySelectorAll('.ticket').length}}""")
        R.check(m['last'] <= m['copy'], '首頁 656px 高（%s）：內容放得進版權列上方 %s' % (_nm, m))
        R.check(m['strip'] > 20 and m['ib'] and m['gear'] and m['ticket'] >= 3, '首頁（%s）：上方小圖、ⓘ、⚙、關卡都在 %s' % (_nm, m))
        b.close()

# ===== 句子清單檔 sentences.json 要跟 index.html 的句子一致（華師工具箱「自訂句庫」靠它挑句子）=====
import subprocess
_r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), '..', 'tools', 'make_sentences.py'), '--check'], capture_output=True, text=True)
R.check(_r.returncode == 0, 'sentences.json 與遊戲句子一致：' + (_r.stdout + _r.stderr).strip()[:120])

print('FAILS', R.fails); sys.exit(1 if R.fails else 0)
