"""Generate examples/catalogo-trilha-sports.pdf, a fictional product catalog used in demos and tests."""

from pathlib import Path

from fpdf import FPDF

PRODUCTS = [
    ("Calçados de corrida", [
        ("TS-RUN-101", "Tênis Vento Leve", 349.90, "Tênis de corrida com amortecimento em espuma EVA, 240 g, drop 8 mm. Numeração 34 a 45. Cores: preto, azul royal e branco."),
        ("TS-RUN-115", "Tênis Asfalto Pro", 599.90, "Placa de carbono, ideal para provas de 10 km a maratona. Numeração 36 a 44. Cor: laranja neon."),
        ("TS-RUN-120", "Tênis Trilha Forte", 429.00, "Solado com cravos de 5 mm para trilhas e terrenos molhados, cabedal impermeável. Numeração 35 a 46. Cores: verde musgo e cinza."),
    ]),
    ("Vestuário", [
        ("TS-VES-201", "Camiseta Dry Fit Essencial", 79.90, "Tecido com secagem rápida e proteção UV 50+. Tamanhos P ao GG. Cores: preto, branco, vermelho."),
        ("TS-VES-210", "Jaqueta Corta-Vento Brisa", 259.00, "Ultraleve (180 g), dobrável no próprio bolso, repelente à água. Tamanhos P ao XG."),
        ("TS-VES-215", "Bermuda Running 2 em 1", 119.90, "Bermuda com bermuda de compressão interna e bolso para celular. Tamanhos P ao GG."),
    ]),
    ("Acessórios", [
        ("TS-ACE-301", "Relógio GPS Ritmo 3", 1299.00, "GPS multibanda, monitor cardíaco no pulso, bateria de até 14 dias, à prova d'água 5 ATM."),
        ("TS-ACE-310", "Garrafa Térmica 750 ml", 89.90, "Aço inox, mantém gelado por 24 h e quente por 12 h. Cores: preto fosco, azul e rosa."),
        ("TS-ACE-320", "Mochila de Hidratação 5 L", 219.00, "Inclui reservatório de 1,5 L, alças ajustáveis e bolsos frontais para géis."),
    ]),
]

POLICIES = (
    "Trocas e devoluções: o cliente tem até 30 dias corridos após o recebimento para trocar ou devolver "
    "produtos sem uso, na embalagem original. A primeira troca é gratuita. "
    "Frete: grátis para compras acima de R$ 299,00 para as regiões Sul e Sudeste; demais regiões, frete "
    "calculado no checkout. Prazo de entrega de 2 a 7 dias úteis. "
    "Pagamento: Pix com 5% de desconto, cartão de crédito em até 10x sem juros (parcela mínima de R$ 30,00) "
    "ou boleto. Garantia: 90 dias contra defeitos de fabricação; relógios têm 1 ano de garantia."
)


def main() -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    font = "Helvetica"
    pdf.add_page()
    pdf.set_font(font, "B", 20)
    pdf.cell(0, 12, "Trilha Sports - Catálogo 2026", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font, "", 11)
    pdf.multi_cell(0, 6, "Loja fictícia criada para demonstrar o Ancora. Preços em reais (R$).")
    for category, items in PRODUCTS:
        pdf.add_page()
        pdf.set_font(font, "B", 16)
        pdf.cell(0, 10, category, new_x="LMARGIN", new_y="NEXT")
        for sku, name, price, desc in items:
            pdf.ln(3)
            pdf.set_font(font, "B", 12)
            pdf.cell(0, 7, f"{name}  -  R$ {price:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."), new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(font, "", 10)
            pdf.multi_cell(0, 5, f"Código: {sku}. {desc}")
    pdf.add_page()
    pdf.set_font(font, "B", 16)
    pdf.cell(0, 10, "Políticas da loja", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font, "", 10)
    pdf.multi_cell(0, 5, POLICIES)
    out = Path(__file__).with_name("catalogo-trilha-sports.pdf")
    pdf.output(str(out))
    print(out)


if __name__ == "__main__":
    main()
