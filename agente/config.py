"""Constantes e configuração padrão (sites, modelos, preços, tolerâncias)."""
from pathlib import Path


SITES = {
    "QuintoAndar": "quintoandar.com.br",
    "Loft": "loft.com.br",
    "Viva Real": "vivareal.com.br",
    "Tamaras": "maramores.com.br",
    "ZAP Imóveis": "zapimoveis.com.br",
    "Imovelweb": "imovelweb.com.br",
    "Chaves na Mão": "chavesnamao.com.br",
    "OLX": "olx.com.br",
    "Pilar Homes": "pilarhomes.com.br",
    "Thura": "thura.com.br",  # domínio não verificado: confirme/edite em Ajustes
}
# portais marcados ao abrir o app; os demais continuam disponíveis em Ajustes
SITES_PADRAO = ["QuintoAndar", "Loft", "Viva Real", "Tamaras", "Pilar Homes"]
DEFAULT_MODELS = {"OpenAI": "gpt-4o-mini", "Claude": "claude-haiku-5-5"}
MODEL_OPTIONS = {  # modelos oferecidos na lista (há também a opção "Outro" para digitar qualquer ID)
    "OpenAI": ["gpt-4o-mini", "gpt-4.1-mini", "gpt-4.1", "gpt-4o"],
    "Claude": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-4-5"],
}
OTHER = "Outro (digitar ID)"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
CACHE_TTL = 3600
# US$ por 1M de tokens (entrada, saída). Confira no site do provedor; dá para ajustar em Ajustes.
PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4o": (2.50, 10.00),
}
SEARCH_FEE = 0.01  # US$ por busca web nativa (OpenAI e Anthropic: ~US$ 10 / 1.000 buscas)
USAGE_FILE = Path(__file__).with_name("usage_log.json")
APIFY_PRICE_1K = 3.0  # US$ por 1.000 anúncios (ordem de grandeza dos atores de imóveis no Apify; confira o do seu ator)
UF_NAMES = {"ac": "Acre", "al": "Alagoas", "ap": "Amapá", "am": "Amazonas", "ba": "Bahia", "ce": "Ceará",
            "df": "Distrito Federal", "es": "Espírito Santo", "go": "Goiás", "ma": "Maranhão", "mt": "Mato Grosso",
            "ms": "Mato Grosso do Sul", "mg": "Minas Gerais", "pa": "Pará", "pb": "Paraíba", "pr": "Paraná",
            "pe": "Pernambuco", "pi": "Piauí", "rj": "Rio de Janeiro", "rn": "Rio Grande do Norte",
            "rs": "Rio Grande do Sul", "ro": "Rondônia", "rr": "Roraima", "sc": "Santa Catarina", "sp": "São Paulo",
            "se": "Sergipe", "to": "Tocantins"}
CITY_UF = {"sao-paulo": "sp", "rio-de-janeiro": "rj", "belo-horizonte": "mg", "curitiba": "pr", "porto-alegre": "rs",
           "brasilia": "df", "salvador": "ba", "recife": "pe", "fortaleza": "ce", "florianopolis": "sc",
           "campinas": "sp", "santos": "sp", "guarulhos": "sp", "sao-bernardo-do-campo": "sp", "santo-andre": "sp",
           "osasco": "sp", "barueri": "sp", "niteroi": "rj", "goiania": "go", "vitoria": "es", "manaus": "am",
           "belem": "pa", "natal": "rn", "joao-pessoa": "pb", "maceio": "al", "aracaju": "se", "teresina": "pi",
           "sao-luis": "ma", "cuiaba": "mt", "campo-grande": "ms", "ribeirao-preto": "sp", "sorocaba": "sp",
           "sao-jose-dos-campos": "sp", "joinville": "sc", "londrina": "pr", "uberlandia": "mg"}
# Coletores diretos: leem a página de busca do próprio portal (dezenas de anúncios atuais por consulta).
# Placeholders: {bairro_slug} {cidade_slug} {uf} {UF} {estado} {alugar_comprar} {aluguel_venda} {para_alugar_a_venda} {preco_max} {area_min}
PAGE_COLLECTORS_DEFAULT = {
    "QuintoAndar": "https://www.quintoandar.com.br/{alugar_comprar}/imovel/{bairro_slug}-{cidade_slug}-{uf}-brasil{tipo_path}",
    "Loft": "https://loft.com.br/{aluguel_venda}/imoveis/{uf}/{cidade_slug}/{bairro_slug}_{cidade_slug}_{uf}?precoMax={preco_max}&areaMin={area_min}",
    "Chaves na Mão": "https://www.chavesnamao.com.br/imoveis-{para_alugar_a_venda}/{uf}-{cidade_slug}/{bairro_slug}/",
    "Pilar Homes": "https://www.pilarhomes.com.br/{aluguel_venda}/imoveis/{bairro_slug}-{cidade_slug}-{uf}-brasil{tipo_path}",
    "Tamaras": "", "Thura": "",
}
# ZAP e Viva Real: API interna "glue" que o próprio site usa (não documentada; costuma bloquear IPs de nuvem)
GLUE_COLLECTORS = {
    "Viva Real": ("https://glue-api.vivareal.com/v2/listings", "www.vivareal.com.br"),
    "ZAP Imóveis": ("https://glue-api.zapimoveis.com.br/v2/listings", "www.zapimoveis.com.br"),
}
GLUE_TIPOS = {"APARTMENT": "apartamento", "HOME": "casa", "CONDOMINIUM": "casa de condomínio", "PENTHOUSE": "cobertura",
              "VILLAGE_HOUSE": "casa de vila", "TWO_STORY_HOUSE": "sobrado", "KITNET": "studio/kitnet", "FLAT": "apartamento",
              "RESIDENTIAL_ALLOTMENT_LAND": "terreno"}
APIFY_DEFAULT_INPUT = '{"startUrls": [{"url": "{search_url}"}], "maxItems": 40}'
AREA_TOL_DOWN = 10   # tolerância máxima (m²) abaixo do tamanho pedido
PRICE_TOL = 0.10     # tolerância de 10% acima do valor máximo
# Só aceitamos URLs que apontam para UM imóvel (não páginas de busca/listagem)
LISTING_RE = {
    "quintoandar.com.br": r"/imovel/\d+",
    "loft.com.br": r"/home/[A-Za-z0-9]{5,}|/imovel/",
    "vivareal.com.br": r"/imovel/",
    "zapimoveis.com.br": r"/imovel/",
    "imovelweb.com.br": r"/propriedades/",
    "chavesnamao.com.br": r"/imovel/",
    "olx.com.br": r"-\d{7,}(?:[/?#]|$)",
    "pilarhomes.com.br": r"/imovel/[A-Za-z0-9]+|/(imoveis|apartamento|apartamentos|unidade|aluguel|locacao|venda)/[^?#]*\d{3,}",
    "thura.com.br": r"/imovel/|/(imoveis|apartamento|apartamentos|unidade|aluguel|locacao|venda)/[^?#]*\d{3,}",
    "maramores.com.br": r"/imovel/|/(imoveis|casa|casas|apartamento|apartamentos|unidade|aluguel|locacao|venda)/[^?#]*\d{3,}",
}
SITE_PATH = {"quintoandar.com.br": "/imovel", "loft.com.br": "/home", "vivareal.com.br": "/imovel",
             "zapimoveis.com.br": "/imovel", "chavesnamao.com.br": "/imovel", "imovelweb.com.br": "/propriedades"}
