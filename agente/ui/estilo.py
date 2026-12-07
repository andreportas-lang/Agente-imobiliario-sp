"""CSS da interface."""



CSS = """<style>
:root{--acc:#6366f1;--acc2:#0ea5e9;--line:rgba(128,128,128,.25);--soft:rgba(128,128,128,.07)}
.block-container{padding-top:2.2rem;max-width:1400px}
.hero{display:flex;align-items:center;gap:.9rem;margin:0 0 .8rem 0}
.hero .logo{font-size:1.6rem;width:3rem;height:3rem;display:grid;place-items:center;border-radius:14px;
 background:linear-gradient(135deg,var(--acc),var(--acc2));box-shadow:0 6px 18px rgba(99,102,241,.35)}
.hero h1{font-size:1.65rem;margin:0;padding:0;font-weight:700;letter-spacing:-.02em;line-height:1.2}
.hero p{margin:.1rem 0 0 0;opacity:.65;font-size:.9rem}
.card{border:1px solid var(--line);border-radius:16px;padding:1rem 1.1rem;margin:.2rem 0 .9rem 0;background:var(--soft);
 transition:box-shadow .2s,transform .2s}
.card:hover{box-shadow:0 8px 24px rgba(0,0,0,.14);transform:translateY(-1px)}
.card-top{display:flex;align-items:center;gap:.6rem}
.card h4{margin:0;font-size:1rem;line-height:1.3;font-weight:600;padding:0;flex:1;min-width:0}
.rank{width:1.7rem;height:1.7rem;border-radius:50%;display:grid;place-items:center;font-weight:700;font-size:.85rem;
 color:#fff;background:linear-gradient(135deg,var(--acc),var(--acc2));flex:none}
.pill{font-size:.7rem;padding:.15rem .55rem;border-radius:999px;border:1px solid var(--line);opacity:.85;white-space:nowrap;flex:none}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:.5rem;margin:.8rem 0}
.stat{border:1px solid var(--line);border-radius:12px;padding:.5rem .65rem;background:rgba(128,128,128,.05);min-width:0}
.stat .lbl{font-size:.66rem;text-transform:uppercase;letter-spacing:.07em;opacity:.6}
.stat .val{font-size:1.08rem;font-weight:700;line-height:1.35;overflow-wrap:anywhere}
.val small{font-size:.62em;font-weight:600;opacity:.75;margin-left:.1rem}
.muted{font-weight:500;opacity:.55;font-size:.82rem}
.score{font-size:.75rem;opacity:.75}
.tags{margin:.3rem 0}
.bar{height:6px;border-radius:99px;background:var(--line);overflow:hidden;margin:.25rem 0 .1rem}
.bar>i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--acc),var(--acc2))}
.why{font-size:.9rem;margin:.6rem 0 .3rem 0;line-height:1.45}
.warn{font-size:.82rem;margin:.4rem 0;padding:.45rem .65rem;border-radius:10px;background:rgba(245,158,11,.14);
 border:1px solid rgba(245,158,11,.4)}
.alert{font-size:.8rem;opacity:.8;margin:.2rem 0}
.cta{display:block;text-align:center;margin-top:.8rem;padding:.55rem;border-radius:10px;text-decoration:none!important;
 font-weight:600;color:#fff!important;background:linear-gradient(135deg,var(--acc),var(--acc2));transition:filter .2s}
.cta:hover{filter:brightness(1.1)}
.empty{border:1.5px dashed var(--line);border-radius:16px;padding:2.2rem 1rem;text-align:center;opacity:.7}
[data-testid="stChatMessage"]{border-radius:14px}
button[role="tab"]{font-weight:600}
[data-testid="stSidebar"] h2{font-size:1.1rem}
</style>"""
