import os, io, gc, re, time, uuid, json, zipfile, difflib, threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin
import requests, urllib3
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup
from flask import Flask, request, jsonify, render_template_string, Response

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
try:
    import lxml  # noqa: F401
    PAR = "lxml"
except Exception:
    PAR = "html.parser"

app = Flask(__name__)
CDIR, SFILE, QFILE = "/tmp/dl_bot_certs", "/tmp/dl_bot_state.json", "/tmp/dl_bot_qcache.json"
os.makedirs(CDIR, exist_ok=True)

slk, clk, alk, ilk = threading.Lock(), threading.Lock(), threading.Lock(), threading.Lock()
qsem, nsem = threading.Semaphore(24), threading.Semaphore(20)
gcache, pcache, inflight, dead, cool = {}, {}, {}, set(), {}
_last_save = {"q": 0.0, "s": 0.0}

PROVS = {
    "cerebras": ("https://api.cerebras.ai/v1/chat/completions", ["llama-3.3-70b", "llama3.1-8b"]),
    "groq": ("https://api.groq.com/openai/v1/chat/completions", ["llama-3.3-70b-versatile", "meta-llama/llama-4-scout-17b-16e-instruct", "llama-3.1-8b-instant"]),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", ["meta-llama/llama-3.3-70b-instruct:free", "google/gemini-2.0-flash-exp:free", "qwen/qwen3-32b:free", "openrouter/free"]),
    "gemini": ("", ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]),
}

st = {
    "running": False,
    "started_at": 0.0,
    "aborted_reason": "",
    "base_url": os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/"),
    "users": [],
    "certs": [],
    "logs": ["ዝግጁ ነው። Email/Password እና API Key አስገብተህ '▶️ ሁሉንም ጀምር' ንካ (v9 Ultra 5x Speed + High Accuracy)።"],
}

soup = lambda h: BeautifulSoup(h, PAR)
norm = lambda t: re.sub(r"[^a-z0-9]+", "", re.sub(r"\bquiz\b$", "", (t or "").lower()).strip())
sfn = lambda t: re.sub(r"[^a-zA-Z0-9_-]+", "_", (t or "cert")).strip("_")[:42] or "cert"
prov = lambda k: "cerebras" if k.startswith("csk-") else "groq" if k.startswith("gsk_") else "openrouter" if k.startswith("sk-or-") else "gemini"
is_pdf = lambda r: bool(r and r.status_code == 200 and ("application/pdf" in (r.headers.get("Content-Type") or "").lower() or r.content[:4] == b"%PDF"))
is_cu = lambda u: any(k in (u or "").lower() for k in ("/mod/customcert/", "/mod/certificate/", "/mod/simplecertificate/", "/mod/coursecertificate/", "/admin/tool/certificate/"))

def mk_sess(pool=24, v=False):
    s = requests.Session()
    s.verify = v
    ad = HTTPAdapter(pool_connections=pool, pool_maxsize=pool, max_retries=0)
    s.mount("https://", ad)
    s.mount("http://", ad)
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36",
        "Accept-Encoding": "gzip, deflate",
        "Connection": "keep-alive",
    })
    return s

AI_SESS = mk_sess(pool=32, v=True)

def load_disk():
    global gcache
    for fn, tp in ((QFILE, "q"), (SFILE, "s")):
        try:
            if not os.path.exists(fn):
                continue
            with open(fn, encoding="utf-8") as f:
                d = json.load(f)
            if tp == "q" and isinstance(d, dict):
                gcache = d
            elif tp == "s":
                st["users"], st["certs"] = d.get("users", []), d.get("certs", [])
                if d.get("logs"):
                    st["logs"] = d["logs"]
        except Exception:
            pass

def save_qc(force=False):
    now = time.time()
    if not force and now - _last_save["q"] < 4.0:
        return
    try:
        with clk:
            sn = dict(gcache)
            _last_save["q"] = now
        with open(QFILE, "w", encoding="utf-8") as f:
            json.dump(sn, f, ensure_ascii=False)
    except Exception:
        pass

def save_st(force=False):
    now = time.time()
    if not force and now - _last_save["s"] < 3.0:
        return
    try:
        with slk:
            sn = {"users": st["users"], "certs": st["certs"], "logs": st["logs"][-150:]}
            _last_save["s"] = now
        with open(SFILE, "w", encoding="utf-8") as f:
            json.dump(sn, f, ensure_ascii=False)
    except Exception:
        pass

load_disk()

def log(m):
    with slk:
        st["logs"].append(f"[{time.strftime('%H:%M:%S')}] {m}")
        if len(st["logs"]) > 300:
            st["logs"] = st["logs"][-300:]

def upd(em, **kw):
    inc = kw.pop("inc", False)
    with slk:
        for u in st["users"]:
            if u["email"] == em:
                for k, v in kw.items():
                    if v is not None:
                        u[k] = v
                if inc:
                    u["certs_count"] = sum(1 for c in st["certs"] if c.get("user") == em and c.get("is_pdf"))
                break

def set_bu(req):
    eu = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if eu:
        st["base_url"] = eu
        return
    h = (req.host or "").strip()
    if h and "127.0.0.1" not in h and "localhost" not in h:
        st["base_url"] = f"{'https' if 'onrender.com' in h else req.headers.get('X-Forwarded-Proto', 'https')}://{h}".rstrip("/")

def keep_alive():
    while st["running"]:
        for _ in range(90):
            if not st["running"]:
                return
            time.sleep(1)
        b = st.get("base_url") or os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
        if b.startswith("http"):
            try:
                requests.get(f"{b}/ping", timeout=8, verify=False)
            except Exception:
                pass

def wsleep(sec):
    e = time.time() + sec
    while st["running"] and time.time() < e:
        time.sleep(min(0.25, max(0.05, e - time.time())))

def qreq(s, m, u, data=None, jd=None, to=30, us=None):
    err = None
    for i in range(5):
        if not st["running"]:
            raise RuntimeError("ቆሟል")
        try:
            def _do():
                if m == "G":
                    return s.get(u, timeout=max(to, 25), verify=False)
                return s.post(u, json=jd, timeout=max(to, 28), verify=False) if jd is not None else s.post(u, data=data, timeout=max(to, 28), verify=False)
            if us:
                with us:
                    with qsem:
                        return _do()
            with qsem:
                return _do()
        except Exception as e:
            err = e
            if not st["running"]:
                raise
            wsleep(min(8.0, 1.2 * (i + 1)))
    raise err

qg = lambda s, u, to=30, us=None: qreq(s, "G", u, to=to, us=us)
qp = lambda s, u, data=None, jd=None, to=32, us=None: qreq(s, "P", u, data=data, jd=jd, to=to, us=us)

HTML = """<!DOCTYPE html><html lang="am"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TurboJet v9 Ultra</title><style>*{box-sizing:border-box}body{font-family:system-ui,sans-serif;background:#f0f4f8;margin:0;padding:12px;color:#1e293b}.card{max-width:580px;margin:auto;background:#fff;padding:16px;border-radius:16px;box-shadow:0 4px 20px rgba(0,0,0,.08)}h2{margin:0 0 8px;color:#0f62fe;font-size:17.5px;display:flex;align-items:center;justify-content:space-between}.bdg{background:#dbeafe;color:#1e40af;font-size:11px;padding:3px 8px;border-radius:99px}#rb{padding:9px 12px;border-radius:8px;font-size:12.5px;font-weight:700;margin-bottom:8px;background:#e8f0fe;color:#174ea6}#rb.on{background:#e6f4ea;color:#137333;border:1px solid #34a853}#rb.er{background:#fce8e6;color:#c5221f;border:1px solid #d93025}.nl{padding:7px 10px;border-radius:7px;font-size:12px;font-weight:700;background:#ecfdf5;color:#065f46;border:1px solid #a7f3d0;margin-bottom:8px}.mt{display:flex;justify-content:space-between;font-size:11.5px;color:#334155;background:#f8fafc;padding:8px 10px;border-radius:8px;margin-bottom:8px;border:1px solid #e2e8f0}.cb,.rw,.at,.ca{display:flex;gap:6px}.cb{margin-bottom:8px}.cb a,.cb label{flex:1;text-align:center;padding:7px;border-radius:7px;font-size:11.5px;font-weight:700;cursor:pointer;text-decoration:none;color:#fff;margin:0}label{display:block;font-size:13px;margin-top:10px;font-weight:700}input[type=text],input[type=password],textarea,select{width:100%;padding:9px;margin-top:4px;border:1px solid #cbd5e1;border-radius:8px;font-size:13.5px;background:#fff}.ab{margin-top:6px;border:1px solid #e2e8f0;border-radius:10px;padding:8px;background:#f8fafc}.ar{display:flex;gap:6px;margin-bottom:6px}.ar input{margin:0;padding:8px;font-size:13px}.ae{flex:1.3}.ap{flex:1}.ad{width:34px;height:34px;background:#fee2e2;color:#b91c1c;border:1px solid #fecaca;border-radius:7px;font-weight:700;cursor:pointer}.btn{flex:1;padding:10px;border:none;border-radius:8px;font-weight:700;font-size:13px;color:#fff;cursor:pointer}.btn:disabled{opacity:.5}.bb{background:#0f62fe}.bp{background:#6366f1}.bg{background:#16a34a}.br{background:#dc2626}.bo{background:#d97706}.b0{background:#475569;width:100%;margin-top:8px;font-size:12.5px}.ck{display:flex;align-items:center;gap:8px;margin-top:9px;font-size:12.5px;font-weight:400}.ck input{width:auto;margin:0}#bp,#ub,#cbx{display:none;margin-top:10px;padding:10px;border-radius:10px}#bp{background:#eef2ff;border:1px solid #c7d2fe}#ub{background:#eff6ff;border:1px solid #93c5fd}#cbx{background:#fef3c7;border:1px solid #f59e0b}.ui{background:#fff;padding:8px;border-radius:7px;margin-bottom:6px;border:1px solid #dbeafe;font-size:12px;display:flex;justify-content:space-between;align-items:center;gap:6px}.us{color:#1d4ed8;font-size:11.5px;margin-top:2px}.ut{color:#475569;font-size:11px;margin-top:2px}.tg{white-space:nowrap;font-weight:700;font-size:11px;padding:3px 8px;border-radius:99px;background:#e5e7eb}.tg.running{background:#dcfce7;color:#166534}.tg.done{background:#dbeafe;color:#1e40af}.tg.error{background:#fee2e2;color:#991b1b}.ch{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:6px}.bz{padding:6px 10px;background:#b45309;color:#fff;text-decoration:none;border-radius:6px;font-size:12px;font-weight:700}.ci{background:#fff;padding:9px;border-radius:8px;margin-bottom:7px;border:1px solid #fde68a;font-size:12.5px}.ca{margin-top:6px}.ca a{flex:1;text-align:center;padding:7px;color:#fff;text-decoration:none;border-radius:6px;font-weight:700;font-size:12px}#lg{margin-top:12px;background:#0f172a;color:#4ade80;padding:10px;border-radius:8px;font-family:monospace;font-size:11.5px;height:250px;overflow-y:auto;white-space:pre-wrap;word-break:break-word}</style></head><body><div class="card"><h2><span>🚀 TurboJet v9 Ultra</span><span class="bdg">5x Speed • JSON AI</span></h2><div id="rb">⚪ ዝግጁ ነው (5x Parallel + Strict JSON AI + 100% ኖት)</div><div class="nl">📖 ሁሉም ኖቶች በግዴታ 100% ይታያሉ — አንድም ኖት ሳይታይ አይዘለልም!</div><div class="mt"><span>🧠 መልሶች: <b id="cc">0</b></span><span>👥 ሰዎች: <b id="uc">0</b></span><span>🎓 PDF: <b id="pc">0</b></span><span>⏱️ ጊዜ: <b id="tm">0s</b></span></div><div class="cb"><a style="background:#0f766e" href="/export_cache" download="dl_bot_answers.json">💾 መልሶችን አስቀምጥ</a><label style="background:#475569">📂 መልሶችን ጫን<input type="file" accept=".json" style="display:none" onchange="imp(this)"></label></div><button class="btn bb" style="width:100%;margin-bottom:6px" onclick="tc()">🔍 ግንኙነት ፈትሽ (Test Connection)</button><label>👥 የሰዎች አካውንቶች (Email እና Password):</label><div class="ab"><div id="al"></div><div class="at"><button type="button" class="btn bb" style="padding:8px;font-size:12.5px" onclick="ar()">➕ ሌላ ሰው ጨምር</button><button type="button" class="btn bp" style="padding:8px;font-size:12.5px" onclick="tb()">📋 በብዛት ለጥፍ (Bulk)</button></div><div id="bp"><textarea id="bt" rows="3" placeholder="user1@gmail.com,pass123&#10;user2@gmail.com,pass456"></textarea><button type="button" class="btn bb" style="width:100%;margin-top:6px;padding:8px" onclick="ab()">✅ ጨምር</button></div></div><label>⚡ በአንድ ጊዜ የሚሰሩ ሰዎች:</label><select id="concurrency"><option value="1">1 ሰው</option><option value="2">2 ሰዎች</option><option value="3">3 ሰዎች</option><option value="4" selected>4 ሰዎች (ምርጥ • 5x ፈጣን)</option><option value="5">5 ሰዎች (ከፍተኛ ፍጥነት)</option></select><label>የኮርስ ሊንኮች (ባዶ ተወው ራሱ ያገኛል):</label><textarea id="courses" rows="2" placeholder="ባዶ ተወው"></textarea><label>API Keys (Cerebras / Groq / OpenRouter / Gemini):</label><textarea id="keys" rows="3" placeholder="csk-... / gsk_... / sk-or-... / AIza..."></textarea><label class="ck"><input id="autodl" type="checkbox" checked><span>⬇️ እያንዳንዱ ኮርስ ሲያልቅ ሰርተፍኬቱን በራሱ አውርድ (Auto-Download)</span></label><div class="rw" style="margin-top:12px"><button id="bs" class="btn bg" onclick="go()">▶️ ሁሉንም ጀምር</button><button id="brt" class="btn bo" style="display:none" onclick="rty()">🔁 ያልተሳኩትን ድገም</button><button class="btn br" onclick="stp()">⏹️ አቁም</button></div><button class="btn b0" onclick="rst()">🔄 አዲስ ዙር (አካውንቶችና ሰርተፍኬቶችን አጽዳ — API Keys እና መልሶች ይቆያሉ)</button><div id="ub"><h3 style="margin:0 0 7px;font-size:13.5px;color:#1e40af">📊 የእያንዳንዱ ሰው Live ሁኔታ</h3><div id="ul"></div></div><div id="cbx"><div class="ch"><h3 style="margin:0;font-size:14px;color:#92400e">🎓 የተገኙ ሰርተፍኬቶች (<span id="pc2">0</span>)</h3><a class="bz" href="/download_all_zip">📦 ሁሉንም በZIP አውርድ</a></div><div id="cl"></div></div><div id="lg"></div></div><script>const adS=new Set(JSON.parse(localStorage.getItem('dlbot_autodl_ids')||'[]')),$=i=>document.getElementById(i);function svA(){const r=[];document.querySelectorAll('.ar').forEach(x=>r.push({email:x.querySelector('.ae').value,password:x.querySelector('.ap').value}));localStorage.setItem('dlbot_accounts_v5',JSON.stringify(r));}function ar(e='',p=''){const d=document.createElement('div');d.className='ar';d.innerHTML='<input type=text class=ae autocomplete=off placeholder=Email><input type=password class=ap autocomplete=new-password placeholder=Password><button type=button class=ad>✕</button>';d.querySelector('.ae').value=e;d.querySelector('.ap').value=p;d.querySelectorAll('input').forEach(i=>i.oninput=svA);d.querySelector('.ad').onclick=()=>{d.remove();if(!document.querySelector('.ar'))ar();svA();};$('al').appendChild(d);svA();}function tb(){$('bp').style.display=$('bp').style.display==='block'?'none':'block';}function ab(){const w=$('bt').value.trim();if(!w)return;const x=document.querySelectorAll('.ar');if(x.length===1&&!x[0].querySelector('.ae').value.trim())x[0].remove();w.split(/\\r?\\n/).forEach(l=>{const p=l.trim().split(/[,:|;\\t]+/);if(p.length>=2&&p[0].trim())ar(p[0].trim(),p.slice(1).join(',').trim());});$('bt').value='';tb();}async function imp(i){if(!i.files||!i.files[0])return;const r=await fetch('/import_cache',{method:'POST',headers:{'Content-Type':'application/json'},body:await i.files[0].text()});alert((await r.json()).message);i.value='';pl();}(function(){let a=[];try{a=JSON.parse(localStorage.getItem('dlbot_accounts_v5')||'[]');}catch(e){}if(a.length)a.forEach(x=>ar(x.email||'',x.password||''));else ar(localStorage.getItem('dlbot_email')||'',localStorage.getItem('dlbot_password')||'');['courses','keys','concurrency'].forEach(k=>{const v=localStorage.getItem('dlbot_'+k);if(v!==null)$(k).value=v;$(k).oninput=$(k).onchange=e=>localStorage.setItem('dlbot_'+k,e.target.value);});const ad=localStorage.getItem('dlbot_autodl');if(ad!==null)$('autodl').checked=(ad==='1');$('autodl').onchange=e=>localStorage.setItem('dlbot_autodl',e.target.checked?'1':'0');})();async function tc(){alert((await(await fetch('/test')).json()).message);pl();}function getAccs(){const a=[];document.querySelectorAll('.ar').forEach(x=>{const e=x.querySelector('.ae').value.trim(),p=x.querySelector('.ap').value.trim();if(e&&p)a.push({email:e,password:p});});return a;}async function go(){const accounts=getAccs();if(!accounts.length)return alert('ቢያንስ 1 ሰው Email/Password ሙላ!');const r=await fetch('/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({accounts,concurrency:+$('concurrency').value||4,courses:$('courses').value.trim(),api_keys:$('keys').value.trim()})});const d=await r.json();if(!d.ok)alert(d.message);pl();}async function rty(){const accounts=getAccs();const r=await fetch('/retry_failed',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({accounts,concurrency:+$('concurrency').value||4,courses:$('courses').value.trim(),api_keys:$('keys').value.trim()})});const d=await r.json();if(!d.ok)alert(d.message);pl();}async function stp(){await fetch('/stop',{method:'POST'});pl();}async function rst(){await fetch('/reset',{method:'POST'});$('al').innerHTML='';ar();adS.clear();localStorage.setItem('dlbot_autodl_ids','[]');$('ub').style.display=$('cbx').style.display='none';pl();}let lU='',lC='',lL='',bz=0;async function pl(){if(bz)return;bz=1;try{const d=await(await fetch('/status')).json();$('cc').textContent=d.cache_count||0;$('uc').textContent=(d.users||[]).length;$('pc').textContent=$('pc2').textContent=(d.certs||[]).length;$('tm').textContent=(d.elapsed||0)+'s';const b=$('rb'),hasErr=(d.users||[]).some(u=>u.status==='error');$('brt').style.display=(!d.running&&hasErr)?'block':'none';if(d.running){const ac=d.users.filter(u=>u.status==='running').length,dn=d.users.filter(u=>u.status==='done').length;b.className='on';b.textContent=`🟢 እየሰራ ነው (${ac} በአንድ ጊዜ • ${dn}/${d.users.length} ተጠናቀዋል)`;$('bs').disabled=true;}else if(d.aborted_reason){b.className='er';b.textContent='🔴 ቆሟል: '+d.aborted_reason;$('bs').disabled=false;}else{b.className='';b.textContent='⚪ ዝግጁ ነው (v9 Ultra 5x Speed + High Accuracy)';$('bs').disabled=false;}const uj=JSON.stringify(d.users||[]);if(uj!==lU){lU=uj;$('ub').style.display=(d.users&&d.users.length)?'block':'none';const sm={queued:'⏳ ወረፋ',running:'⚡ እየሰራ',done:'✅ አለቀ',error:'❌ ስህተት'};$('ul').innerHTML=(d.users||[]).map(u=>`<div class=ui><div><b>${u.email}</b><div class=us>${u.error||u.step||''}</div><div class=ut>📖 ኖት: ${u.notes||'0/0'} • 📝 Quiz: ${u.quizzes||0} • 🎓 ${u.certs_count||0}</div></div><span class="tg ${u.status}">${sm[u.status]||u.status}</span></div>`).join('');}const lt=(d.logs||[]).join('\\n');if(lt!==lL){lL=lt;const bx=$('lg'),at=bx.scrollHeight-bx.scrollTop-bx.clientHeight<50;bx.textContent=lt;if(at)bx.scrollTop=bx.scrollHeight;}const cj=JSON.stringify(d.certs||[]);if(cj!==lC){lC=cj;$('cbx').style.display=(d.certs&&d.certs.length)?'block':'none';$('cl').innerHTML=(d.certs||[]).map(c=>`<div class=ci><b>${c.user}</b> — ${c.course}<div class=ca><a class=bb href="${c.view_url}" target=_blank>👁️ እይ</a><a class=bg href="${c.url}" download="${c.filename||'cert.pdf'}">⬇️ PDF አውርድ</a></div></div>`).join('');if($('autodl').checked)(d.certs||[]).forEach(c=>{if(c.is_pdf&&c.id&&!adS.has(c.id)){adS.add(c.id);localStorage.setItem('dlbot_autodl_ids',JSON.stringify([...adS]));const a=document.createElement('a');a.href=c.url;a.download=c.filename||'cert.pdf';document.body.appendChild(a);a.click();a.remove();}});}}catch(e){}finally{bz=0;}}setInterval(pl,1800);pl();</script></body></html>"""

def ctitle(el):
    if not el:
        return ""
    c = soup(str(el))
    for h in c.select(".accesshide,.sr-only"):
        h.decompose()
    return c.get_text(" ", strip=True)

def nmatch(qt, pr):
    a, b = norm(qt), norm(pr)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    na, nb = re.findall(r"\d+", a), re.findall(r"\d+", b)
    if na and nb and na != nb:
        return False
    if difflib.SequenceMatcher(None, a, b).ratio() >= 0.78:
        return True
    ta = set(re.findall(r"[a-z0-9]+", (qt or "").lower())) - {"quiz", "the", "and", "of"}
    tb = set(re.findall(r"[a-z0-9]+", (pr or "").lower())) - {"quiz", "the", "and", "of"}
    return bool(ta and tb and (ta.issubset(tb) or tb.issubset(ta)))

def is_ca(act, h, t, sec=""):
    if is_cu(h):
        return True
    cls = " ".join(act.get("class") or []).lower() if act else ""
    if any(k in cls for k in ("modtype_customcert", "modtype_certificate", "modtype_simplecertificate", "modtype_coursecertificate")):
        return True
    return bool("/mod/" in 
