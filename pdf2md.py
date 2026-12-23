#!/usr/bin/env python3
"""Converte PDF em Markdown, com as figuras numa pasta separada. Tudo roda localmente."""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import warnings
from pathlib import Path
from urllib.parse import quote

IDIOMAS_OCR = ("por", "eng")
DPI_OCR = 300
# Distância máxima (pontos) para juntar pedaços de um mesmo gráfico.
FOLGA_UNIAO = 12
# Rótulo de gráfico: linha curta a no máximo esta distância do desenho.
FOLGA_ROTULO = 8
FOLGA_TITULO_VERTICAL = 20
MAX_ROTULO = 40
# Margem (pontos) em volta da figura, para não cortar traços na borda.
MARGEM_FIGURA = 3
# "Figura" vetorial menor que isto nas duas dimensões (pontos) é descartada.
MIN_LARGURA, MIN_ALTURA = 40, 25
# Abaixo disso a página é considerada sem texto próprio (digitalizada).
MIN_CARACTERES = 50


class ErroConversao(Exception):
    """Falha esperada, com mensagem pronta para o usuário."""


# --------------------------------------------------------------------------
# Linha de comando
# --------------------------------------------------------------------------
class Analisador(argparse.ArgumentParser):
    TRADUCOES = (
        (r"the following arguments are required: (.*)", r"faltam os argumentos: \1"),
        (r"unrecognized arguments: (.*)", r"argumentos não reconhecidos: \1"),
        (r"argument (\S+): not allowed with argument (\S+)",
         r"a opção \1 não pode ser usada junto com \2"),
        (r"argument (\S+): expected one argument", r"a opção \1 exige um valor"),
        (r"argument (\S+): ignored explicit argument (.*)",
         r"a opção \1 não aceita valor (\2)"),
        (r"ambiguous option: (.*) could match (.*)", r"opção ambígua: \1 (pode ser \2)"),
        (r"argument (\S+): ", r"opção \1: "),
    )

    def format_usage(self):
        return super().format_usage().replace("usage:", "uso:", 1)

    def format_help(self):
        return super().format_help().replace("usage:", "uso:", 1)

    def error(self, message):
        for padrao, troca in self.TRADUCOES:
            message, n = re.subn(padrao, troca, message)
            if n:
                break
        self.print_usage(sys.stderr)
        self.exit(2, f"erro: {message}\n")


def ler_dpi(valor: str) -> int:
    if not valor.isdigit() or not 30 <= int(valor) <= 1200:
        raise argparse.ArgumentTypeError("use um número inteiro entre 30 e 1200")
    return int(valor)


def ler_paginas(valor: str) -> list[int]:
    """'1-5,8' -> [0, 1, 2, 3, 4, 7]"""
    paginas: set[int] = set()
    for parte in valor.split(","):
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", parte)
        if not m:
            raise argparse.ArgumentTypeError(
                f"intervalo inválido: '{parte}' (exemplo válido: 1-5,8)")
        ini = int(m[1])
        fim = int(m[2] or m[1])
        if ini < 1 or fim < ini or fim > 100_000:
            raise argparse.ArgumentTypeError(f"intervalo inválido: '{parte}'")
        paginas.update(range(ini - 1, fim))
    return sorted(paginas)


def criar_analisador() -> Analisador:
    p = Analisador(
        prog="pdf2md.py",
        description="Converte PDF em Markdown e salva as figuras numa pasta separada. "
                    "Nada é enviado para fora do computador.",
        add_help=False,
        allow_abbrev=False,
    )
    pos = p.add_argument_group("argumentos")
    pos.add_argument("entrada", type=Path, help="arquivo PDF ou pasta com PDFs")
    op = p.add_argument_group("opções")
    op.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")
    op.add_argument("-o", "--saida", type=Path, metavar="PASTA",
                    help="pasta de saída (padrão: a mesma do PDF)")
    op.add_argument("--paginas", type=ler_paginas, metavar="LISTA",
                    help="páginas a converter, por exemplo 1-5,8")
    op.add_argument("--dpi", type=ler_dpi, default=200,
                    help="resolução das figuras (padrão: 200)")
    op.add_argument("--originais", action="store_true",
                    help="salva também as imagens embutidas, no formato original, "
                         "em <nome>_imagens/originais/")
    ocr = op.add_mutually_exclusive_group()
    ocr.add_argument("--sem-ocr", action="store_true", help="nunca executa OCR")
    ocr.add_argument("--forcar-ocr", action="store_true",
                     help="executa OCR em todas as páginas, ignorando o texto do PDF")
    op.add_argument("--sobrescrever", action="store_true",
                    help="substitui saídas que já existem")
    return p


# --------------------------------------------------------------------------
# Progresso
# --------------------------------------------------------------------------
_largura_progresso = 0


def mostrar_progresso(texto: str = "") -> None:
    """Reescreve a linha de progresso (vazio apaga). Só aparece em janela de terminal."""
    global _largura_progresso
    if not sys.stderr.isatty() or not (texto or _largura_progresso):
        return
    sys.stderr.write("\r" + texto.ljust(_largura_progresso) + ("" if texto else "\r"))
    sys.stderr.flush()
    _largura_progresso = len(texto)


class SaidaBiblioteca(io.StringIO):
    """Descarta o que a biblioteca imprime, aproveitando só o contador "(12/823)"."""

    def write(self, texto: str) -> int:
        m = re.search(r"\(\s*(\d+)/(\d+)\)", texto)
        if m and m[1] != "0":
            mostrar_progresso(f"Analisando: página {m[1]} de {m[2]}")
        return len(texto)


# --------------------------------------------------------------------------
# Tesseract
# --------------------------------------------------------------------------
def localizar_tesseract() -> str | None:
    """Prepara o OCR. Devolve None se estiver tudo certo, ou o motivo da falta."""
    candidatas = []
    if os.environ.get("TESSDATA_PREFIX"):
        candidatas.append(Path(os.environ["TESSDATA_PREFIX"]))
    else:
        executavel = shutil.which("tesseract")
        if executavel:
            raiz = Path(executavel).resolve().parent
            candidatas += [raiz / "tessdata", raiz.parent / "share" / "tessdata"]
        for variavel, sub in (("ProgramFiles", "Tesseract-OCR"),
                              ("LOCALAPPDATA", "Programs/Tesseract-OCR")):
            if os.environ.get(variavel):
                candidatas.append(Path(os.environ[variavel]) / sub / "tessdata")
        candidatas += [Path("/usr/share/tesseract-ocr/5/tessdata"),
                       Path("/usr/share/tessdata"),
                       Path("/opt/homebrew/share/tessdata")]

    pasta = next((c for c in candidatas if any(c.glob("*.traineddata"))), None)
    if pasta is None:
        onde = os.environ.get("TESSDATA_PREFIX")
        if onde:
            return f"TESSDATA_PREFIX aponta para '{onde}', que não tem idiomas do Tesseract"
        return "o Tesseract não está instalado (ou não foi encontrado)"
    faltam = [i for i in IDIOMAS_OCR if not (pasta / f"{i}.traineddata").is_file()]
    if faltam:
        return (f"faltam os idiomas do Tesseract: {', '.join(faltam)} "
                f"(pasta consultada: {pasta})")
    os.environ["TESSDATA_PREFIX"] = str(pasta)
    return None


# --------------------------------------------------------------------------
# OCR
# --------------------------------------------------------------------------
def tolerar_imagens_ilegiveis() -> None:
    """Impede que uma imagem fora do padrão derrube a análise de OCR da biblioteca.

    A análise decodifica os bytes crus da maior imagem da página. Se eles não forem
    reconhecidos (um JPEG com bytes sobrando no início, por exemplo), a análise é
    refeita com a imagem como ela aparece na página. Também oculta os avisos de
    divisão por zero que imagens de cor lisa provocam no cálculo.
    """
    import importlib

    import pymupdf

    modulo = importlib.import_module("pymupdf4llm.ocr.analyze_page")
    calcular = modulo.compute_features

    def legivel(dados) -> bool:
        try:
            pymupdf.Pixmap(dados)
            return True
        except Exception:
            return False

    def calcular_sem_avisos(blocks, page_rect, page):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return calcular(blocks, page_rect, page)

    def calcular_tolerante(blocks, page_rect, page):
        try:
            return calcular_sem_avisos(blocks, page_rect, page)
        except pymupdf.mupdf.FzErrorBase:
            trocados = []
            for b in blocks:
                if b["type"] == 1 and not legivel(b["image"]):
                    area = pymupdf.Rect(b["bbox"]) & page_rect
                    if area.is_empty:
                        continue
                    pix = page.get_pixmap(clip=area, dpi=150, alpha=False)
                    b = {**b, "image": pix.tobytes("png"), "mask": None}
                trocados.append(b)
            return calcular_sem_avisos(trocados, page_rect, page)

    modulo.compute_features = calcular_tolerante


def refazer_ocr(page) -> None:
    """Troca todo o texto da página (só em memória) pelo resultado do OCR."""
    import pymupdf

    page.remove_rotation()
    imagem = page.get_pixmap(dpi=DPI_OCR, alpha=False)
    camada = pymupdf.open("pdf", imagem.pdfocr_tobytes(language="+".join(IDIOMAS_OCR)))
    ocr = camada[0]
    ocr.add_redact_annot(ocr.rect)
    ocr.apply_redactions(  # deixa só o texto reconhecido
        images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
        text=pymupdf.PDF_REDACT_TEXT_NONE,
    )
    page.add_redact_annot(page.rect)
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )
    page.show_pdf_page(page.rect, camada, 0)


def paginas_que_pedem_ocr(doc, paginas) -> tuple[list[int], list[int]]:
    """Devolve (digitalizadas, com texto em imagens), em numeração a partir de 1."""
    from pymupdf4llm.ocr.analyze_page import analyze_page

    digitalizadas, parciais = [], []
    for n in paginas:
        page = doc[n]
        if not analyze_page(page)["needs_ocr"]:
            continue
        texto = "".join(page.get_text().split())
        legivel = len(texto) - texto.count("\ufffd")
        (digitalizadas if legivel < MIN_CARACTERES else parciais).append(n + 1)
    return digitalizadas, parciais


# --------------------------------------------------------------------------
# Figuras
# --------------------------------------------------------------------------
def ajustar_figuras(boxes, page) -> list:
    """Junta pedaços de um mesmo gráfico e inclui o desenho vetorial inteiro."""
    import pymupdf

    figuras = [b for b in boxes if b.boxclass == "picture"]
    if not figuras:
        return boxes
    rasters = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    linhas = [(pymupdf.Rect(linha["bbox"]), "".join(s["text"] for s in linha["spans"]).strip(),
               abs(linha["dir"][1]) > 0.9)  # texto na vertical
              for bloco in page.get_text("dict")["blocks"] if bloco["type"] == 0
              for linha in bloco["lines"]]
    # O que uma figura não pode engolir ao crescer: parágrafos e tabelas.
    protegidos = [r for r, texto, _ in linhas if len(texto) > MAX_ROTULO]
    protegidos += [pymupdf.Rect(b.x0, b.y0, b.x1, b.y1)
                   for b in boxes if b.boxclass == "table"]

    def rect(b):
        return pymupdf.Rect(b.x0, b.y0, b.x1, b.y1)

    def engole_texto(novo, antigos):
        for o in protegidos:
            area = abs(o)
            if area and abs(o & novo) > 0.2 * area \
                    and all(abs(o & a) <= 0.2 * area for a in antigos):
                return True
        return False

    def tem_raster(r):
        return any(abs(i & r) > 0.5 * abs(i) for i in rasters if abs(i))

    def definir(b, r):
        b.x0, b.y0, b.x1, b.y1 = r

    for desenho in page.cluster_drawings():
        for b in figuras:
            atual = rect(b)
            if atual.intersects(desenho):
                novo = atual | desenho
                if not engole_texto(novo, [atual]):
                    definir(b, novo)

    # Rótulos de eixo às vezes são classificados como texto comum: linhas curtas
    # coladas a um desenho vetorial entram na figura (e continuam no texto).
    for b in figuras:
        base = rect(b)
        if tem_raster(base):
            continue
        for _ in range(3):  # números do eixo e, além deles, o título do eixo
            for r, texto, vertical in linhas:
                g = FOLGA_TITULO_VERTICAL if vertical else FOLGA_ROTULO
                vizinhanca = rect(b) + (-g, -g, g, g)
                alinhada = (r.x0 >= vizinhanca.x0 and r.x1 <= vizinhanca.x1) or \
                           (r.y0 >= vizinhanca.y0 and r.y1 <= vizinhanca.y1)
                if texto and len(texto) <= MAX_ROTULO and alinhada \
                        and vizinhanca.intersects(r):
                    definir(b, rect(b) | r)

    removidas = set()
    mudou = True
    while mudou:
        mudou = False
        for i, a in enumerate(figuras):
            for b in figuras[i + 1:]:
                if id(a) in removidas or id(b) in removidas:
                    continue
                ra, rb = rect(a), rect(b)
                folga = FOLGA_UNIAO
                perto = (ra + (-folga, -folga, folga, folga)).intersects(rb)
                if not perto or (tem_raster(ra) and tem_raster(rb)):
                    continue
                if engole_texto(ra | rb, [ra, rb]):
                    continue
                definir(a, ra | rb)
                a.textlines = (a.textlines or []) + (b.textlines or [])
                removidas.add(id(b))
                mudou = True
    return [b for b in boxes if id(b) not in removidas]


def salvar_figuras(parsed, original, pasta: Path, prefixo_link: str, dpi: int) -> int:
    """Renderiza cada figura do PDF original, numerando na ordem do texto."""
    import pymupdf

    total = 0
    for i, pagina in enumerate(parsed.pages, 1):
        mostrar_progresso(f"Salvando figuras: página {i} de {len(parsed.pages)}")
        page = original[pagina.page_number - 1]
        page.remove_rotation()
        pagina.boxes = ajustar_figuras(pagina.boxes, page)
        rasters = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        for box in pagina.boxes:
            if box.boxclass not in ("picture", "formula"):
                continue
            caixa = pymupdf.Rect(box.x0, box.y0, box.x1, box.y1)
            raster = any(abs(i & caixa) > 0.5 * abs(i) for i in rasters if abs(i))
            if not raster and box.boxclass == "picture" \
                    and caixa.width < MIN_LARGURA and caixa.height < MIN_ALTURA:
                continue  # resto de cabeçalho/rodapé; o texto continua no Markdown
            # Margem só em desenho vetorial: em imagem, ela pegaria parte da legenda.
            m = 0 if raster else MARGEM_FIGURA
            area = pymupdf.Rect(box.x0 - m, box.y0 - m, box.x1 + m, box.y1 + m) & page.rect
            if area.is_empty:
                continue
            pix = page.get_pixmap(clip=area, dpi=dpi, alpha=False)
            if pix.is_unicolor:  # região em branco não é figura
                continue
            total += 1
            nome = f"figura_{total:03d}.png"
            pasta.mkdir(exist_ok=True)
            pix.save(pasta / nome)
            box.image = f"{prefixo_link}/{nome}"
    return total


def salvar_originais(doc, paginas, pasta: Path) -> int:
    """Salva cada imagem embutida uma única vez, sem recomprimir quando possível."""
    import pymupdf

    vistos: set[int] = set()
    total = 0
    for n in paginas:
        infos = doc[n].get_image_info(xrefs=True)
        for info in sorted(infos, key=lambda i: (i["bbox"][1], i["bbox"][0])):
            xref = info["xref"]
            if xref <= 0 or xref in vistos:
                continue
            vistos.add(xref)
            dados = doc.extract_image(xref)
            if not dados:
                continue
            conteudo, ext = dados["image"], dados["ext"]
            if dados.get("smask"):  # transparência fica num objeto à parte
                base = pymupdf.Pixmap(doc, xref)
                if base.alpha:
                    base = pymupdf.Pixmap(base, 0)
                if base.colorspace and base.colorspace.n > 3:
                    base = pymupdf.Pixmap(pymupdf.csRGB, base)
                mascara = pymupdf.Pixmap(doc, dados["smask"])
                if (mascara.width, mascara.height) != (base.width, base.height):
                    mascara = pymupdf.Pixmap(mascara, base.width, base.height, None)
                conteudo, ext = pymupdf.Pixmap(base, mascara).tobytes("png"), "png"
            total += 1
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / f"original_{total:03d}.{ext}").write_bytes(conteudo)
    return total


# --------------------------------------------------------------------------
# Conversão
# --------------------------------------------------------------------------
def abrir(pdf: Path):
    import pymupdf

    try:
        dados = pdf.read_bytes()  # o arquivo original nunca é aberto para escrita
        doc = pymupdf.open(stream=dados, filetype="pdf")
    except OSError as e:
        raise ErroConversao(f"não foi possível ler o arquivo: {e.strerror or e}") from e
    except Exception as e:
        raise ErroConversao(f"PDF corrompido ou inválido ({e})") from e
    if doc.needs_pass:
        raise ErroConversao("o PDF é protegido por senha; gere uma cópia sem senha "
                            "e converta a cópia")
    if not doc.is_pdf or doc.page_count == 0:
        raise ErroConversao("PDF corrompido ou inválido (nenhuma página legível)")
    return doc


def publicar(temp: Path, md: Path, imagens: Path, sobrescrever: bool) -> None:
    """Move o resultado pronto para o destino; desfaz tudo se algo falhar."""
    nova_md, novas_imagens = temp / "saida.md", temp / "imagens"
    feitos: list[tuple[Path, Path]] = []

    def mover(origem: Path, destino: Path):
        os.rename(origem, destino)
        feitos.append((origem, destino))

    try:
        for destino, reserva in ((md, temp / "antigo.md"), (imagens, temp / "antigas")):
            if destino.exists():
                if not sobrescrever:
                    raise ErroConversao(f"'{destino.name}' já existe; use --sobrescrever")
                mover(destino, reserva)
        if novas_imagens.exists():
            mover(novas_imagens, imagens)
        mover(nova_md, md)
    except OSError as e:
        for origem, destino in reversed(feitos):
            os.rename(destino, origem)
        raise ErroConversao(f"não foi possível gravar a saída (arquivo em uso?): {e}") from e


def converter(pdf: Path, args, falta_ocr: str | None) -> str:
    saida = args.saida or pdf.parent
    md = saida / f"{pdf.stem}.md"
    imagens = saida / f"{pdf.stem}_imagens"
    if not args.sobrescrever:
        existentes = [p.name for p in (md, imagens) if p.exists()]
        if existentes:
            raise ErroConversao(f"a saída já existe ({', '.join(existentes)}); "
                                "use --sobrescrever para substituir")
    if md.is_dir() or (imagens.exists() and not imagens.is_dir()):
        raise ErroConversao("o destino existe com um tipo inesperado (arquivo/pasta)")

    doc = abrir(pdf)
    original = abrir(pdf)  # cópia intocada, usada para desenhar as figuras
    paginas = args.paginas if args.paginas is not None else list(range(doc.page_count))
    if paginas[-1] >= doc.page_count:
        raise ErroConversao(f"--paginas pede a página {paginas[-1] + 1}, "
                            f"mas o PDF tem {doc.page_count}")

    from pymupdf4llm.helpers.document_layout import parse_document
    from pymupdf4llm.ocr import OCRMode

    opcoes_ocr = {"use_ocr": OCRMode.NEVER}
    avisos = []
    if args.forcar_ocr:
        if falta_ocr:
            raise ErroConversao(f"--forcar-ocr não é possível: {falta_ocr}")
        for i, n in enumerate(paginas, 1):
            mostrar_progresso(f"Executando OCR: página {i} de {len(paginas)}")
            refazer_ocr(doc[n])
    elif not args.sem_ocr:
        if falta_ocr:
            digitalizadas, parciais = paginas_que_pedem_ocr(original, paginas)
            if digitalizadas:
                lista = ", ".join(map(str, digitalizadas))
                raise ErroConversao(
                    f"precisa de OCR (página(s) {lista}), mas {falta_ocr}. Veja o "
                    "README, ou use --sem-ocr para converter sem o texto dessas páginas")
            if parciais:
                avisos.append("texto contido em imagens não foi reconhecido (página(s) "
                              + ", ".join(map(str, parciais)) + ")")
        else:
            from pymupdf4llm.ocr import tesseract_api

            opcoes_ocr = {"use_ocr": OCRMode.SELECT_KEEP_OLD,
                          "ocr_function": tesseract_api.exec_ocr,
                          "ocr_language": "+".join(IDIOMAS_OCR),
                          "ocr_dpi": DPI_OCR}

    saida.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pdf2md-", dir=saida,
                                     ignore_cleanup_errors=True) as t:
        temp = Path(t)
        with contextlib.redirect_stdout(SaidaBiblioteca()):  # a biblioteca usa print()
            parsed = parse_document(doc, filename=pdf.name, pages=paginas,
                                    force_text=True, show_progress=True, **opcoes_ocr)
        figuras = salvar_figuras(parsed, original, temp / "imagens",
                                 quote(imagens.name), args.dpi)
        resumo = f"{len(paginas)} página(s), {figuras} figura(s)"
        if args.originais:
            n = salvar_originais(original, paginas, temp / "imagens" / "originais")
            resumo += f", {n} imagem(ns) original(is)"
        texto = parsed.to_markdown(write_images=False)
        (temp / "saida.md").write_text(texto, encoding="utf-8", errors="replace")
        publicar(temp, md, imagens, args.sobrescrever)

    mostrar_progresso()
    for aviso in avisos:
        print(f"AVISO: {pdf.name}: {aviso}", file=sys.stderr)
    return f"{md} ({resumo})"


def main(argv=None) -> int:
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(errors="replace")
    analisador = criar_analisador()
    args = analisador.parse_args(argv)

    if args.entrada.is_dir():
        pdfs = sorted((p for p in args.entrada.iterdir()
                       if p.is_file() and p.suffix.lower() == ".pdf"),
                      key=lambda p: p.name.casefold())
        if not pdfs:
            print(f"ERRO: nenhum PDF em '{args.entrada}'", file=sys.stderr)
            return 1
    elif args.entrada.is_file():
        if args.entrada.suffix.lower() != ".pdf":
            analisador.error(f"a entrada não é um PDF: {args.entrada}")
        pdfs = [args.entrada]
    else:
        analisador.error(f"entrada não encontrada: {args.entrada}")

    try:
        import pymupdf
        import pymupdf4llm  # noqa: F401  (ativa o modelo de layout)
    except ImportError as e:
        print(f"ERRO: dependências ausentes ({e}). Ative o .venv e rode: "
              "pip install -r requirements.txt", file=sys.stderr)
        return 1

    # As mensagens internas das bibliotecas (em inglês) ficam ocultas.
    pymupdf.set_messages(stream=io.StringIO())
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    tolerar_imagens_ilegiveis()

    falta_ocr = None
    if not args.sem_ocr:
        falta_ocr = localizar_tesseract()
        if falta_ocr:
            print(f"AVISO: OCR indisponível: {falta_ocr}. PDFs que não precisam de OCR "
                  "serão convertidos normalmente.", file=sys.stderr)

    falhas = 0
    for pdf in pdfs:
        try:
            try:
                resultado = converter(pdf, args, falta_ocr)
            finally:
                mostrar_progresso()
            print(f"OK: {resultado}", flush=True)
        except ErroConversao as e:
            falhas += 1
            print(f"ERRO: {pdf.name}: {e}", file=sys.stderr, flush=True)
        except Exception as e:  # um PDF ruim não pode parar o lote
            falhas += 1
            print(f"ERRO: {pdf.name}: falha na conversão: {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)

    if len(pdfs) > 1:
        print(f"Concluído: {len(pdfs) - falhas} convertido(s), {falhas} com erro.")
    return 1 if falhas else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Interrompido.", file=sys.stderr)
        sys.exit(130)
