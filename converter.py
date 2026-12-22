"""Uso por clique, chamado pelo converter.bat: pergunta o que faltar e chama o pdf2md."""
from __future__ import annotations

import sys
from pathlib import Path

import pdf2md


def perguntar_entrada() -> list[Path]:
    print("Arraste um PDF ou uma pasta para esta janela e pressione Enter.")
    texto = input("> ").strip().strip("\"'").strip()
    return [Path(texto)] if texto else []


def saidas_existentes(entrada: Path) -> bool:
    pdfs = entrada.glob("*.pdf") if entrada.is_dir() else [entrada]
    return any((p.parent / f"{p.stem}.md").exists()
               or (p.parent / f"{p.stem}_imagens").exists() for p in pdfs)


def main() -> None:
    entradas = [Path(a) for a in sys.argv[1:]] or perguntar_entrada()
    if not entradas:
        print("Nada foi informado.")
    for entrada in entradas:
        print(f"\nConvertendo: {entrada.name} (pode levar alguns minutos)")
        opcoes = [str(entrada)]
        if entrada.exists() and saidas_existentes(entrada):
            print("Já existe uma conversão anterior. Substituir apaga o .md e a pasta "
                  "_imagens antigos.")
            if input("Substituir? [s/N] ").strip().lower() == "s":
                opcoes.append("--sobrescrever")
            elif entrada.is_file():
                print("Mantido como estava.")
                continue
        try:
            pdf2md.main(opcoes)
        except SystemExit:  # entrada inválida: a mensagem já foi mostrada
            pass


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nInterrompido.")
