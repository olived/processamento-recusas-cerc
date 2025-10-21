# Apolices_Recusadas_CERC-SEG001.py
# -*- coding: utf-8 -*-

import re
import zipfile
import unicodedata
from pathlib import Path
from typing import Optional, Dict, List, Tuple
import pandas as pd

# ===================== CONFIG =====================
# >>>>>>>>>>>> ajuste aqui <<<<<<<<<<<<
DIR_BASE = Path(
    r"C:\Users\danielgg\OneDrive - HDI SEGUROS SA\Documentos\Processo Correção de Registros Recusados - Carga Diária\Arquivos\04-10-2025"
)
PASTA_SAIDA = DIR_BASE / "Arquivo_Final"

SEP = ";"
ENC_TRY = ("utf-8", "latin1", "cp1252")
SEG_ALVO = "CERC-SEG001"
# ==================================================


# ----------------------- utils -----------------------
def norm(txt: str) -> str:
    if pd.isna(txt):
        return ""
    return "".join(ch for ch in unicodedata.normalize("NFKD", str(txt))
                   if not unicodedata.combining(ch)).upper().strip()

def so_digitos(x: str) -> str:
    return re.sub(r"\D", "", str(x)) if x is not None else ""

def read_csv_multi(path: Path, sep=SEP, encodings=ENC_TRY) -> pd.DataFrame:
    last = None
    for enc in encodings:
        try:
            df = pd.read_csv(path, sep=sep, encoding=enc, engine="python", dtype=str)
            # normaliza header (remove espaços + evita duplicados)
            cols = [c.strip() for c in df.columns]
            seen, fixed = {}, []
            for c in cols:
                if c not in seen:
                    seen[c] = 0
                    fixed.append(c)
                else:
                    seen[c] += 1
                    fixed.append(f"{c}__dup{seen[c]}")
            df.columns = fixed
            return df
        except Exception as e:
            last = e
    raise last

def base_key(p: Path) -> str:
    # CERC-SEG001_05843_20251002_10637[_...]  -> usa 4 primeiros blocos
    parts = p.stem.split("_")
    return "_".join(parts[:4])

def encontrar_coluna_status(df: pd.DataFrame) -> Optional[str]:
    norm_cols = {c: norm(c) for c in df.columns}
    for c, n in norm_cols.items():
        if any(k in n for k in ("SITUACAO", "SITUA", "STATUS", "RESULTADO", "DECISAO", "EVENTO")):
            return c
    return None

def find_col(df: pd.DataFrame, *tokens: str) -> Optional[str]:
    tokens = [t.upper() for t in tokens]
    for c in df.columns:
        n = norm(c)
        if all(t in n for t in tokens):
            return c
    return None

# ---- Heurística de Apólice/Endosso
def rank_apolice_col(n: str) -> int:
    score = 0
    if "APOLICE" in n: score += 100
    if any(k in n for k in ("NR", "NRO", "NUM", "NUMERO")): score += 10
    if "DOCUMENTO" in n: score += 20
    if "TIPO" in n and "APOLICE" not in n: score -= 20
    if "ID" in n and "APOLICE" not in n: score -= 10
    return score

def coluna_mais_numerica(df: pd.DataFrame, candidatas: List[str]) -> Optional[str]:
    melhor, melhor_pct = None, 0.0
    amostra = min(len(df), 5000)
    subset = df.head(amostra)
    for c in candidatas:
        s = subset[c].dropna().astype(str)
        if s.empty:
            continue
        pct_num = (s.str.fullmatch(r"\d+").fillna(False).mean())
        if pct_num > melhor_pct:
            melhor, melhor_pct = c, pct_num
    return melhor if melhor_pct >= 0.50 else (candidatas[0] if candidatas else None)

def encontrar_coluna_apolice(df: pd.DataFrame) -> Optional[str]:
    norm_cols = {c: norm(c) for c in df.columns}
    ordenadas = sorted(df.columns, key=lambda c: rank_apolice_col(norm_cols[c]), reverse=True)
    if not ordenadas:
        return None
    top = rank_apolice_col(norm_cols[ordenadas[0]])
    candidatas = [c for c in ordenadas if rank_apolice_col(norm_cols[c]) >= max(0, top - 10)]
    return coluna_mais_numerica(df, candidatas)

def encontrar_coluna_endosso(df: pd.DataFrame) -> Optional[str]:
    # procura ‘nrEndosso’ (ou variações)
    for c in df.columns:
        n = norm(c)
        if "ENDOSSO" in n and any(k in n for k in ("NR", "NUM", "NUMERO", "")):
            return c
    # fallback por nome comum
    for cand in ("nrEndosso", "nrEndossoAssociado", "Nº Endosso"):
        if cand in df.columns:
            return cand
    return None
# ----------------------------------------------------


def extrair_zips_seg001_na_raiz():
    """Extrai SOMENTE zips CERC-SEG001* que estejam diretamente na raiz de DIR_BASE."""
    for z in DIR_BASE.iterdir():
        if z.is_file() and z.suffix.lower() == ".zip" and z.name.upper().startswith(SEG_ALVO):
            try:
                with zipfile.ZipFile(z, "r") as zz:
                    zz.extractall(DIR_BASE)
                print(f"🗜️  ZIP extraído: {z.name}")
            except Exception as e:
                print(f"⚠️  Falha ao extrair {z.name}: {e}")


def processar_par(recebidos: Path, retorno: Path) -> None:
    print("\n" + "─" * 100)
    print(f"📦 Lote: {base_key(recebidos)}")
    print(f"  • Recebidos: {recebidos.name}")
    print(f"  • Retorno  : {retorno.name}")

    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)

    # 1) Ler RETORNO e filtrar RECUSADOS
    df_ret = read_csv_multi(retorno, sep=SEP)
    col_status = encontrar_coluna_status(df_ret)
    if not col_status:
        print("❌ Coluna de situação não encontrada no RETORNO. Colunas:", list(df_ret.columns))
        return

    situ_norm = df_ret[col_status].map(norm)
    df_recusados = df_ret[situ_norm.isin({"RECUSADO", "REJEITADO", "NEGADO", "NAO APROVADO"})].copy()

    # Snapshot de apoio
    (PASTA_SAIDA / f"{retorno.stem}_RECUSADOS.csv").write_text(
        df_recusados.to_csv(sep=SEP, index=False, encoding="utf-8"), encoding="utf-8"
    )

    # Chaves no retorno
    col_apolice_ret = encontrar_coluna_apolice(df_recusados)
    col_endosso_ret = encontrar_coluna_endosso(df_recusados)
    if not col_apolice_ret:
        print("❌ RET sem coluna de Apólice. Colunas:", list(df_recusados.columns))
        return

    # Motivo de recusa (apoio)
    col_id_reg  = find_col(df_recusados, "ID", "REGIST") or find_col(df_recusados, "SEQUENC")
    col_msg_err = find_col(df_recusados, "MENSAG") or find_col(df_recusados, "ERRO")
    df_motivo = pd.DataFrame({
        "ID do registro": df_recusados[col_id_reg] if col_id_reg else "",
        "Situação": df_recusados[col_status],
        "Apolice": df_recusados[col_apolice_ret],
        "Endosso": (df_recusados[col_endosso_ret] if col_endosso_ret else ""),
        "Mensagem de erro": (df_recusados[col_msg_err] if col_msg_err else ""),
    })
    df_motivo.to_csv(PASTA_SAIDA / f"{retorno.stem}_MOTIVO_RECUSA.csv",
                     sep=SEP, index=False, encoding="utf-8")

    # Apólices/Endossos recusados (normalizados)
    ret_ap = df_recusados[col_apolice_ret].dropna().map(so_digitos)
    ap_set = set(ret_ap[ret_ap != ""].unique().tolist())

    ret_en = None
    if col_endosso_ret and col_endosso_ret in df_recusados.columns:
        ret_en_series = df_recusados[col_endosso_ret].dropna().map(so_digitos)
        if not ret_en_series.empty:
            ret_en = set(ret_en_series[ret_en_series != ""].unique().tolist())

    # 2) Ler RECEBIDOS
    df_rec = read_csv_multi(recebidos, sep=SEP)
    layout_original = list(df_rec.columns)

    col_apolice_rec = encontrar_coluna_apolice(df_rec) or "nrApolice"
    if col_apolice_rec not in df_rec.columns:
        print("❌ RECEBIDOS sem Apólice. Colunas:", list(df_rec.columns))
        return
    col_endosso_rec = encontrar_coluna_endosso(df_rec)
    col_seq_layout = find_col(df_rec, "SEQUENC", "ARQUIV") or "nrSequencialArquivo"

    # ordenação estável p/ preservar ordem
    df_rec = df_rec.reset_index(drop=False).rename(columns={"index": "__ordem__"})

    # critério: Apólice (e Endosso se existir em ambos)
    mask = df_rec[col_apolice_rec].map(so_digitos).isin(ap_set)
    if col_endosso_ret and col_endosso_rec:
        # somente casa endosso quando ele existe nos dois lados
        mask = mask & df_rec[col_endosso_rec].map(so_digitos).isin(ret_en or set())

    df_encontrados = df_rec[mask].copy().sort_values("__ordem__", kind="stable")

    # 3) Arquivo de validação (com sequência nova + guarda a original)
    df_valid = df_encontrados.copy()
    if col_seq_layout in df_valid.columns:
        df_valid = df_valid.rename(columns={col_seq_layout: "nrSequencialArquivo_original"})
    df_valid.insert(0, "nrSequencialArquivo", range(1, len(df_valid) + 1))

    cols_valid = list(df_valid.columns)
    for c in ["__ordem__"]:
        if c in cols_valid: cols_valid.remove(c)
    # garante que apólice apareça no começo da validação
    if col_apolice_rec in cols_valid:
        cols_valid.remove(col_apolice_rec)
        cols_valid = ["nrSequencialArquivo", col_apolice_rec] + cols_valid
    else:
        cols_valid = ["nrSequencialArquivo"] + cols_valid

    (PASTA_SAIDA / f"{recebidos.stem}_RECUSADOS_ENCONTRADOS.csv").write_text(
        df_valid[cols_valid].to_csv(sep=SEP, index=False, encoding="utf-8"), encoding="utf-8"
    )

    # 4) Arquivo de reprocesso com layout idêntico e sequência **NOVA (1..N)**
    df_reproc = df_encontrados.copy()
    df_reproc[col_seq_layout] = list(range(1, len(df_reproc) + 1))  # <<-- aqui é a mudança

    df_reproc = df_reproc.drop(columns="__ordem__", errors="ignore")
    for c in layout_original:
        if c not in df_reproc.columns:
            df_reproc[c] = ""
    df_reproc = df_reproc.reindex(columns=layout_original)

    arq_reproc = PASTA_SAIDA / recebidos.name
    df_reproc.to_csv(arq_reproc, sep=SEP, index=False, encoding="utf-8")

    # sanity check: cabeçalho idêntico
    df_check = pd.read_csv(arq_reproc, sep=SEP, nrows=0, dtype=str, encoding="utf-8", engine="python")
    if list(df_check.columns) != layout_original:
        raise SystemExit(f"❌ Cabeçalho diferente do original para {recebidos.name}")

    print(f"  • Linhas no retorno: {len(df_ret)} | Recusados: {len(df_recusados)}")
    print(f"  ✔ Validação : {recebidos.stem}_RECUSADOS_ENCONTRADOS.csv")
    print(f"  ✔ Reprocesso: {arq_reproc.name} (layout idêntico ao original)")
    print(f"  ✔ Motivo    : {retorno.stem}_MOTIVO_RECUSA.csv")


def main():
    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)

    # 0) Extrai apenas ZIPs CERC-SEG001 da RAIZ
    extrair_zips_seg001_na_raiz()

    # 1) Coleta SOMENTE CSVs CERC-SEG001 na RAIZ (sem subpastas)
    arquivos = [f for f in DIR_BASE.iterdir() if f.is_file() and f.suffix.lower() == ".csv" and f.name.upper().startswith(SEG_ALVO)]
    retornos: Dict[str, Path] = {}
    recebidos_por_base: Dict[str, List[Path]] = {}

    for f in arquivos:
        st = f.stem
        if st.endswith("_RECUSADOS_ENCONTRADOS") or st.endswith("_RECUSADOS") or st.endswith("_MOTIVO_RECUSA"):
            continue
        if "_ret" in st.lower():
            retornos[base_key(f)] = f
        else:
            recebidos_por_base.setdefault(base_key(f), []).append(f)

    if not recebidos_por_base:
        raise SystemExit("❌ Não encontrei CSVs de RECEBIDOS CERC-SEG001 na raiz da pasta.")

    total_pares = 0
    for base, lista_rec in sorted(recebidos_por_base.items()):
        ret = retornos.get(base)
        if not ret:
            print("\n" + "─" * 100)
            print(f"⚠️  Sem arquivo de RETORNO correspondente para: {base}")
            for r in lista_rec:
                print(f"   • {r.name}")
            continue
        for r in sorted(lista_rec):
            processar_par(r, ret)
            total_pares += 1

    print("\n" + "═" * 100)
    print(f"✅ Processamento finalizado. Pares processados: {total_pares}")
    print(f"📁 Pasta de saída: {PASTA_SAIDA}")

if __name__ == "__main__":
    main()
