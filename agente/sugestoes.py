"""Perguntas para refinar a próxima busca — código puro (não gasta chamada de IA)."""

MAX_PERGUNTAS = 3


def _op(rotulo, mensagem, **perfil):
    return {"rotulo": rotulo, "mensagem": mensagem, "perfil": perfil}


def sugestoes(profile, cart=None, top3=None):
    """Até 3 perguntas sobre o que ainda não se sabe. Sem opções = o usuário responde escrevendo."""
    if not profile.get("bairro") or not (top3 or cart):
        return []
    out = []
    cart = cart or []
    if profile.get("reforma") not in ("sim", "nao"):
        pergunta = ("Os imóveis que você guardou no carrinho são para reformar?" if cart
                    else "Você aceita um imóvel para reformar?")
        out.append({"pergunta": pergunta, "opcoes": [
            _op("Sim, aceito reformar", "Aceito imóvel para reformar.", reforma="sim"),
            _op("Não, quero pronto para morar", "Quero pronto para morar, sem reforma.", reforma="nao")]})
    if not profile.get("idade_max"):
        out.append({"pergunta": "Qual a idade máxima do prédio?", "opcoes": [
            _op("Até 10 anos", "Prefiro prédio com até 10 anos.", idade_max=10),
            _op("Até 30 anos", "Prefiro prédio com até 30 anos.", idade_max=30),
            _op("Tanto faz", "A idade do prédio não importa.", idade_max=200)]})
    if not profile.get("referencias"):
        out.append({"pergunta": "Quer ficar perto de algum lugar? Escreva, por exemplo: “perto do metrô Faria Lima e do "
                                "Parque Ibirapuera”.", "opcoes": []})
    if not profile.get("vagas"):
        out.append({"pergunta": "Precisa de vaga de garagem?", "opcoes": [
            _op("1 vaga", "Preciso de 1 vaga.", vagas=1), _op("2 ou mais", "Preciso de 2 vagas.", vagas=2)]})
    if not profile.get("quartos"):
        out.append({"pergunta": "Quantos quartos você precisa?", "opcoes": [
            _op(str(n), f"Preciso de {n} quarto{'s' if n > 1 else ''}.", quartos=n) for n in (1, 2, 3)]})
    return out[:MAX_PERGUNTAS]
