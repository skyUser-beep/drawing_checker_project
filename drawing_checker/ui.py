"""Shared HTML components for the web app and reports."""
import html  # Escapes dynamic text before it is inserted into HTML.

CSS = """
:root{--bg:#f5f7fb;--card:#ffffff;--text:#1b2433;--muted:#667085;--line:#e4e8f0;--brand:#2457f5;--brand-2:#1b44c8;
--brand-soft:#e8eeff;--err:#d92d20;--err-bg:#fef3f2;--warn:#b54708;--warn-bg:#fffaeb;--info:#175cd3;--info-bg:#eff8ff;
--ok:#067647;--ok-bg:#ecfdf3;--shadow:0 1px 2px rgba(16,24,40,.06),0 6px 20px rgba(16,24,40,.06);--r:14px}
@media(prefers-color-scheme:dark){:root{--bg:#0e1320;--card:#161d2e;--text:#e8ecf4;--muted:#9aa4b8;--line:#27304a;
--brand:#6d8cff;--brand-2:#8aa3ff;--brand-soft:#1c2850;--err:#f97066;--err-bg:#3a1d1f;--warn:#fdb022;--warn-bg:#3a2e14;
--info:#84caff;--info-bg:#16283f;--ok:#47cd89;--ok-bg:#12302a;--shadow:none}}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--brand);text-decoration:none}a:hover{text-decoration:underline}
.topbar{position:sticky;top:0;z-index:20;background:color-mix(in srgb,var(--card) 88%,transparent);backdrop-filter:blur(10px);
border-bottom:1px solid var(--line)}
.topbar .in{max-width:1240px;margin:0 auto;padding:0 20px;height:58px;display:flex;align-items:center;gap:28px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:17px;color:var(--text)!important;text-decoration:none!important}
.brand svg{width:28px;height:28px}
.nav{display:flex;gap:4px}.nav a{padding:7px 14px;border-radius:9px;color:var(--muted);font-weight:500;text-decoration:none}
.nav a:hover{background:var(--brand-soft);color:var(--brand)}.nav a.on{background:var(--brand-soft);color:var(--brand)}
.wrap{max-width:1240px;margin:0 auto;padding:28px 20px 80px}
.narrow{max-width:860px}
h1{font-size:30px;line-height:1.2;margin:0 0 8px;letter-spacing:-.02em}h2{font-size:20px;margin:0 0 12px}h3{font-size:16px;margin:22px 0 10px}
.lead{color:var(--muted);font-size:16px;margin:0 0 24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);box-shadow:var(--shadow);padding:22px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;border:1px solid var(--line);background:var(--card);color:var(--text);
border-radius:10px;padding:9px 16px;font:inherit;font-weight:600;cursor:pointer;transition:.15s}
.btn:hover{border-color:var(--brand);color:var(--brand);text-decoration:none}
.btn.primary{background:var(--brand);border-color:var(--brand);color:#fff}.btn.primary:hover{background:var(--brand-2);color:#fff}
.btn.primary:disabled{opacity:.45;cursor:not-allowed}.btn.big{width:100%;padding:14px;font-size:16px;margin-top:18px}
.btn.sm{padding:5px 11px;font-size:13px;border-radius:8px}
input[type=text],input:not([type]),select{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);
color:var(--text);font:inherit}
input:focus,select:focus{outline:2px solid var(--brand);outline-offset:1px}
.vh{position:absolute;width:1px;height:1px;opacity:0;overflow:hidden}
/* dropzone */
.dropzone{display:block;border:2px dashed var(--line);border-radius:var(--r);padding:38px 20px;text-align:center;cursor:pointer;transition:.15s;
background:color-mix(in srgb,var(--brand-soft) 35%,var(--card))}
.dropzone:hover,.dropzone.drag{border-color:var(--brand);background:var(--brand-soft)}
.dz-icon{width:54px;height:54px;margin:0 auto 10px;color:var(--brand)}
.dz-title{font-size:18px;font-weight:600}.dz-title u{color:var(--brand)}.dz-sub{color:var(--muted);margin-top:4px;font-size:14px}
.chosen{display:inline-flex;align-items:center;gap:10px;margin-top:16px;padding:8px 14px;border-radius:999px;background:var(--ok-bg);color:var(--ok);font-weight:600}
/* category cards */
.cats{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px}
.cat{position:relative}.cat input{position:absolute;opacity:0}
.cat label{display:block;border:1.5px solid var(--line);border-radius:12px;padding:12px 14px;cursor:pointer;transition:.15s;height:100%}
.cat label b{display:block}.cat label span{color:var(--muted);font-size:13px}
.cat label:hover{border-color:var(--brand)}
.cat input:checked+label{border-color:var(--brand);background:var(--brand-soft);box-shadow:0 0 0 3px color-mix(in srgb,var(--brand) 18%,transparent)}
.switch-row{display:flex;align-items:center;gap:12px;margin-top:18px;cursor:pointer}
.switch-row input{width:42px;height:24px;appearance:none;background:var(--line);border-radius:999px;position:relative;cursor:pointer;transition:.2s;flex:none}
.switch-row input::after{content:"";position:absolute;top:3px;left:3px;width:18px;height:18px;border-radius:50%;background:#fff;transition:.2s}
.switch-row input:checked{background:var(--brand)}.switch-row input:checked::after{left:21px}
.switch-row small{display:block;color:var(--muted)}
.grid3{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px;margin-top:26px}
.feat{padding:18px}.feat .ic{font-size:22px}.feat b{display:block;margin:6px 0 2px}.feat span{color:var(--muted);font-size:14px}
/* pills & badges */
.pill{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:700;letter-spacing:.02em;
background:var(--brand-soft);color:var(--brand)}
.pill.err{background:var(--err-bg);color:var(--err)}.pill.warn{background:var(--warn-bg);color:var(--warn)}
.pill.info{background:var(--info-bg);color:var(--info)}.pill.ok{background:var(--ok-bg);color:var(--ok)}.pill.gray{background:var(--line);color:var(--muted)}
/* tables */
table{width:100%;border-collapse:collapse}th{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);text-align:left;padding:10px 12px;border-bottom:1px solid var(--line)}
td{padding:12px;border-bottom:1px solid var(--line)}tr:last-child td{border-bottom:0}tbody tr:hover{background:var(--brand-soft)}
.empty{text-align:center;color:var(--muted);padding:34px 10px}
.scroll-x{overflow-x:auto}
/* run page */
.runhead{display:flex;flex-wrap:wrap;align-items:center;gap:12px;margin-bottom:18px}
.runhead h1{font-size:24px;margin:0;word-break:break-all}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:18px}
.stat{padding:16px 18px;border-radius:var(--r);border:1px solid var(--line);background:var(--card)}
.stat .n{font-size:30px;font-weight:700;line-height:1}.stat .l{color:var(--muted);font-size:13px;margin-top:4px}
.stat.err .n{color:var(--err)}.stat.warn .n{color:var(--warn)}.stat.info .n{color:var(--info)}
.progress{height:8px;border-radius:99px;background:var(--line);overflow:hidden;margin-top:10px}.progress i{display:block;height:100%;background:var(--ok);transition:.3s}
.layout{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:18px;align-items:start}
@media(max-width:980px){.layout{grid-template-columns:1fr}}
.sticky{position:sticky;top:74px}
.pv-bar{display:flex;align-items:center;gap:8px;margin-bottom:10px}.pv-bar h2{margin:0;flex:1}
.vp{overflow:auto;max-height:72vh;background:#fff;border:1px solid var(--line);border-radius:12px}
.vp-inner{width:100%}.vp svg,.vp img{display:block;width:100%;height:auto}
.drawing-overlay{position:relative;display:block;width:100%}.drawing-overlay img{display:block;width:100%;height:auto}
.drawing-overlay svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.vp-inner.fit .drawing-overlay{width:100%}.vp-inner.fit .drawing-overlay img{width:100%;max-height:none}
.vp-inner.fit .drawing-overlay svg{width:100%;height:100%;max-height:none;margin:0}
.vp-inner.fit svg,.vp-inner.fit img{width:auto;max-width:100%;max-height:66vh;margin:0 auto}
.mk{cursor:pointer;transition:opacity .15s}.has-hl .mk:not(.hl){opacity:.18!important}.mk.hl circle{stroke-width:2.2!important}
.tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.tab{border:1px solid var(--line);background:var(--card);color:var(--muted);padding:6px 13px;border-radius:999px;font:inherit;font-size:13px;font-weight:600;cursor:pointer}
.tab.on{background:var(--brand);border-color:var(--brand);color:#fff}
.fnd{border:1px solid var(--line);border-left:5px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:12px;background:var(--card);transition:.15s}
.fnd[data-sev=ERROR]{border-left-color:var(--err)}.fnd[data-sev=WARNING]{border-left-color:var(--warn)}.fnd[data-sev=SUGGESTION]{border-left-color:var(--info)}
.fnd.sel{box-shadow:0 0 0 3px color-mix(in srgb,var(--brand) 25%,transparent);border-color:var(--brand)}
.fnd[data-status=accepted],.fnd[data-status=corrected],.fnd[data-status=not_applicable],.fnd[data-status=rejected]{opacity:.62}
.fnd header{display:flex;flex-wrap:wrap;align-items:center;gap:8px;cursor:pointer}.fnd h4{margin:0;font-size:15px;flex:1;min-width:160px}
.fnd p{margin:8px 0 0}.ev{margin-top:6px;font-size:13px;color:var(--muted);font-family:ui-monospace,Consolas,monospace}
.seg{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}
.seg button{border:1px solid var(--line);background:var(--card);color:var(--text);border-radius:8px;padding:5px 11px;font:inherit;font-size:13px;cursor:pointer}
.seg button:hover{border-color:var(--brand);color:var(--brand)}.fnd[data-status=open] .seg .ro{display:none}.seg button.on{background:var(--brand);border-color:var(--brand);color:#fff}
.kv{display:grid;grid-template-columns:130px 1fr;gap:6px 14px;margin:0}.kv dt{color:var(--muted)}.kv dd{margin:0;font-weight:600;word-break:break-word}
.signbox{margin-top:16px}.signbox .row{display:flex;gap:10px;flex-wrap:wrap}.signbox input{flex:1;min-width:180px}
.banner{padding:14px 16px;border-radius:12px;font-weight:600;margin-top:16px}.banner.ok{background:var(--ok-bg);color:var(--ok)}
.banner.warn{background:var(--warn-bg);color:var(--warn)}.hint{color:var(--muted);font-size:13px;margin-top:8px}
/* overlay + toast */
.busy{position:fixed;inset:0;background:rgba(10,15,30,.55);backdrop-filter:blur(3px);display:none;align-items:center;justify-content:center;z-index:50}
.busy.on{display:flex}.busy .box{background:var(--card);padding:28px 34px;border-radius:16px;text-align:center;max-width:360px}
.spin{width:40px;height:40px;border:4px solid var(--line);border-top-color:var(--brand);border-radius:50%;margin:0 auto 14px;animation:sp .8s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%) translateY(30px);background:#1b2433;color:#fff;padding:11px 18px;border-radius:12px;
opacity:0;transition:.25s;z-index:60;font-weight:600;max-width:90vw}.toast.on{opacity:1;transform:translateX(-50%)}.toast.err{background:var(--err)}
.errbox{max-width:620px;margin:60px auto;text-align:center}.errbox .big{font-size:46px}
@media(max-width:640px){.brand .bt{display:none}.topbar .in{gap:12px}.stats{grid-template-columns:1fr 1fr}.wrap{padding:20px 14px 60px}h1{font-size:24px}.nav a{padding:6px 10px}}

/* Collapsible OCR text panel */
.ocr-raw{
    margin:14px 0;
    padding:12px 14px;
    border:1px solid var(--line);
    border-radius:10px;
    background:var(--bg);
}
.ocr-raw summary{
    cursor:pointer;
    font-weight:600;
    color:var(--brand);
    line-height:1.5;
}
.ocr-raw summary:hover{
    text-decoration:underline;
}
.ocr-raw ul{
    max-height:280px;
    overflow:auto;
    margin:12px 0 0;
    padding-left:22px;
}
.ocr-raw li{
    padding:3px 0;
    overflow-wrap:anywhere;
}


/* AI dimension candidate review group */
.dimension-review-group{
    margin:16px 0;
    padding:14px;
    border:1px solid var(--line);
    border-radius:12px;
    background:var(--bg);
}
.dimension-review-group>h3{
    margin:0 0 6px;
    font-size:16px;
}
.dimension-review-group>.hint{
    margin:0 0 12px;
    line-height:1.5;
}
.dimension-review-group>.fnd{
    margin:10px 0;
    background:var(--card);
}
.dimension-review-group>.fnd:last-child{
    margin-bottom:0;
}

@media print{.topbar,.seg,.tabs,.signbox,.pv-bar .btn{display:none!important}.layout{grid-template-columns:1fr}.sticky{position:static}.vp{max-height:none}}
"""

LOGO = ('<svg viewBox="0 0 32 32" fill="none"><rect width="32" height="32" rx="8" fill="#2457f5"/>'
        '<path d="M8 22V10h9a4 4 0 010 8h-5" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>'
        '<circle cx="22.5" cy="22.5" r="3" stroke="#fff" stroke-width="2"/></svg>')
FAVICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' "
           "fill='%232457f5'/%3E%3Cpath d='M8 22V10h9a4 4 0 010 8h-5' stroke='white' stroke-width='2.4' fill='none'/%3E%3C/svg%3E")

TOAST_JS = """
function toast(m,t){let e=document.getElementById('toast');if(!e){e=document.createElement('div');e.id='toast';e.className='toast';document.body.appendChild(e)}
e.textContent=m;e.className='toast on'+(t==='err'?' err':'');clearTimeout(window._tt);window._tt=setTimeout(()=>e.className='toast',3200)}
"""

NAV = [("/", "Verify", "verify"), ("/runs", "Runs", "runs"), ("/history", "Approved drawings", "history")]


def esc(s):
    """Escape dynamic text so drawing names and findings render as plain text."""
    return html.escape(str(s))

def shell(title, body, active="", nav=True, script="", wide=False):
    """Wrap page content in the shared HTML shell."""
    links = "".join(
        f"<a href='{h}' class='{'on' if k == active else ''}'>{t}</a>"
        for h, t, k in NAV
    )

    logout_button = """
    <form action="/logout" method="post" style="display:inline;margin-left:auto">
        <button class="btn sm" type="submit">Logout</button>
    </form>
    """

    bar = (
        f"<div class='topbar'><div class='in'>"
        f"<a class='brand' href='/'>{LOGO}<span class='bt'>Drawing Checker</span></a>"
        f"<nav class='nav'>{links}</nav>"
        f"{logout_button}"
        f"</div></div>"
    ) if nav else (
        f"<div class='topbar'><div class='in'>"
        f"<span class='brand'>{LOGO}<span class='bt'>Drawing Checker</span></span>"
        f"</div></div>"
    )

    return (
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{esc(title)}</title><link rel='icon' href=\"{FAVICON}\">"
        f"<style>{CSS}</style></head><body>{bar}"
        f"<main class='wrap'>{body}</main>"
        f"<script>{TOAST_JS}{script}</script></body></html>"
    )