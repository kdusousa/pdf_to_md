# pdf2md

Converte PDF em Markdown e salva as figuras numa pasta separada. Roda 100% no seu
computador; a internet só é usada para instalar as dependências.

- Títulos, listas e tabelas preservados, com texto em UTF-8.
- Figuras numeradas na ordem do texto, incluindo gráficos vetoriais.
- OCR em português e inglês para páginas digitalizadas.
- Um arquivo ou uma pasta inteira, por clique ou pela linha de comando.

## Instalação (Windows 11, PowerShell)

Testado com Python 3.12. Baixe o projeto (*Code* > *Download ZIP*, ou `git clone`),
abra o PowerShell na pasta dele e rode:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Tesseract (só para PDFs digitalizados)

1. Instale:

   ```powershell
   winget install --id UB-Mannheim.TesseractOCR -e --source winget
   ```

2. A instalação silenciosa traz só o inglês. Baixe o português num PowerShell
   **como administrador**:

   ```powershell
   Invoke-WebRequest https://github.com/tesseract-ocr/tessdata_fast/raw/main/por.traineddata -OutFile "C:\Program Files\Tesseract-OCR\tessdata\por.traineddata"
   ```

   (No instalador gráfico, dá para marcar *Portuguese* em *Additional language data*.)

O script procura o Tesseract no PATH e em `C:\Program Files\Tesseract-OCR`. Se os
idiomas estiverem em outra pasta, defina `TESSDATA_PREFIX` com o caminho dela.

## Uso por clique

- **Arraste** um ou mais PDFs (ou uma pasta) sobre o `converter.bat`; ou
- dê **dois cliques** nele, arraste o PDF para a janela e pressione Enter.

A saída fica ao lado do PDF. Se já existir, ele pergunta antes de substituir. Para ter
o atalho na Área de Trabalho: botão direito no `converter.bat` > *Mostrar mais opções* >
*Enviar para* > *Área de trabalho (criar atalho)*.

Se arrastar um arquivo com `&` no nome e sem espaços não funcionar, use os dois cliques.
Para as demais opções (`--paginas`, `--dpi` etc.), use a linha de comando.

## Uso pela linha de comando

```powershell
.\.venv\Scripts\python.exe pdf2md.py artigo.pdf
.\.venv\Scripts\python.exe pdf2md.py C:\artigos -o C:\saida
.\.venv\Scripts\python.exe pdf2md.py artigo.pdf --paginas 1-5,8 --dpi 300
.\.venv\Scripts\python.exe pdf2md.py artigo.pdf --originais --sobrescrever
.\.venv\Scripts\python.exe pdf2md.py digitalizado.pdf --forcar-ocr
.\.venv\Scripts\python.exe pdf2md.py artigo.pdf --sem-ocr
.\.venv\Scripts\python.exe pdf2md.py --help
```

Saída de `artigo.pdf`: `artigo.md` e `artigo_imagens\figura_001.png`, ... (a pasta só
é criada se houver imagens).

## Comportamento

- Saídas existentes não são alteradas sem `--sobrescrever`. **Com essa opção, a pasta
  `artigo_imagens` inteira é substituída**, inclusive arquivos que você tenha posto nela.
- Numa pasta, só os PDFs do primeiro nível são convertidos. Um erro não interrompe os
  demais, e o código de saída fica diferente de zero (`1`; erro de uso é `2`).
- O OCR é decidido página a página. `--forcar-ocr` troca o texto do PDF pelo
  reconhecido, o que em PDFs com texto normal costuma piorar o resultado.

## Limitações

- Figuras, títulos, tabelas e ordem de leitura vêm de um modelo de análise de layout;
  confira o resultado em documentos com diagramação complexa. Um gráfico pode sair
  cortado, dividido ou com um rótulo de fora.
- Fórmulas detectadas também viram figuras. Logotipos repetidos geram uma figura por
  página.
- O texto dentro de gráficos também aparece no Markdown, entre marcadores
  `picture text`.
- Com OCR, podem faltar acentos, e títulos podem perder a marcação.
- `--originais`: imagens com transparência são recompostas em PNG; formatos que o PDF
  não guarda como arquivo saem em PNG; imagens *inline* não são extraídas.

## Licenças das dependências

O projeto usa PyMuPDF, PyMuPDF4LLM e PyMuPDF Layout, da Artifex, que têm licenças
próprias (o PyMuPDF é AGPL-3.0 ou comercial). Confira os termos antes de redistribuir
ou usar em produto.

## Licença

Copyright (C) 2026 Carlos Sousa. Este programa é software livre, distribuído sob a
[GNU Affero General Public License v3.0](LICENSE), sem nenhuma garantia.
