import os, io, gc, re, time, uuid, json, zipfile, difflib, threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin
import requests, urllib3
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup
from flask import Flask, request, jsonify, render_template_string, Response
from ui import HTML

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
app = Flask(__name__)
CDIR, SFILE, QFILE = "/tmp/dl_bot_certs", "/tmp/dl_bot_state.json", "/tmp/dl_bot_qcache.json"
os.makedirs(CDIR, exist_ok=True)
slk, clk, alk, ilk = threading.Lock(), threading.Lock(), threading.Lock(), threading.Lock()
qsem, nsem = threading.Semaphore(24), threading.Semaphore(20)
gcache, pcache, inflight, dead, cool = {}, {}, {}, set(), {}
_ls = {"q": 0.0, "s": 0.0}

PROVS = {
    "cerebras": ("https://api.cerebras.ai/v1/chat/completions", ["llama-3.3-70b", "llama3.1-8b"]),
    "groq": ("https://api.groq.com/openai/v1/chat/completions", ["llama-3.3-70b-versatile", "meta-llama/llama-4-scout-17b-16e-instruct", "llama-3.1-8b-instant"]),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", ["meta-llama/llama-3.3-70b-instruct:free", "google/gemini-2.0-flash-exp:free", "qwen/qwen3-32b:free", "openrouter/free"]),
    "gemini": ("", ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]),
}
st = {"running": False, "started_at": 0.0, "aborted_reason": "", "base_url": os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/"),
      "users": [], "certs": [], "logs": ["ዝግጁ ነው። Email/Password እና API Key አስገብተህ '▶️ ሁሉንም ጀምር' ንካ (v9 Ultra)።"]}

soup = lambda h: BeautifulSoup(h, "html.parser")
norm = lambda t: re.sub(r"[^a-z0-9]+", "", re.sub(r"\bquiz\b$", "", (t or "").lower()).strip())
sfn = lambda t: re.sub(r"[^a-zA-Z0-9_-]+", "_", (t or "cert")).strip("_")[:42] or "cert"
prov = lambda k: "cerebras" if k.startswith("csk-") else "groq" if k.startswith("gsk_") else "openrouter" if k.startswith("sk-or-") else "gemini"
is_pdf = lambda r: bool(r and r.status_code == 200 and ("application/pdf" in (r.headers.get("Content-Type") or "").lower() or r.content[:4] == b"%PDF"))
is_cu = lambda u: any(k in (u or "").lower() for k in ("/mod/customcert/", "/mod/certificate/", "/mod/simplecertificate/", "/mod/coursecertificate/", "/admin/tool/certificate/"))

def mk_sess(pool=24, v=False):
    s = requests.Session(); s.verify = v; ad = HTTPAdapter(pool_connections=pool, pool_maxsize=pool, max_retries=0)
    s.mount("https://", ad); s.mount("http://", ad)
    s.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36", "Accept-Encoding": "gzip, deflate", "Connection": "keep-alive"})
    return s

AI_SESS = mk_sess(32, True)

def load_disk():
    global gcache
    for fn, tp in ((QFILE, "q"), (SFILE, "s")):
        try:
            if not os.path.exists(fn): continue
            with open(fn, encoding="utf-8") as f: d = json.load(f)
            if tp == "q" and isinstance(d, dict): gcache = d
            elif tp == "s":
                st["users"], st["certs"] = d.get("users", []), d.get("certs", [])
                if d.get("logs"): st["logs"] = d["logs"]
        except Exception: pass

def save_qc(force=False):
    now = time.time()
    if not force and now - _ls["q"] < 4.0: return
    try:
        with clk: sn = dict(gcache); _ls["q"] = now
        with open(QFILE, "w", encoding="utf-8") as f: json.dump(sn, f, ensure_ascii=False)
    except Exception: pass

def save_st(force=False):
    now = time.time()
    if not force and now - _ls["s"] < 3.0: return
    try:
        with slk: sn = {"users": st["users"], "certs": st["certs"], "logs": st["logs"][-150:]}; _ls["s"] = now
        with open(SFILE, "w", encoding="utf-8") as f: json.dump(sn, f, ensure_ascii=False)
    except Exception: pass

load_disk()

def log(m):
    with slk:
        st["logs"].append(f"[{time.strftime('%H:%M:%S')}] {m}")
        if len(st["logs"]) > 300: st["logs"] = st["logs"][-300:]

def upd(em, **kw):
    inc = kw.pop("inc", False)
    with slk:
        for u in st["users"]:
            if u["email"] == em:
                for k, v in kw.items():
                    if v is not None: u[k] = v
                if inc: u["certs_count"] = sum(1 for c in st["certs"] if c.get("user") == em and c.get("is_pdf"))
                break

def set_bu(req):
    eu = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if eu: st["base_url"] = eu; return
    h = (req.host or "").strip()
    if h and "127.0.0.1" not in h and "localhost" not in h:
        st["base_url"] = f"{'https' if 'onrender.com' in h else req.headers.get('X-Forwarded-Proto', 'https')}://{h}".rstrip("/")

def keep_alive():
    while st["running"]:
        for _ in range(90):
            if not st["running"]: return
            time.sleep(1)
        b = st.get("base_url") or os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
        if b.startswith("http"):
            try: requests.get(f"{b}/ping", timeout=8, verify=False)
            except Exception: pass

def wsleep(sec):
    e = time.time() + sec
    while st["running"] and time.time() < e: time.sleep(min(0.25, max(0.05, e - time.time())))

def qreq(s, m, u, data=None, jd=None, to=30, us=None):
    err = None
    for i in range(5):
        if not st["running"]: raise RuntimeError("ቆሟል")
        try:
            def _do():
                if m == "G": return s.get(u, timeout=max(to, 25), verify=False)
                return s.post(u, json=jd, timeout=max(to, 28), verify=False) if jd is not None else s.post(u, data=data, timeout=max(to, 28), verify=False)
            if us:
                with us:
                    with qsem: return _do()
            with qsem: return _do()
        except Exception as e:
            err = e
            if not st["running"]: raise
            wsleep(min(8.0, 1.2 * (i + 1)))
    raise err

qg = lambda s, u, to=30, us=None: qreq(s, "G", u, to=to, us=us)
qp = lambda s, u, data=None, jd=None, to=32, us=None: qreq(s, "P", u, data=data, jd=jd, to=to, us=us)

def ctitle(el):
    if not el: return ""
    c = soup(str(el))
    for h in c.select(".accesshide,.sr-only"): h.decompose()
    return c.get_text(" ", strip=True)

def nmatch(qt, pr):
    a, b = norm(qt), norm(pr)
    if not a or not b: return False
    if a == b or a in b or b in a: return True
    na, nb = re.findall(r"\d+", a), re.findall(r"\d+", b)
    if na and nb and na != nb: return False
    if difflib.SequenceMatcher(None, a, b).ratio() >= 0.78: return True
    ta = set(re.findall(r"[a-z0-9]+", (qt or "").lower())) - {"quiz", "the", "and", "of"}
    tb = set(re.findall(r"[a-z0-9]+", (pr or "").lower())) - {"quiz", "the", "and", "of"}
    return bool(ta and tb and (ta.issubset(tb) or tb.issubset(ta)))

def is_ca(act, h, t, sec=""):
    if is_cu(h): return True
    cls = " ".join(act.get("class") or []).lower() if act else ""
    if any(k in cls for k in ("modtype_customcert", "modtype_certificate", "modtype_simplecertificate", "modtype_coursecertificate")): return True
    return bool("/mod/" in (h or "") and "/mod/quiz/" not in (h or "") and re.search(r"certificate|certification|ሰርተፍኬት", f"{t} {sec}", re.I))

def save_pdf(u, lb, data):
    with slk:
        if any(c.get("user") == u and c.get("course") == lb and c.get("is_pdf") for c in st["certs"]): return
    cid, fn = uuid.uuid4().hex[:10], f"{sfn(u.split('@')[0])}_{sfn(lb)}.pdf"
    with open(os.path.join(CDIR, f"{cid}_{fn}"), "wb") as f: f.write(data)
    with slk: st["certs"].append({"id": cid, "user": u, "course": lb, "filename": fn, "url": f"/download_cert/{cid}", "view_url": f"/view_cert/{cid}", "is_pdf": True})
    upd(u, inc=True); save_st(True); log(f"🎓✅ [{u.split('@')[0]}] PDF ወርዷል ({lb})!")

def skey(h):
    m = re.search(r'"sesskey"\s*:\s*"([^"]+)"', h or "") or re.search(r"sesskey=([a-zA-Z0-9_-]+)", h or "")
    return m.group(1) if m else ""

def fdata(fm, sub=True):
    d, ok = {}, False
    for i in fm.find_all(["input", "button"]):
        n, tp = i.get("name"), (i.get("type") or "").lower()
        if not n or "cancel" in n.lower() or "previous" in n.lower(): continue
        if tp == "hidden": d[n] = i.get("value", "")
        elif tp == "checkbox": d[n] = i.get("value", "1")
        elif tp == "submit" and sub and not ok: d[n] = i.get("value") or i.get_text(strip=True) or "1"; ok = True
    return d

def ask_ai(keys, ks, pr, temp=0.0, json_mode=False):
    sm = "Expert Digital Literacy, IT, Networking, Cybersecurity & Python exam solver. Verify negations (NOT/EXCEPT) before choosing."
    for _ in range(12):
        if not st["running"]: return None
        with alk: ds = set(dead)
        ord_ = {"cerebras": 0, "groq": 1, "openrouter": 2, "gemini": 3}
        cs = sorted([(ord_[prov(k)], prov(k), i, k, m) for i, k in enumerate(keys, 1) if ("K", k) not in ds for m in PROVS[prov(k)][1] if (prov(k), m) not in ds], key=lambda x: x[0])
        if not cs: st["aborted_reason"] = "API Keys ሁሉም አልሰሩም!"; log("❌ " + st["aborted_reason"]); st["running"] = False; return None
        now = time.time()
        with alk:
            rd = [c for c in cs if cool.get((c[3], c[4]), 0) <= now]
            if rd: off = ks.get("r", 0) % len(rd); ks["r"] = ks.get("r", 0) + 1
            else: ear = min(cool.get((c[3], c[4]), now) for c in cs)
        if not rd:
            ws = max(2.0, min(15.0, ear - now + 0.5)); log(f"⏳ API ገደብ — {int(ws)}s ጠብቆ ይቀጥላል..."); wsleep(ws); continue
        for _, p, i, k, m in (rd[off:] + rd[:off]):
            if not st["running"]: return None
            try:
                if p != "gemini":
                    hd = {"Authorization": f"Bearer {k}", "Content-Type": "application/json"}
                    if p == "openrouter": hd.update({"HTTP-Referer": "https://digitalamhara.et", "X-Title": "DL Bot"})
                    pl = {"model": m, "messages": [{"role": "system", "content": sm}, {"role": "user", "content": pr}], "temperature": temp, "max_tokens": 900}
                    if json_mode and p in ("cerebras", "groq"): pl["response_format"] = {"type": "json_object"}
                    r = AI_SESS.post(PROVS[p][0], headers=hd, json=pl, timeout=14)
                else:
                    gc_ = {"temperature": temp, "maxOutputTokens": 900}
                    if json_mode: gc_["responseMimeType"] = "application/json"
                    r = AI_SESS.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={k}", json={"contents": [{"parts": [{"text": f"{sm}\n\n{pr}"}]}], "generationConfig": gc_}, timeout=14)
                if r.status_code in (401, 403):
                    with alk: dead.add(("K", k)); log(f"🚫 Key #{i} ({p}) Invalid"); continue
                if r.status_code == 404:
                    with alk: dead.add((p, m)); continue
                if r.status_code == 429:
                    ra = r.headers.get("Retry-After")
                    with alk: cool[(k, m)] = time.time() + max(8.0, min(40.0, float(ra) if ra and ra.replace(".", "", 1).isdigit() else 18.0)); continue
                if r.status_code in (500, 502, 503):
                    with alk: cool[(k, m)] = time.time() + 30.0; continue
                dt = r.json()
                if "error" in dt:
                    ms = str(dt["error"].get("message", "")).lower()
                    with alk:
                        if any(w in ms for w in ("not found", "decommissioned", "no endpoints")): dead.add((p, m))
                        elif "api key" in ms: dead.add(("K", k))
                        else: cool[(k, m)] = time.time() + 15.0
                    continue
                if p != "gemini":
                    ch = dt.get("choices") or []; tx = (ch[0].get("message", {}).get("content") or "").strip() if ch else ""
                else:
                    co = dt.get("candidates") or []; tx = (co[0]["content"]["parts"][0].get("text") or "").strip() if (co and co[0].get("content", {}).get("parts")) else ""
                if tx: return tx
            except Exception:
                with alk: cool[(k, m)] = time.time() + 15.0
    st["aborted_reason"] = "ሁሉም API Keys ገደባቸው ሞልቷል!"; log("❌ " + st["aborted_reason"]); st["running"] = False; return None

def find_cs(s, man, sk, us):
    if man: return [c.strip() for c in re.split(r"[\n,\s]+", man) if c.strip()]
    fd, sn = [], set()
    if sk:
        try:
            ad = qp(s, f"https://digitalamhara.et/dl/lib/ajax/service.php?sesskey={sk}&info=core_course_get_enrolled_courses_by_timeline_classification",
                    jd=[{"index": 0, "methodname": "core_course_get_enrolled_courses_by_timeline_classification", "args": {"offset": 0, "limit": 24, "classification": "all", "sort": "fullname"}}], us=us).json()
            if isinstance(ad, list) and ad and not ad[0].get("error"):
                for c in ad[0].get("data", {}).get("courses", []):
                    cid = str(c.get("id", ""))
                    if cid and cid != "1" and cid not in sn: sn.add(cid); fd.append(f"https://digitalamhara.et/dl/course/view.php?id={cid}")
        except Exception: pass
    if not fd:
        for pu in ("https://digitalamhara.et/dl/grade/report/overview/index.php", "https://digitalamhara.et/dl/my/courses.php", "https://digitalamhara.et/dl/my/"):
            try:
                for a in soup(qg(s, pu, us=us).text).find_all("a", href=True):
                    m = re.search(r"/(?:course/view|grade/report/user/index)\.php\?id=(\d+)", a["href"])
                    if m and m.group(1) != "1" and m.group(1) not in sn: sn.add(m.group(1)); fd.append(f"https://digitalamhara.et/dl/course/view.php?id={m.group(1)}")
            except Exception: pass
    return sorted(fd, key=lambda u: int(re.search(r"id=(\d+)", u).group(1)) if re.search(r"id=(\d+)", u) else 999)

def get_grades(s, cu, us):
    gm, gq, m = {}, [], re.search(r"id=(\d+)", cu)
    if not m: return gm, gq
    try:
        r, sn = qg(s, f"https://digitalamhara.et/dl/grade/report/user/index.php?id={m.group(1)}", us=us), set()
        for tr in soup(r.text).select("table.user-grade tr,table tr"):
            lk = tr.select_one("a[href*='/mod/quiz/view.php']")
            if not lk: continue
            h, t, p = urljoin(r.url, lk["href"]).split("#")[0], ctitle(lk)[:65], None
            pc = tr.select_one("td.column-percentage")
            if pc:
                pm = re.search(r"(\d+(?:\.\d+)?)\s*%", pc.get_text(" ", strip=True))
                if pm: p = float(pm.group(1))
            if p is None:
                gc_, rc_ = tr.select_one("td.column-grade"), tr.select_one("td.column-range")
                if gc_ and rc_:
                    g_, r_ = re.search(r"(\d+(?:\.\d+)?)", gc_.get_text(" ", strip=True)), re.findall(r"(\d+(?:\.\d+)?)", rc_.get_text(" ", strip=True))
                    if g_ and r_ and float(r_[-1]) > 0: p = (float(g_.group(1)) / float(r_[-1])) * 100.0
            if p is not None: gm[h] = p
            if h not in sn: sn.add(h); gq.append((h, t, p))
    except Exception: pass
    return gm, gq

def mark_done(s, act, sk, us):
    b = act.select_one("button[data-action='toggle-manual-completion']")
    if not b or not sk or "undo" in (b.get("data-toggletype") or "").lower() or not b.get("data-cmid"): return False
    try:
        qp(s, f"https://digitalamhara.et/dl/lib/ajax/service.php?sesskey={sk}&info=core_completion_update_activity_completion_status_manually",
           jd=[{"index": 0, "methodname": "core_completion_update_activity_completion_status_manually", "args": {"cmid": int(b["data-cmid"]), "completed": True}}], us=us); return True
    except Exception: return False

def do_fb(s, u, us):
    try:
        r = qg(s, u, us=us); lk = soup(r.text).find("a", href=re.compile(r"complete\.php"))
        if not lk: return
        fr = qg(s, urljoin(r.url, lk["href"]), us=us); fm = soup(fr.text).find("form", action=re.compile(r"complete\.php"))
        if not fm: return
        d = fdata(fm, True)
        for i in fm.find_all("input"):
            n, tp = i.get("name"), (i.get("type") or "").lower()
            if n and "cancel" not in n.lower():
                if tp == "radio": d[n] = i.get("value", "1")
                elif tp == "text": d[n] = "Very good course"
        for ta in fm.find_all("textarea"):
            if ta.get("name"): d[ta["name"]] = "Very helpful course."
        for se in fm.find_all("select"):
            if se.get("name"):
                os_ = [o.get("value") for o in se.find_all("option") if o.get("value") and o.get("value") != "0"]
                if os_: d[se["name"]] = os_[-1]
        qp(s, urljoin(fr.url, fm.get("action") or fr.url), data=d, us=us)
    except Exception: pass

def view_note(s, u, us):
    for i in range(3):
        if not st["running"]: return False
        try:
            if "/mod/book/" in u:
                def gb(x):
                    with us:
                        with nsem: return s.get(x, timeout=22, verify=False)
                r = gb(u)
                if r.status_code >= 400: continue
                vis = {r.url}
                for _ in range(35):
                    if not st["running"]: break
                    nx = soup(r.text).select_one("a.booknext,a[title*='Next']")
                    if not nx or not nx.get("href"): break
                    nu = urljoin(r.url, nx["href"])
                    if nu in vis: break
                    vis.add(nu); r = gb(nu)
                return True
            with us:
                with nsem:
                    with s.get(u, timeout=22, verify=False, stream=True) as r:
                        if r.status_code >= 400: continue
                        for _ in r.iter_content(chunk_size=2048): break
                        return True
        except Exception: wsleep(0.8 * (i + 1))
    return False

def claim_cert(s, u, lb, cu, sil, us):
    if not sil: log(f"🎓 [{u.split('@')[0]}] ሰርተፍኬት ({lb})...")
    try:
        r = qg(s, cu, 30, us)
        if is_pdf(r): save_pdf(u, lb, r.content); return True
        sp = soup(r.text)
        if "/mod/customcert/view.php" in cu:
            pr = qg(s, f"{cu}{'&' if '?' in cu else '?'}downloadown=1", 30, us)
            if is_pdf(pr): save_pdf(u, lb, pr.content); return True
        for fm in sp.find_all("form"):
            ac = urljoin(r.url, fm.get("action") or r.url)
            if any(b in ac.lower() for b in ("logout", "search", "login")): continue
            fd = fdata(fm, True)
            if not fd: continue
            if (fm.get("method") or "post").lower() == "get":
                with us:
                    with qsem: pr = s.get(ac, params=fd, timeout=30, verify=False)
            else: pr = qp(s, ac, data=fd, to=32, us=us)
            if is_pdf(pr): save_pdf(u, lb, pr.content); return True
        for a in sp.find_all("a", href=True):
            if any(k in a["href"].lower() for k in ("downloadown", "downloadissue", "action=get", "pluginfile.php", "tool/certificate/view.php", "issue", ".pdf")):
                pr = qg(s, urljoin(r.url, a["href"]), 30, us)
                if is_pdf(pr): save_pdf(u, lb, pr.content); return True
        for tg in sp.find_all(["iframe", "object", "embed"]):
            sr = tg.get("src") or tg.get("data")
            if sr:
                pr = qg(s, urljoin(r.url, sr), 30, us)
                if is_pdf(pr): save_pdf(u, lb, pr.content); return True
    except Exception: pass
    return False

def my_certs(s, u, us):
    try:
        r = qg(s, "https://digitalamhara.et/dl/admin/tool/certificate/my.php", 25, us)
        if r.status_code != 200: return
        for i, a in enumerate(soup(r.text).find_all("a", href=True), 1):
            if any(k in a["href"].lower() for k in ("pluginfile.php", "view.php?code=", ".pdf")):
                pr = qg(s, urljoin(r.url, a["href"]), 30, us)
                if is_pdf(pr): save_pdf(u, f"Certificate_{i}", pr.content)
    except Exception: pass

def is_done(act):
    if not act: return False
    c = act.select_one(".activity-information,.completion-info,.automatic-completion-conditions,[data-region='completion-info']")
    if c:
        t = c.get_text(" ", strip=True)
        if re.search(r"\bTo do\b|\bFailed\b", t, re.I): return False
        if re.search(r"\bDone\b", t): return True
    return bool(act.select_one("[data-toggletype='manual:undo']"))

def lprereqs(sp):
    out = []
    def pull(bx):
        ss = bx.find_all(["strong", "b"])
        if ss:
            for e in ss:
                t = e.get_text(" ", strip=True)
                if len(t) > 3 and not re.match(r"^(?:not available|restricted)", t, re.I): out.append(t)
            return
        for it in (bx.find_all("li") or [bx]):
            for m in re.finditer(r"(?:score in|activity|complete)\s+([A-Za-z0-9][^.,;\n]+)", it.get_text(" ", strip=True), re.I):
                n = re.sub(r"\s*(?:show more|is marked complete).*$", "", m.group(1), flags=re.I).strip()
                if len(n) > 3: out.append(n)
    acts = sp.select("li.activity,.activity-item")
    for a in acts:
        av = a.select_one(".availabilityinfo,.isrestricted")
        if av and not (a.select_one("a.aalink[href*='/mod/'],.activityname a[href*='/mod/']") and "dimmed" not in " ".join(a.get("class") or []).lower()): pull(av)
    for b in sp.select(".section-availability .availabilityinfo,li.section>.content>.availabilityinfo") + ([] if acts else sp.select(".availabilityinfo,.isrestricted")):
        if "not available unless" in b.get_text(" ", strip=True).lower(): pull(b)
    u, sn = [], set()
    for p in out:
        pn = norm(p)
        if pn and pn not in sn: sn.add(pn); u.append(p)
    return u

def rpct(h):
    sp = soup(h); tb = sp.select_one("table.quizreviewsummary")
    t = tb.get_text(" ", strip=True) if tb else sp.get_text(" ", strip=True)[:3000]
    m = re.search(r"Grade[^%]*\((\d+(?:\.\d+)?)\s*%\)", t, re.I)
    if m: return float(m.group(1))
    m2 = re.search(r"(?:Grade|Marks)\s+(\d+(?:\.\d+)?)\s*(?:/|out of)\s*(\d+(?:\.\d+)?)", t, re.I)
    return (float(m2.group(1)) / float(m2.group(2))) * 100.0 if (m2 and float(m2.group(2)) > 0) else None

def qstat(h):
    sp = soup(h); cp = sp.select_one(".activity-information,.automatic-completion-conditions")
    ct = cp.get_text(" ", strip=True) if cp else ""
    if "No more attempts are allowed" in h: return True, "no_attempts_left", 100.0
    if "Failed:" in ct or "Failed: Receive a passing grade" in h: return False, "failed_badge", 0.0
    if "Done: Receive a passing grade" in ct or "Done: Receive a passing grade" in h: return True, "passed_badge", 100.0
    ga = sp.select_one("#feedback,.quizgradefeedback,.quizattemptsummary")
    m = re.search(r"(?:Highest|Final|Your final)\s+grade[^0-9]*(\d+(?:\.\d+)?)\s*(?:/|out of)\s*(\d+(?:\.\d+)?)", (ga or sp).get_text(" ", strip=True), re.I)
    if m and float(m.group(2)) > 0: p = (float(m.group(1)) / float(m.group(2))) * 100.0; return (p >= 80.0), f"{p:.0f}%", p
    tb = sp.select_one("table.quizattemptsummary")
    if tb:
        hs = [th.get_text(" ", strip=True) for th in tb.select("thead th")]
        gc_, mt = next(((i, float(hm.group(1))) for i, x in enumerate(hs) for hm in [re.search(r"(?:Grade|Marks)\s*/\s*(\d+(?:\.\d+)?)", x, re.I)] if hm), (None, None))
        if gc_ is not None and mt and mt > 0:
            bp = -1.0
            for tr in tb.select("tbody tr"):
                tds = tr.find_all(["td", "th"])
                if gc_ < len(tds):
                    gm = re.search(r"(\d+(?:\.\d+)?)", tds[gc_].get_text(" ", strip=True))
                    if gm: bp = max(bp, (float(gm.group(1)) / mt) * 100.0)
            if bp >= 0: return (bp >= 80.0), f"{bp:.0f}%", bp
    return (False, "todo_badge", 0.0) if ("To do: Receive a passing grade" in ct or "To do: Receive a grade" in ct) else (None, "no_grade_yet", None)

def olbl(el):
    rw = el.find_parent("div", class_=re.compile(r"\br[01]\b"))
    if rw:
        c = soup(str(rw))
        for x in c.select(".answernumber,.accesshide,.sr-only,i,svg"): x.decompose()
        return c.get_text(" ", strip=True) or rw.get_text(" ", strip=True)
    if el.get("id"):
        rt = el.find_parent("div", class_="answer") or el.parent
        lb = rt.find("label", attrs={"for": el["id"]}) if rt else None
        if lb: return lb.get_text(" ", strip=True)
    p = el.find_parent("label") or el.find_parent("div")
    return p.get_text(" ", strip=True) if p else ""

def learn_rev(h, qm):
    if not h: return
    chg = False
    for q in soup(h).select(".que"):
        qt = q.select_one(".qtext")
        if not qt: continue
        qk = norm(qt.get_text(" ", strip=True))[:180]
        if not qk: continue
        cls = set(q.get("class") or [])
        ra = q.select_one(".rightanswer")
        rat = re.sub(r"^The correct answers?\s+(?:is|are)\s*:\s*", "", ra.get_text(" ", strip=True), flags=re.I).strip() if ra else ""
        chk = [x for x in (olbl(i) for i in q.select(".answer input[type='radio'],.answer input[type='checkbox']") if i.has_attr("checked")) if x]
        with clk:
            e = qm.setdefault(qk, {"correct": [], "wrong": [], "rightanswer": ""})
            g = gcache.setdefault(qk, {"correct": [], "wrong": [], "rightanswer": ""})
            if rat: e["rightanswer"] = g["rightanswer"] = rat; chg = True
            if "correct" in cls and "incorrect" not in cls and "partiallycorrect" not in cls and chk: e["correct"] = g["correct"] = chk; chg = True
            elif "incorrect" in cls or "partiallycorrect" in cls:
                pcache.pop(qk, None)
                for lb in chk:
                    if lb not in e["wrong"]: e["wrong"].append(lb)
                    if lb not in g["wrong"]: g["wrong"].append(lb); chg = True
    if chg: save_qc(False)

def learn_view(s, h, base, qm, us):
    lks = soup(h).find_all("a", href=re.compile(r"review\.php\?attempt="))
    if not lks: return
    u = urljoin(base, lks[-1]["href"])
    if "showall=" not in u: u += ("&showall=1" if "?" in u else "?showall=1")
    try: learn_rev(qg(s, u, us=us).text, qm)
    except Exception: pass

def mopts(opts, sv):
    pk = []
    for sl in sv:
        sn = norm(sl)
        if not sn: continue
        bi, bs = -1, 0.0
        for i, ot in enumerate(opts):
            on = norm(ot)
            if not on: continue
            if sn == on or sn in on or on in sn: bi, bs = i, 1.0; break
            sc = difflib.SequenceMatcher(None, sn, on).ratio()
            if sc > bs: bi, bs = i, sc
        if bi >= 0 and bs >= 0.85 and bi not in pk: pk.append(bi)
    return pk

def gmem(qk, qm):
    with clk:
        g, m, pr = gcache.get(qk) or {}, qm.get(qk) or {}, pcache.get(qk)
        return {"c": list(m.get("correct") or g.get("correct") or []), "ra": m.get("rightanswer") or g.get("rightanswer") or "",
                "w": list(dict.fromkeys((g.get("wrong") or []) + (m.get("wrong") or []))), "p": list(pr) if pr else []}

def bundle(sp, base):
    fm = sp.find("form", id="responseform")
    if not fm: return None
    hid, sls, mc, mat, txt = {}, [], [], [], []
    for i in fm.find_all("input"):
        n, tp = i.get("name"), (i.get("type") or "").lower()
        if n and tp == "hidden":
            v = i.get("value", "")
            if n == "slots":
                for x in re.findall(r"\d+", v):
                    if x not in sls: sls.append(x)
            else: hid[n] = v
    for q in fm.select(".que"):
        qt = q.select_one(".qtext")
        if not qt: continue
        qtx, qk = qt.get_text(" ", strip=True), norm(qt.get_text(" ", strip=True))[:180]
        ins = [i for i in q.select(".answer input[type='radio'],.answer input[type='checkbox']") if i.get("value") != "-1"]
        if ins:
            ro = [olbl(x) for x in ins]
            mc.append({"k": qk, "q": qtx, "m": ins[0].get("type") == "checkbox", "ro": ro, "o": [f"{i+1}. {l}" for i, l in enumerate(ro)], "sp": [{"n": x.get("name", ""), "v": x.get("value", "1")} for x in ins]})
            continue
        for se in q.select(".answer select"):
            if not se.get("name"): continue
            rw = se.find_parent("tr"); rt = rw.select_one(".text").get_text(" ", strip=True) if (rw and rw.select_one(".text")) else ""
            os_ = [(o.get("value"), o.get_text(strip=True)) for o in se.find_all("option") if o.get("value") and o.get("value") != "0"]
            if os_: mat.append({"n": se["name"], "q": qtx, "r": rt, "o": os_})
        for ti in q.select(".answer input[type='text'],.answer textarea"):
            if ti.get("name"): txt.append({"n": ti["name"], "q": qtx})
    return {"a": urljoin(base, fm.get("action") or ""), "h": hid, "s": sls, "mc": mc, "mt": mat, "tx": txt}

def _pval(val, multi, olen):
    if isinstance(val, dict): val = val.get("ans", val.get("a", val.get("answer", 1)))
    ns = [int(n) - 1 for n in re.findall(r"\d+", str(val))] or [0]
    return [p for p in (ns if multi else [ns[0]]) if 0 <= p < olen] or [0]

def batch_ai(keys, ks, items, tag, qm, rt=False):
    res, ask, wait, evs = {}, [], [], {}
    if not rt:
        for it in items:
            qk, ew = it["k"], None
            with ilk:
                if qk in inflight: ew = inflight[qk]
                else: ev = threading.Event(); inflight[qk] = evs[qk] = ev; ask.append(it)
            if ew: wait.append((it, ew))
    else: ask = list(items)
    try:
        tp = 0.15 if rt else 0.0
        for s0 in range(0, len(ask), 15):
            if not st["running"]: return None
            bat = ask[s0:s0+15]
            if len(bat) >= 2:
                bl = []
                for idx, it in enumerate(bat, 1):
                    m, hs = it.get("mem") or {}, []
                    if m.get("ra"): hs.append(f"Hint:{m['ra']}")
                    if m.get("w"): hs.append(f"WRONG:{'; '.join(m['w'])}")
                    bl.append(f"Q{idx}[{'MULTI' if it['m'] else '1'}]:{it['q']}{chr(10)+chr(10).join(hs) if hs else ''}\n" + "\n".join(it["o"]))
                log(f"⚡ {tag} {len(bat)} ጥያቄዎች በ1 JSON ጥሪ...")
                pr = 'Solve accurately. Return ONLY JSON like {"Q1":{"why":"short reason","ans":2},"Q2":{"why":"reason","ans":[1,3]}}.\n\n' + "\n\n".join(bl)
                ans = ask_ai(keys, ks, pr, tp, True)
                if not ans: return None
                ps = None
                try:
                    jm = re.search(r"\{[\s\S]*\}", ans)
                    if jm: ps = json.loads(jm.group(0))
                except Exception: pass
                if isinstance(ps, dict) and len(ps) >= len(bat):
                    for idx, it in enumerate(bat, 1):
                        vn = _pval(ps.get(f"Q{idx}", ps.get(str(idx), 1)), it["m"], len(it["ro"]))
                        ct = [it["ro"][p] for p in vn]; res[it["k"]] = {"i": vn, "t": ct}
                        with clk: pcache[it["k"]] = ct
                    continue
            for it in bat:
                if not st["running"]: return None
                m, hs = it.get("mem") or {}, []
                if m.get("ra"): hs.append(f"Hint:{m['ra']}")
                if m.get("w"): hs.append(f"WRONG:{'; '.join(m['w'])}")
                ans = ask_ai(keys, ks, f"Pick exact option number(s) ONLY.{' '+'; '.join(hs) if hs else ''}\nQ:{it['q']}\n" + "\n".join(it["o"]), tp, False)
                if not ans: return None
                vn = _pval(ans, it["m"], len(it["ro"]))
                ct = [it["ro"][p] for p in vn]; res[it["k"]] = {"i": vn, "t": ct}
                with clk: pcache[it["k"]] = ct
    finally:
        if evs:
            with ilk:
                for qk, ev in evs.items():
                    ev.set()
                    if inflight.get(qk) is ev: del inflight[qk]
    fb = []
    for it, ev in wait:
        ev.wait(15); m = gmem(it["k"], qm)
        sv = m["c"] or ([m["ra"]] if m["ra"] else []) or m["p"]
        pk = mopts(it["ro"], sv) if sv else []
        if pk: pk = pk if it["m"] else [pk[0]]; res[it["k"]] = {"i": pk, "t": [it["ro"][p] for p in pk]}
        else: fb.append(it)
    if fb and st["running"]:
        ex = batch_ai(keys, ks, fb, tag, qm, True)
        if ex is None: return None
        res.update(ex)
    return res

def mk_post(keys, ks, bds, tag, qm, rt=False):
    mc, mat, txt, hid, sls, act = [], [], [], {}, [], ""
    for b in bds:
        if not b: continue
        if not act and b["a"]: act = b["a"]
        hid.update(b["h"])
        for x in b["s"]:
            if x not in sls: sls.append(x)
        mc.extend(b["mc"]); mat.extend(b["mt"]); txt.extend(b["tx"])
    pd, need, hits = dict(hid), [], 0
    for it in mc:
        m, pk = gmem(it["k"], qm), None
        if m["c"]: pk = mopts(it["ro"], m["c"]) or None
        if not pk and m["ra"] and not it["m"]: pk = mopts(it["ro"], [m["ra"]]) or None
        if not pk and not rt and m["p"] and not m["w"]: pk = mopts(it["ro"], m["p"]) or None
        if pk:
            hits += 1
            for p in (pk if it["m"] else [pk[0]]):
                if it["sp"][p]["n"]: pd[it["sp"][p]["n"]] = it["sp"][p]["v"]
        else: it["mem"] = m; need.append(it)
    if hits and not need: log(f"🧠 {tag} {hits} ጥያቄዎች ከCache በ0s ተሞሉ!")
    if need:
        uq, sq = [], set()
        for it in need:
            if it["k"] not in sq: sq.add(it["k"]); uq.append(it)
        sv = batch_ai(keys, ks, uq, tag, qm, rt)
        if sv is None: return None, None, None
        for it in need:
            pl = sv.get(it["k"], {"i": [0], "t": []})
            pk = mopts(it["ro"], pl.get("t") or []) or [p for p in (pl.get("i") or [0]) if 0 <= p < len(it["sp"])] or [0]
            for p in (pk if it["m"] else [pk[0]]):
                if it["sp"][p]["n"]: pd[it["sp"][p]["n"]] = it["sp"][p]["v"]
    for mt in mat:
        if not st["running"]: return None, None, None
        ans = ask_ai(keys, ks, f"Match option number ONLY.\n{mt['q']}\nItem:{mt['r']}\n" + "\n".join(f"{i+1}.{l}" for i, (_, l) in enumerate(mt["o"])))
        if not ans: return None, None, None
        mm = re.search(r"\d+", ans); pk = int(mm.group())-1 if mm else 0
        if 0 <= pk < len(mt["o"]): pd[mt["n"]] = mt["o"][pk][0]
    for ti in txt:
        if not st["running"]: return None, None, None
        ans = ask_ai(keys, ks, f"Concise exact answer:\n{ti['q']}")
        if not ans: return None, None, None
        pd[ti["n"]] = ans.strip()[:300]
    return act, pd, sls

def one_post(s, resp, tag, keys, ks, qm, rt, us):
    sp = soup(resp.text); exp = len(sp.select(".qn_buttons .qnbutton"))
    sn, urls = {resp.url.split("#")[0]}, []
    for a in sp.select(".qn_buttons a.qnbutton[href*='attempt.php'],#mod_quiz_navblock a[href*='attempt.php'],.othernav a[href*='attempt.php']"):
        h = a.get("href")
        if h and "summary.php" not in h:
            fu = urljoin(resp.url, h).split("#")[0]
            if "attempt.php" in fu and fu not in sn: sn.add(fu); urls.append(fu)
    fb = bundle(sp, resp.url); del sp
    if not fb: return None
    bds = [fb]
    if urls:
        def _f(u):
            if not st["running"]: return None
            try:
                pr = qg(s, u, 25, us); return bundle(soup(pr.text), pr.url) if "attempt.php" in pr.url else None
            except Exception: return None
        with ThreadPoolExecutor(max_workers=5) as ex: bds.extend([b for b in ex.map(_f, urls[:60]) if b])
    sls = list(dict.fromkeys(x for b in bds for x in b["s"]))
    if not sls or (exp > 0 and len(sls) < exp): return None
    act, pd, csls = mk_post(keys, ks, bds, tag, qm, rt)
    if pd is None: return "ABORT"
    pd.update({"slots": ",".join(csls), "thispage": "0", "nextpage": "-1", "timeup": "0", "finishattempt": "1"})
    sr = qp(s, act, data=pd, to=38, us=us)
    if sr and "summary.php" in sr.url:
        sf = soup(sr.text).find("form", action=re.compile(r"processattempt\.php"))
        if sf: sd = fdata(sf, False); sd["finishattempt"] = "1"; sr = qp(s, urljoin(sr.url, sf["action"]), data=sd, to=35, us=us)
    return sr if (sr and ("review.php" in sr.url or "view.php" in sr.url)) else None

def solve_q(s, u, h, t, cl, keys, ks, qm, rt, blk, us):
    tag = f"[{u.split('@')[0]}|{cl[:14]}]"
    qr = qg(s, h, us=us); qsp = soup(qr.text)
    if "not available unless" in qr.text.lower() or "currently hidden" in qr.text.lower():
        np = lprereqs(qsp); log(f"🔒 {tag} '{t}' ተቆልፏል"); return False, None, np
    pas, gi, pct = qstat(qr.text)
    if gi == "no_attempts_left": return True, pct or 0.0, []
    if pct is not None and pct >= 99.5: return True, pct, []
    if pas is True and not rt: return True, pct or 85.0, []
    if pct is not None: learn_view(s, qr.text, qr.url, qm, us)
    ct = qsp.find("a", href=re.compile(r"attempt\.php"))
    if ct: ar = qg(s, urljoin(qr.url, ct["href"]), us=us)
    else:
        fm = qsp.find("form", action=re.compile(r"startattempt\.php"))
        if not fm: return True, pct or 0.0, lprereqs(qsp)
        ar = qp(s, urljoin(qr.url, fm["action"]), data=fdata(fm, True), us=us)
    if ar and "startattempt.php" in ar.url:
        pf = soup(ar.text).find("form", action=re.compile(r"startattempt\.php"))
        if pf: pd = fdata(pf, True); pd["preflightcheck"] = "1"; ar = qp(s, urljoin(ar.url, pf["action"]), data=pd, us=us)
    if not ar or ("attempt.php" not in ar.url and "summary.php" not in ar.url): return False, pct or 0.0, []

    rev = None
    if "attempt.php" in ar.url and st["running"]:
        tr = one_post(s, ar, tag, keys, ks, qm, rt, us)
        if tr == "ABORT": return False, 0.0, []
        if tr is not None: rev = tr
    if rev is None and st["running"]:
        for _ in range(100):
            if not st["running"] or not ar or "attempt.php" not in ar.url: break
            asp = soup(ar.text); bd = bundle(asp, ar.url); nv = "Next page"
            af = asp.find("form", id="responseform")
            if af:
                for i in af.find_all(["input", "button"]):
                    if i.get("name") == "next" and (i.get("type") or "").lower() == "submit": nv = i.get("value") or i.get_text(strip=True) or "Next page"
            if not bd: break
            act, pd, sls = mk_post(keys, ks, [bd], tag, qm, rt)
            if pd is None: return False, 0.0, []
            pd["slots"] = ",".join(sls); pd["next"] = nv; ar = qp(s, act, data=pd, us=us)
        if ar and "summary.php" in ar.url and st["running"]:
            sf = soup(ar.text).find("form", action=re.compile(r"processattempt\.php"))
            if sf: sd = fdata(sf, False); sd["finishattempt"] = "1"; rev = qp(s, urljoin(ar.url, sf["action"]), data=sd, us=us)
    if not st["running"]: return False, 0.0, []

    pa, ia, pcta = None, "", None
    if rev is not None and "review.php" in rev.url:
        learn_rev(rev.text, qm); pcta = rpct(rev.text)
        if pcta is not None: ia, pa = f"{pcta:.0f}%", (pcta >= 80.0)
    if pa is None:
        cr = qg(s, h, us=us); pa, ia, pcta = qstat(cr.text)
        if pa is not True: learn_view(s, cr.text, cr.url, qm, us)
    if pa is True: log(f"⚡✅ {tag} '{t}' አልፏል ({ia})!"); return True, (pcta or 90.0), []
    if not blk and ia != "failed_badge" and pcta is not None and pcta >= 70.0: log(f"✅ {tag} '{t}' ({ia})!"); return True, pcta, []
    log(f"🔁 {tag} '{t}' ({ia}) — ዳግም ይሞክራል..."); return False, pcta or 0.0, []

def csnap(s, cu, us):
    r = qg(s, cu, 30, us); sp = soup(r.text); sk = skey(r.text)
    h1 = sp.find("h1"); ct = h1.get_text(" ", strip=True)[:34] if (h1 and h1.get_text(strip=True)) else ""
    sps = [sp]; cm = re.search(r"id=(\d+)", cu); cid = cm.group(1) if cm else ""
    if cid:
        sn, su = {cu.split("#")[0]}, []
        for a in sp.find_all("a", href=True):
            h = urljoin(cu, a["href"]).split("#")[0]
            if (re.search(rf"/course/view\.php\?id={cid}&section=\d+", h) or re.search(r"/course/section\.php\?id=\d+", h)) and h not in sn: sn.add(h); su.append(h)
        if su and len(sp.select("a[href*='/mod/quiz/view.php']")) < 3:
            def _fs(u):
                try: return soup(qg(s, u, 25, us).text)
                except Exception: return None
            with ThreadPoolExecutor(max_workers=5) as ex: sps.extend([x for x in ex.map(_fs, su[:24]) if x])
    lp, slp, ns, sn, fbs, qm, cs, md = [], set(), [], set(), [], {}, [], 0
    for x in sps:
        for p in lprereqs(x):
            pn = norm(p)
            if pn and pn not in slp: slp.add(pn); lp.append(p)
        for act in x.select("li.activity,.activity-item"):
            if not st["running"]: break
            if mark_done(s, act, sk, us): md += 1
            lk = act.select_one("a.aalink,.activityname a,.activityinstance a,a[href*='/mod/']")
            if not lk or not lk.get("href"): continue
            h, t, df = urljoin(cu, lk["href"]).split("#")[0], ctitle(lk)[:65], is_done(act)
            sc = act.find_parent(["li", "div"], class_=re.compile(r"section"))
            sct = sc.select_one("h2,h3,.sectionname").get_text(" ", strip=True) if (sc and sc.select_one("h2,h3,.sectionname")) else ""
            if is_ca(act, h, t, sct):
                if h not in cs: cs.append(h)
            elif "/mod/quiz/view.php" in h:
                if h not in qm: qm[h] = {"t": t, "d": df}
            elif "/mod/feedback/" in h and not df: fbs.append((h, t))
            elif "/mod/" in h and not df and h not in sn: sn.add(h); ns.append((h, t))
        for a in x.find_all("a", href=True):
            h = urljoin(cu, a["href"]).split("#")[0]
            if "/mod/quiz/view.php" in h and h not in qm: qm[h] = {"t": ctitle(a)[:65], "d": False}
            elif is_cu(h) and h not in cs: cs.append(h)
    return {"t": ct, "lp": lp, "n": ns, "f": fbs, "q": qm, "c": cs, "m": md}

def proc_course(s, u, cu, cn, tot, keys, ks, us, qc):
    cl, su = f"Course {cn}", u.split("@")[0]
    upd(u, step=f"ኮርስ {cn}/{tot} እየከፈተ ነው...")
    gm, gq = get_grades(s, cu, us)
    pas, trm, qms, qn, vn, fn, vfb, elp, cset, gc_ = set(), {}, {}, set(), set(), [], set(), [], False, False
    nths, nst, nlk = [], {"d": 0, "t": 0}, threading.Lock()

    def run_n(nl, lb):
        if not nl: return
        with nlk: nst["t"] += len(nl); d_, t_ = nst["d"], nst["t"]
        upd(u, notes=f"{d_}/{t_}"); log(f"📖 [{su}|{lb[:14]}] {len(nl)} ኖቶች 100% እየታዩ ነው...")
        def _bg():
            def _1(it):
                if not st["running"]: return
                ok = view_note(s, it[0], us)
                with nlk:
                    if ok: vn.add(it[0]); nst["d"] += 1
                    else: fn.append(it)
                    dd, tt = nst["d"], nst["t"]
                if dd % 15 == 0 or dd == tt:
                    upd(u, notes=f"{dd}/{tt}")
                    if dd % 60 == 0 or dd == tt: log(f"📖 [{su}|{lb[:14]}] ኖት: {dd}/{tt} ✓")
            with ThreadPoolExecutor(max_workers=5) as ex: list(ex.map(_1, nl))
        th = threading.Thread(target=_bg, daemon=True); th.start(); nths.append(th)

    nerr = 0
    for _ in range(50):
        if not st["running"]: break
        try: sn = csnap(s, cu, us); nerr = 0
        except Exception:
            nerr += 1
            if nerr >= 4 or not st["running"]: raise
            log(f"⚠️ [{su}] ኔትወርክ ዘገየ — 3s ጠብቆ ይቀጥላል..."); wsleep(3); continue
        if not cset:
            if sn["t"]: cl = sn["t"]
            cset = True; upd(u, step=f"ኮርስ {cn}/{tot}: {cl}")
        lps = list(sn["lp"]); slp = {norm(p) for p in lps}
        for p in elp:
            if norm(p) not in slp: slp.add(norm(p)); lps.append(p)
        qm = sn["q"]
        for gh, gt, _ in gq:
            if gh not in qm: qm[gh] = {"t": gt, "d": False}
        did = sn["m"] > 0
        nn = [(x, t) for (x, t) in sn["n"] if x not in qn]
        if nn and st["running"]:
            for x, _ in nn: qn.add(x)
            run_n(nn, cl); did = True
        for fu, _ in sn["f"]:
            if st["running"] and fu not in vfb: do_fb(s, fu, us); vfb.add(fu); did = True
        blk, nor = [], []
        for qh, qi in qm.items():
            ib = any(nmatch(qi["t"], p) for p in lps)
            if ib and qh in pas and trm.get(qh, 0) < 4 and gm.get(qh, 0.0) < 99.5: pas.discard(qh)
            (blk if ib else nor).append((qh, qi["t"], qi["d"], ib))
        qd = False
        for qh, qt, qdn, ib in (blk + nor):
            if not st["running"]: break
            if qh in pas: continue
            pp = gm.get(qh)
            if (not ib and ((pp is not None and pp >= 80.0) or qdn)) or (ib and pp is not None and pp >= 99.5): pas.add(qh); continue
            mt, tr = (4 if ib else 3), trm.get(qh, 0)
            if tr >= mt: pas.add(qh); continue
            trm[qh] = tr + 1; upd(u, step=f"ኮርስ {cn}/{tot} • {qt[:24]}")
            log(f"📝 [{su}|{cl[:14]}] {'🔓 ' if ib else ''}{qt} ({tr+1}/{mt})")
            try: ok, np, dp = solve_q(s, u, qh, qt, cl, keys, ks, qms.setdefault(qh, {}), (tr > 0) or (ib and pp is not None and pp < 99.5), ib, us)
            except Exception: log(f"⚠️ [{su}] '{qt[:18]}' ኔትወርክ — ዳግም ይሞክራል"); trm[qh] = tr; wsleep(2.5); continue
            if not st["running"]: break
            if np is not None: gm[qh] = max(gm.get(qh, 0.0), np)
            if dp:
                for x in dp:
                    if x not in elp: elp.append(x)
                trm[qh] = tr; continue
            if ok: pas.add(qh); qc["n"] += 1; upd(u, quizzes=qc["n"])
            qd = did = True
            if "final" in qt.lower(): break
        if not st["running"]: break
        if sn["c"] and not gc_:
            for ci, c_u in enumerate(sn["c"]):
                if claim_cert(s, u, cl if ci == 0 else f"{cl}_{ci+1}", c_u, True, us): gc_ = True
        if not did and not qd:
            for th in nths:
                if th.is_alive() and st["running"]: upd(u, step=f"ኮርስ {cn}/{tot} • ኖቶች 100%..."); th.join(300)
            with nlk: rb = list(fn); fn.clear()
            if rb and st["running"]:
                def _rt(it):
                    if st["running"] and view_note(s, it[0], us):
                        with nlk: vn.add(it[0]); nst["d"] += 1; upd(u, notes=f"{nst['d']}/{nst['t']}")
                with ThreadPoolExecutor(max_workers=5) as ex: list(ex.map(_rt, rb))
                continue
            break

    if st["running"]:
        for th in nths:
            if th.is_alive(): upd(u, step=f"ኮርስ {cn}/{tot} • ቀሪ ኖቶች 100%..."); th.join(300)
        with nlk: rem = list(fn); fn.clear()
        for it in rem:
            if st["running"] and view_note(s, it[0], us):
                with nlk: nst["d"] += 1; upd(u, notes=f"{nst['d']}/{nst['t']}")
    if not st["running"]: save_st(True); return
    if not gc_:
        try:
            sn = csnap(s, cu, us)
            en = [(x, t) for (x, t) in sn["n"] if x not in vn]
            if en:
                with ThreadPoolExecutor(max_workers=5) as ex: list(ex.map(lambda it: view_note(s, it[0], us), en))
            for ci, c_u in enumerate(sn["c"]):
                if claim_cert(s, u, cl if ci == 0 else f"{cl}_{ci+1}", c_u, False, us): gc_ = True
        except Exception: pass
    if gc_: log(f"✅ [{su}] {cl} 100% ኖት+Quiz አልቆ PDF ወርዷል!")
    save_qc(True); save_st(True); gc.collect()

def run_acc(idx, u, pw, man, keys, ks):
    if idx > 0: wsleep(min(3.0, idx * 0.8))
    if not st["running"]: return
    upd(u, status="running", step="Login...", error="", notes="0/0", quizzes=0)
    lu, us = "https://digitalamhara.et/dl/login/index.php", threading.Semaphore(6)
    try:
        s = mk_sess(16, False)
        tk = soup(qg(s, lu, 28, us).text).find("input", {"name": "logintoken"})
        r = qp(s, lu, data={"anchor": "", "logintoken": tk["value"] if tk else "", "username": u, "password": pw}, to=28, us=us)
        if "login/index.php" in r.url: upd(u, status="error", step="", error="Email/Password ተሳስቷል"); log(f"❌ [{u}] Login አልተሳካም"); return
        log(f"✅ [{u.split('@')[0]}] Login ተሳክቷል!"); my_certs(s, u, us)
        cs = find_cs(s, man, skey(r.text), us) or [f"https://digitalamhara.et/dl/course/view.php?id={i}" for i in (2, 3, 4)]
        qc = {"n": 0}
        for i, cu in enumerate(cs, 1):
            if not st["running"]: break
            proc_course(s, u, cu, i, len(cs), keys, ks, us, qc)
        if st["running"]: my_certs(s, u, us); upd(u, status="done", step="ሁሉም ኮርሶች 100% አለቁ!", inc=True); log(f"🎉 [{u.split('@')[0]}] ተጠናቋል!")
        else: upd(u, status="error", error=st["aborted_reason"] or "ቆሟል")
    except Exception as e: log(f"❌ [{u.split('@')[0]}] ስህተት: {e}"); upd(u, status="error", error=str(e)[:80])
    finally: save_st(True)

def run_all(accs, man, keys, conc):
    st["running"], st["aborted_reason"], st["started_at"], ks = True, "", time.time(), {"r": 0}
    threading.Thread(target=keep_alive, daemon=True).start()
    try:
        wk = max(1, min(5, int(conc), len(accs)))
        log(f"🚀 {len(accs)} ሰዎች በ{wk} መስመር (v9 Ultra) ተጀምረዋል! Cache: {len(gcache)}")
        with ThreadPoolExecutor(max_workers=wk) as ex:
            for f in [ex.submit(run_acc, i, a["email"], a["password"], man, keys, ks) for i, a in enumerate(accs)]: f.result()
        if st["running"] and not st["aborted_reason"]: log(f"🏆 ሁሉም {len(accs)} ሰዎች በ{int(time.time()-st['started_at'])}s አለቁ! PDF: {len(st['certs'])}")
    except Exception as e: st["aborted_reason"] = str(e); log(f"❌ ስህተት: {e}")
    finally: st["running"] = False; save_qc(True); save_st(True)

def get_c(cid):
    try:
        for fn in os.listdir(CDIR):
            if fn.startswith(f"{cid}_"):
                with open(os.path.join(CDIR, fn), "rb") as f: return {"fn": fn[len(cid)+1:], "d": f.read()}
    except Exception: pass
    return None

@app.route("/")
def index(): set_bu(request); return render_template_string(HTML)
@app.route("/ping")
def ping(): return "ok", 200
@app.route("/export_cache")
def exp_c():
    with clk: raw = json.dumps(gcache, ensure_ascii=False)
    return Response(raw, mimetype="application/json", headers={"Content-Disposition": 'attachment; filename="dl_bot_answers.json"'})
@app.route("/import_cache", methods=["POST"])
def imp_c():
    try:
        inc = request.get_json(force=True)
        if not isinstance(inc, dict): return jsonify({"ok": False, "message": "ትክክለኛ JSON አይደለም!"}), 400
        n = 0
        with clk:
            for k, v in inc.items():
                if isinstance(v, dict): gcache[k] = v; n += 1
        save_qc(True); log(f"📂 {n} መልሶች ተጭነዋል (ጠቅላላ: {len(gcache)})"); return jsonify({"ok": True, "message": f"✅ {n} መልሶች ተጭነዋል!"})
    except Exception as e: return jsonify({"ok": False, "message": str(e)}), 400
@app.route("/download_cert/<cid>")
def dl_c(cid):
    it = get_c(cid); return Response(it["d"], mimetype="application/pdf", headers={"Content-Disposition": f'attachment; filename="{it["fn"]}"'}) if it else ("አልተገኘም", 404)
@app.route("/view_cert/<cid>")
def vw_c(cid):
    it = get_c(cid); return Response(it["d"], mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="{it["fn"]}"'}) if it else ("አልተገኘም", 404)
@app.route("/download_all_zip")
def dl_z():
    with slk: cs = list(st["certs"])
    buf, n, used = io.BytesIO(), 0, set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for c in cs:
            it = get_c(c["id"]) if c.get("is_pdf") else None
            if not it: continue
            fn = it["fn"]
            while fn in used: fn = f"{c['id'][:4]}_{fn}"
            used.add(fn); zf.writestr(fn, it["d"]); n += 1
    return Response(buf.getvalue(), mimetype="application/zip", headers={"Content-Disposition": 'attachment; filename="All_Certificates.zip"'}) if n else ("PDF የለም", 404)
@app.route("/test")
def t_c():
    try:
        t0 = time.time(); r = requests.get("https://digitalamhara.et/dl/login/index.php", timeout=15, verify=False)
        m = f"✅ ግንኙነት ተሳክቷል! Status: {r.status_code} ({round(time.time()-t0, 2)}s)"; log(m); return jsonify({"ok": True, "message": m})
    except Exception as e: m = f"❌ ስህተት: {e}"; log(m); return jsonify({"ok": False, "message": m})

def _launch(accs, courses, keys, conc, replace_all=True):
    with alk:
        for k in keys: dead.discard(("K", k))
    with slk:
        st["aborted_reason"] = ""
        if replace_all:
            st["users"] = [{"email": a["email"], "status": "queued", "step": "ወረፋ ላይ...", "notes": "0/0", "quizzes": 0, "certs_count": 0, "error": ""} for a in accs]
            ne = {a["email"] for a in accs}; st["certs"] = [c for c in st["certs"] if c.get("user") in ne]; st["logs"] = [f"🚀 {len(accs)} አካውንት(ቶች) በv9 Ultra ተጀምረዋል..."]
        else:
            re_em = {a["email"] for a in accs}
            for u in st["users"]:
                if u["email"] in re_em: u.update({"status": "queued", "step": "ዳግም ወረፋ ላይ...", "error": ""})
            log(f"🔁 {len(accs)} ያልተሳኩ አካውንቶች ዳግም ተጀምረዋል...")
    save_st(True); threading.Thread(target=run_all, args=(accs, courses, keys, conc), daemon=True).start()

@app.route("/start", methods=["POST"])
def start():
    set_bu(request)
    if st["running"]: return jsonify({"ok": False, "message": "ቦቱ አሁንም እየሰራ ነው!"})
    d = request.json or {}; accs, sn = [], set()
    for a in (d.get("accounts") or []):
        e, p = (a.get("email") or "").strip(), (a.get("password") or "").strip()
        if e and p and e not in sn: sn.add(e); accs.append({"email": e, "password": p})
    if not accs and d.get("email") and d.get("password"): accs.append({"email": d["email"].strip(), "password": d["password"].strip()})
    keys = [k.strip() for k in re.split(r"[\n,\s]+", d.get("api_keys", "")) if k.strip()]
    if not accs or not keys: return jsonify({"ok": False, "message": "Email/Password እና API Key ሙላ!"})
    _launch(accs, d.get("courses", ""), keys, max(1, min(5, int(d.get("concurrency") or 4))), True)
    return jsonify({"ok": True, "message": "ተጀምሯል"})

@app.route("/retry_failed", methods=["POST"])
def retry_failed():
    set_bu(request)
    if st["running"]: return jsonify({"ok": False, "message": "ቦቱ አሁንም እየሰራ ነው!"})
    d = request.json or {}
    pmap = {(a.get("email") or "").strip(): (a.get("password") or "").strip() for a in (d.get("accounts") or [])}
    with slk: failed_em = [u["email"] for u in st["users"] if u.get("status") == "error"]
    accs = [{"email": em, "password": pmap[em]} for em in failed_em if pmap.get(em)]
    keys = [k.strip() for k in re.split(r"[\n,\s]+", d.get("api_keys", "")) if k.strip()]
    if not accs or not keys: return jsonify({"ok": False, "message": "የሚደገም ያልተሳካ አካውንት ወይም API Key የለም!"})
    _launch(accs, d.get("courses", ""), keys, max(1, min(5, int(d.get("concurrency") or 4))), False)
    return jsonify({"ok": True, "message": "ዳግም ተጀምሯል"})

@app.route("/stop", methods=["POST"])
def stop(): st["running"] = False; st["aborted_reason"] = "በተጠቃሚ ቆሟል"; log("⏹️ ቦቱ ቆሟል።"); save_st(True); return jsonify({"ok": True})

@app.route("/reset", methods=["POST"])
def reset():
    st["running"] = False
    with slk: st["aborted_reason"], st["users"], st["certs"], st["logs"] = "", [], [], ["🔄 ጸድቷል። አዳዲስ ሰዎችን አስገብተህ ጀምር (API Keys እና መልሶች አልጠፉም)።"]
    for fn in os.listdir(CDIR):
        try: os.remove(os.path.join(CDIR, fn))
        except Exception: pass
    save_st(True); return jsonify({"ok": True})

@app.route("/status")
def status():
    with slk:
        with clk: cc = len(gcache)
        el = int(time.time() - st["started_at"]) if st["running"] and st["started_at"] else 0
        return jsonify({"running": st["running"], "elapsed": el, "aborted_reason": st["aborted_reason"], "users": st["users"], "certs": st["certs"], "cache_count": cc, "logs": st["logs"][-150:]})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
