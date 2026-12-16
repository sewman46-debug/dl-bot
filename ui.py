HTML = r"""<!DOCTYPE html>
<html lang="am">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TurboJet v9 Ultra</title>
<style>
*{box-sizing:border-box}
body{font-family:system-ui,sans-serif;background:#f0f4f8;margin:0;padding:12px;color:#1e293b}
.card{max-width:580px;margin:auto;background:#fff;padding:16px;border-radius:16px;box-shadow:0 4px 20px rgba(0,0,0,.08)}
h2{margin:0 0 8px;color:#0f62fe;font-size:17.5px;display:flex;align-items:center;justify-content:space-between}
.bdg{background:#dbeafe;color:#1e40af;font-size:11px;padding:3px 8px;border-radius:99px}
#rb{padding:9px 12px;border-radius:8px;font-size:12.5px;font-weight:700;margin-bottom:8px;background:#e8f0fe;color:#174ea6}
#rb.on{background:#e6f4ea;color:#137333;border:1px solid #34a853}
#rb.er{background:#fce8e6;color:#c5221f;border:1px solid #d93025}
.nl{padding:7px 10px;border-radius:7px;font-size:12px;font-weight:700;background:#ecfdf5;color:#065f46;border:1px solid #a7f3d0;margin-bottom:8px}
.mt{display:flex;justify-content:space-between;font-size:11.5px;color:#334155;background:#f8fafc;padding:8px 10px;border-radius:8px;margin-bottom:8px;border:1px solid #e2e8f0}
.cb,.rw,.at,.ca{display:flex;gap:6px}
.cb{margin-bottom:8px}
.cb a,.cb label{flex:1;text-align:center;padding:7px;border-radius:7px;font-size:11.5px;font-weight:700;cursor:pointer;text-decoration:none;color:#fff;margin:0}
label{display:block;font-size:13px;margin-top:10px;font-weight:700}
input[type=text],input[type=password],textarea,select{width:100%;padding:9px;margin-top:4px;border:1px solid #cbd5e1;border-radius:8px;font-size:13.5px;background:#fff}
.ab{margin-top:6px;border:1px solid #e2e8f0;border-radius:10px;padding:8px;background:#f8fafc}
.ar{display:flex;gap:6px;margin-bottom:6px}
.ar input{margin:0;padding:8px;font-size:13px}
.ae{flex:1.3}.ap{flex:1}
.ad{width:34px;height:34px;background:#fee2e2;color:#b91c1c;border:1px solid #fecaca;border-radius:7px;font-weight:700;cursor:pointer}
.btn{flex:1;padding:10px;border:none;border-radius:8px;font-weight:700;font-size:13px;color:#fff;cursor:pointer}
.btn:disabled{opacity:.5}
.bb{background:#0f62fe}.bp{background:#6366f1}.bg{background:#16a34a}.br{background:#dc2626}.bo{background:#d97706}
.b0{background:#475569;width:100%;margin-top:8px;font-size:12.5px}
.ck{display:flex;align-items:center;gap:8px;margin-top:9px;font-size:12.5px;font-weight:400}
.ck input{width:auto;margin:0}
#bp,#ub,#cbx{display:none;margin-top:10px;padding:10px;border-radius:10px}
#bp{background:#eef2ff;border:1px solid #c7d2fe}
#ub{background:#eff6ff;border:1px solid #93c5fd}
#cbx{background:#fef3c7;border:1px solid #f59e0b}
.ui{background:#fff;padding:8px;border-radius:7px;margin-bottom:6px;border:1px solid #dbeafe;font-size:12px;display:flex;justify-content:space-between;align-items:center;gap:6px}
.us{color:#1d4ed8;font-size:11.5px;margin-top:2px}
.ut{color:#475569;font-size:11px;margin-top:2px}
.tg{white-space:nowrap;font-weight:700;font-size:11px;padding:3px 8px;border-radius:99px;background:#e5e7eb}
.tg.running{background:#dcfce7;color:#166534}.tg.done{background:#dbeafe;color:#1e40af}.tg.error{background:#fee2e2;color:#991b1b}
.ch{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:6px}
.bz{padding:6px 10px;background:#b45309;color:#fff;text-decoration:none;border-radius:6px;font-size:12px;font-weight:700}
.ci{background:#fff;padding:9px;border-radius:8px;margin-bottom:7px;border:1px solid #fde68a;font-size:12.5px}
.ca{margin-top:6px}
.ca a{flex:1;text-align:center;padding:7px;color:#fff;text-decoration:none;border-radius:6px;font-weight:700;font-size:12px}
#lg{margin-top:12px;background:#0f172a;color:#4ade80;padding:10px;border-radius:8px;font-family:monospace;font-size:11.5px;height:250px;overflow-y:auto;white-space:pre-wrap;word-break:break-word}
</style>
</head>
<body>
<div class="card">
<h2><span>🚀 TurboJet v9 Ultra</span><span class="bdg">5x Speed • JSON AI</span></h2>
<div id="rb">⚪ ዝግጁ ነው (5x Parallel + Strict JSON AI + 100% ኖት)</div>
<div class="nl">📖 ሁሉም ኖቶች በግዴታ 100% ይታያሉ — አንድም ኖት ሳይታይ አይዘለልም!</div>
<div class="mt"><span>🧠 መልሶች: <b id="cc">0</b></span><span>👥 ሰዎች: <b id="uc">0</b></span><span>🎓 PDF: <b id="pc">0</b></span><span>⏱️ ጊዜ: <b id="tm">0s</b></span></div>
<div class="cb"><a style="background:#0f766e" href="/export_cache" download="dl_bot_answers.json">💾 መልሶችን አስቀምጥ</a><label style="background:#475569">📂 መልሶችን ጫን<input type="file" accept=".json" style="display:none" onchange="imp(this)"></label></div>
<button class="btn bb" style="width:100%;margin-bottom:6px" onclick="tc()">🔍 ግንኙነት ፈትሽ (Test Connection)</button>
<label>👥 የሰዎች አካውንቶች (Email እና Password):</label>
<div class="ab"><div id="al"></div><div class="at"><button type="button" class="btn bb" style="padding:8px;font-size:12.5px" onclick="ar()">➕ ሌላ ሰው ጨምር</button><button type="button" class="btn bp" style="padding:8px;font-size:12.5px" onclick="tb()">📋 በብዛት ለጥፍ (Bulk)</button></div>
<div id="bp"><textarea id="bt" rows="3" placeholder="user1@gmail.com,pass123&#10;user2@gmail.com,pass456"></textarea><button type="button" class="btn bb" style="width:100%;margin-top:6px;padding:8px" onclick="ab()">✅ ጨምር</button></div></div>
<label>⚡ በአንድ ጊዜ የሚሰሩ ሰዎች:</label>
<select id="concurrency"><option value="1">1 ሰው</option><option value="2">2 ሰዎች</option><option value="3">3 ሰዎች</option><option value="4" selected>4 ሰዎች (ምርጥ • 5x ፈጣን)</option><option value="5">5 ሰዎች (ከፍተኛ ፍጥነት)</option></select>
<label>የኮርስ ሊንኮች (ባዶ ተወው ራሱ ያገኛል):</label>
<textarea id="courses" rows="2" placeholder="ባዶ ተወው"></textarea>
<label>API Keys (Cerebras / Groq / OpenRouter / Gemini):</label>
<textarea id="keys" rows="3" placeholder="csk-... / gsk_... / sk-or-... / AIza..."></textarea>
<label class="ck"><input id="autodl" type="checkbox" checked><span>⬇️ እያንዳንዱ ኮርስ ሲያልቅ ሰርተፍኬቱን በራሱ አውርድ (Auto-Download)</span></label>
<div class="rw" style="margin-top:12px"><button id="bs" class="btn bg" onclick="go()">▶️ ሁሉንም ጀምር</button><button id="brt" class="btn bo" style="display:none" onclick="rty()">🔁 ያልተሳኩትን ድገም</button><button class="btn br" onclick="stp()">⏹️ አቁም</button></div>
<button class="btn b0" onclick="rst()">🔄 አዲስ ዙር (አካውንቶችና ሰርተፍኬቶችን አጽዳ — API Keys እና መልሶች ይቆያሉ)</button>
<div id="ub"><h3 style="margin:0 0 7px;font-size:13.5px;color:#1e40af">📊 የእያንዳንዱ ሰው Live ሁኔታ</h3><div id="ul"></div></div>
<div id="cbx"><div class="ch"><h3 style="margin:0;font-size:14px;color:#92400e">🎓 የተገኙ ሰርተፍኬቶች (<span id="pc2">0</span>)</h3><a class="bz" href="/download_all_zip">📦 ሁሉንም በZIP አውርድ</a></div><div id="cl"></div></div>
<div id="lg"></div>
</div>
<script>
const adS=new Set(JSON.parse(localStorage.getItem('dlbot_autodl_ids')||'[]')),$=i=>document.getElementById(i);
function svA(){const r=[];document.querySelectorAll('.ar').forEach(x=>r.push({email:x.querySelector('.ae').value,password:x.querySelector('.ap').value}));localStorage.setItem('dlbot_accounts_v5',JSON.stringify(r));}
function ar(e='',p=''){const d=document.createElement('div');d.className='ar';d.innerHTML='<input type=text class=ae autocomplete=off placeholder=Email><input type=password class=ap autocomplete=new-password placeholder=Password><button type=button class=ad>✕</button>';d.querySelector('.ae').value=e;d.querySelector('.ap').value=p;d.querySelectorAll('input').forEach(i=>i.oninput=svA);d.querySelector('.ad').onclick=()=>{d.remove();if(!document.querySelector('.ar'))ar();svA();};$('al').appendChild(d);svA();}
function tb(){$('bp').style.display=$('bp').style.display==='block'?'none':'block';}
function ab(){const w=$('bt').value.trim();if(!w)return;const x=document.querySelectorAll('.ar');if(x.length===1&&!x[0].querySelector('.ae').value.trim())x[0].remove();w.split(/\r?\n/).forEach(l=>{const p=l.trim().split(/[,:|;\t]+/);if(p.length>=2&&p[0].trim())ar(p[0].trim(),p.slice(1).join(',').trim());});$('bt').value='';tb();}
async function imp(i){if(!i.files||!i.files[0])return;const r=await fetch('/import_cache',{method:'POST',headers:{'Content-Type':'application/json'},body:await i.files[0].text()});alert((await r.json()).message);i.value='';pl();}
(function(){let a=[];try{a=JSON.parse(localStorage.getItem('dlbot_accounts_v5')||'[]');}catch(e){}if(a.length)a.forEach(x=>ar(x.email||'',x.password||''));else ar(localStorage.getItem('dlbot_email')||'',localStorage.getItem('dlbot_password')||'');['courses','keys','concurrency'].forEach(k=>{const v=localStorage.getItem('dlbot_'+k);if(v!==null)$(k).value=v;$(k).oninput=$(k).onchange=e=>localStorage.setItem('dlbot_'+k,e.target.value);});const ad=localStorage.getItem('dlbot_autodl');if(ad!==null)$('autodl').checked=(ad==='1');$('autodl').onchange=e=>localStorage.setItem('dlbot_autodl',e.target.checked?'1':'0');})();
async function tc(){alert((await(await fetch('/test')).json()).message);pl();}
function getAccs(){const a=[];document.querySelectorAll('.ar').forEach(x=>{const e=x.querySelector('.ae').value.trim(),p=x.querySelector('.ap').value.trim();if(e&&p)a.push({email:e,password:p});});return a;}
async function go(){const accounts=getAccs();if(!accounts.length)return alert('ቢያንስ 1 ሰው Email/Password ሙላ!');const r=await fetch('/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({accounts,concurrency:+$('concurrency').value||4,courses:$('courses').value.trim(),api_keys:$('keys').value.trim()})});const d=await r.json();if(!d.ok)alert(d.message);pl();}
async function rty(){const accounts=getAccs();const r=await fetch('/retry_failed',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({accounts,concurrency:+$('concurrency').value||4,courses:$('courses').value.trim(),api_keys:$('keys').value.trim()})});const d=await r.json();if(!d.ok)alert(d.message);pl();}
async function stp(){await fetch('/stop',{method:'POST'});pl();}
async function rst(){await fetch('/reset',{method:'POST'});$('al').innerHTML='';ar();adS.clear();localStorage.setItem('dlbot_autodl_ids','[]');$('ub').style.display=$('cbx').style.display='none';pl();}
let lU='',lC='',lL='',bz=0;
async function pl(){if(bz)return;bz=1;try{const d=await(await fetch('/status')).json();$('cc').textContent=d.cache_count||0;$('uc').textContent=(d.users||[]).length;$('pc').textContent=$('pc2').textContent=(d.certs||[]).length;$('tm').textContent=(d.elapsed||0)+'s';const b=$('rb'),hasErr=(d.users||[]).some(u=>u.status==='error');$('brt').style.display=(!d.running&&hasErr)?'block':'none';if(d.running){const ac=d.users.filter(u=>u.status==='running').length,dn=d.users.filter(u=>u.status==='done').length;b.className='on';b.textContent=`🟢 እየሰራ ነው (${ac} በአንድ ጊዜ • ${dn}/${d.users.length} ተጠናቀዋል)`;$('bs').disabled=true;}else if(d.aborted_reason){b.className='er';b.textContent='🔴 ቆሟል: '+d.aborted_reason;$('bs').disabled=false;}else{b.className='';b.textContent='⚪ ዝግጁ ነው (v9 Ultra 5x Speed + High Accuracy)';$('bs').disabled=false;}const uj=JSON.stringify(d.users||[]);if(uj!==lU){lU=uj;$('ub').style.display=(d.users&&d.users.length)?'block':'none';const sm={queued:'⏳ ወረፋ',running:'⚡ እየሰራ',done:'✅ አለቀ',error:'❌ ስህተት'};$('ul').innerHTML=(d.users||[]).map(u=>`<div class=ui><div><b>${u.email}</b><div class=us>${u.error||u.step||''}</div><div class=ut>📖 ኖት: ${u.notes||'0/0'} • 📝 Quiz: ${u.quizzes||0} • 🎓 ${u.certs_count||0}</div></div><span class="tg ${u.status}">${sm[u.status]||u.status}</span></div>`).join('');}const lt=(d.logs||[]).join('\n');if(lt!==lL){lL=lt;const bx=$('lg'),at=bx.scrollHeight-bx.scrollTop-bx.clientHeight<50;bx.textContent=lt;if(at)bx.scrollTop=bx.scrollHeight;}const cj=JSON.stringify(d.certs||[]);if(cj!==lC){lC=cj;$('cbx').style.display=(d.certs&&d.certs.length)?'block':'none';$('cl').innerHTML=(d.certs||[]).map(c=>`<div class=ci><b>${c.user}</b> — ${c.course}<div class=ca><a class=bb href="${c.view_url}" target=_blank>👁️ እይ</a><a class=bg href="${c.url}" download="${c.filename||'cert.pdf'}">⬇️ PDF አውርድ</a></div></div>`).join('');if($('autodl').checked)(d.certs||[]).forEach(c=>{if(c.is_pdf&&c.id&&!adS.has(c.id)){adS.add(c.id);localStorage.setItem('dlbot_autodl_ids',JSON.stringify([...adS]));const a=document.createElement('a');a.href=c.url;a.download=c.filename||'cert.pdf';document.body.appendChild(a);a.click();a.remove();}});}}catch(e){}finally{bz=0;}}
setInterval(pl,1800);pl();
</script>
</body>
</html>"""
