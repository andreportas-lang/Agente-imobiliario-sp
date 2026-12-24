"""CSS da interface. As cores e a fonte base ficam em .streamlit/config.toml."""

CSS = """<style>
:root{--acc:#0F5450;--ink:#17211F;--mut:#55625F;--line:#DCE3E1;--soft:#E8F1EF;--foto:#D5DFDC}
.block-container{padding:5.25rem 1.5rem 3rem;max-width:1400px}
h1,h2,h3{letter-spacing:-.02em}
.block-container h1{font-size:1.75rem;line-height:1.2;padding:0 0 .6rem}
.block-container h2{font-size:1.25rem;padding:.75rem 0 .5rem}
[data-testid="stHeader"]{background:#fff;border-bottom:1px solid var(--line)}
[data-testid="stMarkdownContainer"]:has(>:is(.foto,.criterios,.stats,.vazio),.logo-inicio,.logo-acesso){margin-bottom:0}
[data-baseweb="input"],[data-baseweb="input"] *,[data-baseweb="base-input"],[data-baseweb="select"]>div,
[data-testid="stNumberInputContainer"],[data-testid="stNumberInputContainer"] button,
[data-testid="stChatInput"]>div,[data-testid="stTextInputRootElement"],[data-testid="stSelectbox"] :is([role="group"],[data-baseweb]),
[data-testid="stSelectbox"]>div:last-child>div{background-color:#fff}
[data-testid="stBaseButton-secondary"],[data-testid="stBaseButton-primary"],[data-testid="stBaseButton-tertiary"],
[data-testid="stBaseLinkButton-secondary"],[data-testid="stBaseLinkButton-primary"],[data-testid="stBaseButton-secondaryFormSubmit"],
[data-testid="stBaseButton-primaryFormSubmit"],[data-testid="stPopoverButton"]{min-height:44px}
[data-testid="stBaseButton-secondary"],[data-testid="stBaseLinkButton-secondary"]{background:#fff}
[data-testid="stTopNavLink"]{min-height:44px}
button[role="tab"]{min-height:44px}
.muted{color:var(--mut)}

/* cartão do resultado */
[class*="st-key-card_"]{position:relative;background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden;
 padding:1rem 1.25rem 1rem calc(212px + 1.25rem);min-height:216px;gap:.75rem}
[class*="st-key-card_"] :is([data-testid="stElementContainer"],[data-testid="stMarkdown"],[data-testid="stMarkdownContainer"]){position:static}
.foto{background:var(--foto);color:var(--mut);display:grid;place-items:center;font-size:.875rem;overflow:hidden}
.foto>*{grid-area:1/1}
.foto img{width:100%;height:100%;object-fit:cover;border-radius:0;max-width:none}
[class*="st-key-card_"] .foto{position:absolute;top:0;bottom:0;left:0;width:212px}
.linha{display:flex;flex-wrap:wrap;align-items:baseline;gap:.25rem .65rem}
.preco{font-size:1.625rem;font-weight:700;line-height:1.15;letter-spacing:-.02em}
.selo{margin-left:auto;font-size:.8125rem;font-weight:600;color:var(--acc);background:var(--soft);border-radius:6px;padding:.25rem .5rem}
.nome{font-size:1rem;font-weight:600;line-height:1.35;margin:.4rem 0}
.fonte{display:inline-flex;align-items:center;gap:.35rem;vertical-align:middle}
.logo{width:18px;height:18px;border-radius:4px;flex:none;object-fit:cover}
span.logo{display:inline-flex;align-items:center;justify-content:center;color:#fff;font-size:.75rem;font-weight:700}
.dados{display:flex;flex-wrap:wrap;gap:.25rem 1rem;font-size:.9375rem}
.porque{font-size:.9375rem;line-height:1.45;color:var(--mut);margin:.4rem 0 0}
.avisos{margin:.5rem 0 0;padding:.5rem .75rem;background:#FFF6E3;border-radius:8px;font-size:.875rem;line-height:1.45;color:#6B4700}
.avisos div+div{margin-top:.25rem}

/* critérios da busca */
.criterios{display:flex;flex-wrap:wrap;gap:.5rem}
.criterios span{background:#fff;border:1px solid var(--line);border-radius:8px;padding:.35rem .7rem;font-size:.9375rem}

/* números */
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:.5rem;margin:.5rem 0 .8rem}
.stat{border:1px solid var(--line);border-radius:8px;padding:.6rem .75rem;background:#fff;min-width:0}
.stat .lbl{font-size:.8125rem;color:var(--mut)}
.stat .val{font-size:1.125rem;font-weight:700;line-height:1.35;overflow-wrap:anywhere}
.val small{font-size:.7em;font-weight:600;color:var(--mut);margin-left:.15rem}
.score{font-size:.8125rem;color:var(--mut)}

/* salvos lado a lado */
[class*="st-key-salvo_"]{background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden;padding:0 1rem 1rem;gap:.6rem}
[class*="st-key-salvo_"] .foto{height:160px;margin:0 -1rem .9rem}
[class*="st-key-salvo_"] .nome{height:2.7em;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.ficha{margin:0;font-size:.9375rem}
.ficha div{display:flex;justify-content:space-between;gap:.75rem;padding:.45rem 0;border-top:1px solid var(--line)}
.ficha dt{color:var(--mut);font-weight:400}
.ficha dd{margin:0;text-align:right;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ficha .melhor dd{color:var(--acc);font-weight:700}
.ficha .melhor dd::after{content:"melhor";font-size:.75rem;font-weight:600;background:var(--soft);border-radius:5px;padding:.1rem .35rem;margin-left:.4rem}

/* telas vazias e acesso */
.vazio{background:#fff;border:1px solid var(--line);border-radius:12px;padding:2.5rem 1.5rem;text-align:center;color:var(--mut)}
.vazio strong{display:block;color:var(--ink);font-size:1.125rem;margin-bottom:.35rem}
.st-key-inicio{max-width:720px;margin:6vh auto 0}
.st-key-inicio img.logo-inicio{display:block;width:72px;height:72px;margin:0;border-radius:0;object-fit:contain}
.st-key-acesso img.logo-acesso{display:block;width:280px;max-width:100%;height:auto;margin:0 0 .5rem;border-radius:0;object-fit:contain}
.st-key-acesso{max-width:380px;margin:12vh auto 0}

/* conversa */
.st-key-busca>:not(:first-child){display:none}  /* sobras da tela inicial enquanto a 1ª busca roda */
.st-key-conversa{background:#fff;border:1px solid var(--line);border-radius:12px;padding:1rem}
.st-key-conversa [data-testid="stChatMessage"]{background:transparent;padding:0;gap:0}
.st-key-conversa [data-testid^="stChatMessageAvatar"]{display:none}
.st-key-conversa [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]){background:var(--soft);border-radius:12px;padding:.75rem .9rem}
.st-key-conversa [data-testid="stChatMessageContent"] p{font-size:.9375rem}
[data-testid="stChatInput"] textarea{font-size:1rem}

/* iPad em pé: uma coluna, com a caixa de mensagem presa embaixo */
@media (max-width:960px){
 .st-key-busca>[data-testid="stLayoutWrapper"]>[data-testid="stHorizontalBlock"],
 .st-key-busca>[data-testid="stHorizontalBlock"]{flex-direction:column}
 .st-key-busca>[data-testid="stLayoutWrapper"]>[data-testid="stHorizontalBlock"]>[data-testid="stColumn"],
 .st-key-busca>[data-testid="stHorizontalBlock"]>[data-testid="stColumn"]{width:100%;flex:1 1 auto;min-width:0}
 :is([data-testid="stLayoutWrapper"]:has(>.st-key-historico_conversa),.st-key-historico_conversa){height:auto!important;max-height:220px}
 .st-key-caixa{position:fixed;left:0;right:0;bottom:0;z-index:90;background:#fff;border-top:1px solid var(--line);
  padding:.75rem 1.5rem calc(.75rem + env(safe-area-inset-bottom));width:100%}
 .block-container:has(.st-key-caixa){padding-bottom:8rem}
}
@media (max-width:620px){
 .block-container{padding-left:1rem;padding-right:1rem}
 [class*="st-key-card_"]{padding:0 1rem 1rem}
 [class*="st-key-card_"] .foto{position:static;width:auto;height:180px;margin:0 -1rem 1rem}
}
</style>"""
