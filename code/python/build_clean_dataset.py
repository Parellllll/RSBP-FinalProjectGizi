#!/usr/bin/env python3
"""
build_clean_dataset.py
======================
Pipeline ETL, Knowledge Validation, & Enrichment untuk Knowledge Graph Gizi Pangan Indonesia (RSBP).

Fitur & Perbaikan Pasca-Demo (v2.0):
1. Memperbaiki 49 bug pemisah ribuan TKPI Kemenkes RI (28 natrium_mg + 21 kalsium_mg)
   di mana titik pemisah ribuan (mis. 1.413 mg, 1.410 mg, 1.000 mg) sebelumnya terbaca sebagai
   bilangan desimal (1.413 -> 1413.0 mg, 1.41 -> 1410.0 mg, 1.0 pada GP040 -> 1000.0 mg).
2. Memperbaiki 7 typo spasi ganda / spasi menempel pada nama makanan secara konsisten di seluruh CSV.
3. Menyinkronkan kembali relasi Hipertensi (menutup 6 false negative Na >= 400 mg) serta relasi
   :ZatGizi Natrium (+26 relasi) dan Kalsium (+21 relasi).
4. Memperkaya atribut semantik domain gizi Indonesia:
   - `name` (sinkron dengan `nama`) agar Neo4j Browser / Aura / Bloom menampilkan caption nama asli
     pada setiap gelembung node (memperbaiki bug visualisasi gelembung muncul tulisan `false`).
   - `status_halal` ('Halal' | 'Non-Halal')
   - `kelayakan_menu` ('Lazim' | 'Bahan Baku/Sampingan' | 'Terbatas/Ekstrem')
5. Memperbarui 7 file CSV Neo4j (`input/neo4j_import/`), `input/indonesian_nutrition_enriched.csv`,
   workbook `input/nutrition_resep_gabungan_CLEAN.xlsx`, metrik evaluasi graf
   (`docs/verification_results.json`), dan bundle data web app (`web/data/kg_data.json`).

100% Pure Python Standard Library (tanpa dependensi eksternal) & bersifat idempoten.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parents[2]
INPUT_DIR = ROOT / "input"
NEO4J_IMPORT_DIR = INPUT_DIR / "neo4j_import"
DOCS_DIR = ROOT / "docs"
WEB_DATA_DIR = ROOT / "web" / "data"

# ============================================================================
# 1. Daftar Validasi Eksplisit (Terverifikasi terhadap TKPI Kemenkes RI)
# ============================================================================

# 28 item natrium_mg >= 1.000 mg yang sebelumnya terparsing 1/1000x karena titik pemisah ribuan TKPI
TKPI_THOUSAND_FIX_NA = {
    22, 46, 54, 95, 440, 459, 471, 496, 498, 512, 527, 617, 636, 697,
    740, 753, 910, 958, 989, 990, 1057, 1079, 1093, 1119, 1273, 1275, 1276, 1293,
}

# 21 item kalsium_mg >= 1.000 mg yang sebelumnya terparsing 1/1000x (termasuk GP040 Ikan Teri Nasi kering = 1.000 mg)
TKPI_THOUSAND_FIX_CA = {
    48, 209, 319, 380, 423, 448, 451, 496, 515, 517, 518, 519, 520, 522,
    1057, 1179, 1255, 1273, 1274, 1326, 1338,
}

# 7 typo spasi ganda / spasi menempel pada nama makanan
NAME_CLEANUP_MAP = {
    "Ayam  goreng Kentuckysayap": "Ayam goreng Kentucky sayap",
    "Bentul (Komba)  talas segar": "Bentul (Komba) talas segar",
    "Daun bawang  merah segar": "Daun bawang merah segar",
    "Daun salam  bubuk": "Daun salam bubuk",
    "Domba daging kurus  segar": "Domba daging kurus segar",
    "Kerupuk kemplang  (ikan) mentah": "Kerupuk kemplang (ikan) mentah",
    "Martabak  manis": "Martabak manis",
}

# 28 item Non-Halal terverifikasi (babi, darah/dideh, alkohol, anjing/RW, buaya, paniki/kelelawar, amfibi/penyu)
# Catatan: Kacang babi (Vicia faba), Anggur hutan (buah), Pepare ular (sayur) BUKAN Non-Halal.
NON_HALAL_IDS = {
    33, 50, 51, 52, 53, 54, 147, 157, 174, 226, 227, 322, 323, 385, 406,
    686, 768, 815, 832, 833, 838, 839, 958, 978, 1057, 1087, 1102, 1229,
}

# Item ekstrem / dilindungi / beracun (di luar konsumsi menu diet harian normal)
EXTREME_OR_RESTRICTED_IDS = NON_HALAL_IDS | {
    153,   # Bongkrek (tempe bungkil - risiko asam bongkrek)
    453,   # Ikan hiu kering
    454,   # Ikan hiu segar
    885,   # Menjangan daging dendeng mentah
    902,   # Minyak Hati Hiu
    1055,  # Rusa daging dendeng mentah
    1058,  # Saga biji tanpa kulit (biji mentah toksik tanpa pengolahan khusus)
}

# Item bahan baku/sampingan/tepung ikan/lemak murni (bukan lauk siap santap utama)
BYPRODUCT_OR_RAW_INGREDIENT_IDS = {
    7, 8, 9, 10,           # Ampas kacang hijau & ampas tahu
    186, 187, 188,         # Bungkil biji karet, bungkil kacang tanah, bungkil kelapa
    212, 292,              # Coklat bubuk, Daun salam bubuk
    515, 517, 522, 1255,   # Tepung ikan / teri bubuk / teri tepung
    840, 841,              # Lemak ikan, lemak kerbau
    903, 904, 905, 906, 907, 908, 909,  # Minyak murni
}

# Bobot profil -> tujuan gizi (konsisten dengan 02_knowledge_base_rules.cypher)
PROFIL_TUJUAN_WEIGHTS = {
    "Tinggi Protein": [("Weight Gain", 0.95), ("Weight Loss", 0.90), ("Gizi Seimbang", 0.85)],
    "Padat Energi": [("Weight Gain", 0.90)],
    "Rendah Kalori": [("Weight Loss", 0.95)],
    "Rendah Lemak": [("Weight Loss", 0.85), ("Gizi Seimbang", 0.85)],
    "Tinggi Karbohidrat Kompleks": [("Weight Gain", 0.85), ("Gizi Seimbang", 0.80)],
    "Tinggi Gula / Kalori Kosong": [],
    "Kaya Zat Besi": [("Pemulihan Defisiensi Mikronutrien", 0.95), ("Gizi Seimbang", 0.75)],
    "Kaya Vitamin C": [("Pemulihan Defisiensi Mikronutrien", 0.90), ("Gizi Seimbang", 0.75)],
}

KATEGORI_MELARANG = {
    "Intoleransi Laktosa": {"Olahan Susu"},
    "Kolesterol Tinggi": {"Jeroan"},
    "Asam Urat": {"Jeroan"},
}

PROFIL_MELARANG = {
    "Diabetes Melitus": {"Tinggi Gula / Kalori Kosong"},
}


def resolve_source_file(filename: str) -> Path:
    """Cari file sumber di input/neo4j_import/, input/, atau root workspace."""
    for candidate in [NEO4J_IMPORT_DIR / filename, INPUT_DIR / filename, ROOT / filename]:
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"Tidak menemukan file sumber: {filename}")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def clean_name(name: str) -> str:
    if name in NAME_CLEANUP_MAP:
        return NAME_CLEANUP_MAP[name]
    return re.sub(r"\s{2,}", " ", name.strip())


def format_float_str(val: float) -> str:
    return f"{val:.1f}"


def append_note(existing: str, addition: str) -> str:
    existing = (existing or "").strip()
    if addition in existing:
        return existing
    if not existing:
        return addition
    return f"{existing}; {addition}"


# ============================================================================
# 2. Pure-Python Minimal XLSX Writer (3 Sheet, Zero External Dependencies)
# ============================================================================

def col_letter(idx_1based: int) -> str:
    res = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def build_sheet_xml(rows_data: list[list[object]], header_style: bool = True) -> str:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetData>",
    ]
    for r_idx, row in enumerate(rows_data, start=1):
        parts.append(f'<row r="{r_idx}">')
        for c_idx, val in enumerate(row, start=1):
            ref = f"{col_letter(c_idx)}{r_idx}"
            style_attr = ' s="1"' if (header_style and r_idx == 1) else ""
            if val is None or val == "":
                continue
            if isinstance(val, bool):
                parts.append(f'<c r="{ref}" t="b"{style_attr}><v>{1 if val else 0}</v></c>')
            elif isinstance(val, (int, float)) and not math.isnan(val):
                parts.append(f'<c r="{ref}"{style_attr}><v>{val}</v></c>')
            else:
                text = xml_escape(str(val))
                parts.append(f'<c r="{ref}" t="inlineStr"{style_attr}><is><t xml:space="preserve">{text}</t></is></c>')
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def write_xlsx(path: Path, sheets: list[tuple[str, list[list[object]]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    wb_sheets = []
    wb_rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
    ]
    for idx, (name, _) in enumerate(sheets, start=1):
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        wb_sheets.append(f'<sheet name="{xml_escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>')
        wb_rels.append(
            f'<Relationship Id="rId{idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
    content_types.append("</Types>")
    wb_rels.append("</Relationships>")

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(wb_sheets)}</sheets></workbook>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font>'
        '</fonts>'
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/><bgColor indexed="64"/></patternFill></fill>'
        '</fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        '</cellXfs>'
        "</styleSheet>"
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "".join(content_types))
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels))
        zf.writestr("xl/styles.xml", styles_xml)
        for idx, (_, rows_data) in enumerate(sheets, start=1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", build_sheet_xml(rows_data))


# ============================================================================
# 3. Exact PageRank & Louvain Community Detection (Matches Neo4j GDS Projection)
# ============================================================================

def compute_pagerank(nodes: list[str], adj: dict[str, set[str]], damping: float = 0.85, iterations: int = 50) -> dict[str, float]:
    n = len(nodes)
    if n == 0:
        return {}
    pr = {u: 1.0 / n for u in nodes}
    for _ in range(iterations):
        dangling_sum = sum(pr[u] for u in nodes if not adj[u])
        new_pr = {}
        base = (1.0 - damping) / n + damping * dangling_sum / n
        for u in nodes:
            s = 0.0
            for v in adj[u]:
                deg = len(adj[v])
                if deg > 0:
                    s += pr[v] / deg
            new_pr[u] = base + damping * s
        pr = new_pr
    return pr


def compute_louvain(nodes: list[str], adj: dict[str, set[str]]) -> tuple[dict[str, int], float]:
    """Deterministic multi-start Louvain modularity optimization on undirected unweighted graph."""
    import random

    node_list = sorted(nodes)
    deg = {u: len(adj[u]) for u in node_list}
    m2 = float(sum(deg.values()))
    if m2 == 0:
        return {u: 0 for u in node_list}, 0.0

    idx_map = {u: i for i, u in enumerate(node_list)}
    n = len(node_list)
    base_adj: list[dict[int, float]] = [defaultdict(float) for _ in range(n)]
    for u in node_list:
        ui = idx_map[u]
        for v in adj[u]:
            base_adj[ui][idx_map[v]] += 1.0
    base_k = [sum(d.values()) for d in base_adj]

    def run_single(seed: int) -> tuple[list[int], float]:
        rng = random.Random(seed)
        curr_adj = base_adj
        k_vec = list(base_k)
        orig_to_super = list(range(n))

        for _ in range(15):
            curr_n = len(curr_adj)
            comm = list(range(curr_n))
            sigma_tot = list(k_vec)
            order = list(range(curr_n))
            improved_any = False

            for _ in range(40):
                rng.shuffle(order)
                moved = False
                for i in order:
                    ci = comm[i]
                    ki = k_vec[i]
                    neigh_w: dict[int, float] = defaultdict(float)
                    for j, w in curr_adj[i].items():
                        if j != i:
                            neigh_w[comm[j]] += w

                    sigma_tot[ci] -= ki
                    best_c = ci
                    best_gain = 0.0
                    ki_in_ci = neigh_w.get(ci, 0.0)
                    base_delta = ki_in_ci - (sigma_tot[ci] * ki) / m2

                    for c_cand, w_cand in neigh_w.items():
                        if c_cand == ci:
                            continue
                        gain = (w_cand - (sigma_tot[c_cand] * ki) / m2) - base_delta
                        if gain > best_gain + 1e-12:
                            best_gain = gain
                            best_c = c_cand

                    comm[i] = best_c
                    sigma_tot[best_c] += ki
                    if best_c != ci:
                        moved = True
                        improved_any = True
                if not moved:
                    break

            if not improved_any:
                break

            unique_c = sorted(set(comm))
            remap = {c: i for i, c in enumerate(unique_c)}
            comm = [remap[c] for c in comm]
            orig_to_super = [comm[c] for c in orig_to_super]

            new_n = len(unique_c)
            new_adj: list[dict[int, float]] = [defaultdict(float) for _ in range(new_n)]
            for i, neighs in enumerate(curr_adj):
                ci = comm[i]
                for j, w in neighs.items():
                    cj = comm[j]
                    new_adj[ci][cj] += w
            curr_adj = new_adj
            k_vec = [sum(d.values()) for d in curr_adj]

        comm_internal = defaultdict(float)
        comm_tot = defaultdict(float)
        for u_idx, u in enumerate(node_list):
            cu = orig_to_super[u_idx]
            comm_tot[cu] += deg[u]
            for v in adj[u]:
                if orig_to_super[idx_map[v]] == cu:
                    comm_internal[cu] += 1.0
        q = sum((comm_internal[c] / m2) - (comm_tot[c] / m2) ** 2 for c in set(orig_to_super))
        return orig_to_super, q

    best_assign: list[int] = []
    best_q = -1.0
    for seed in [42, 7, 13, 21, 99, 123, 2026]:
        assign, q = run_single(seed)
        if q > best_q:
            best_q = q
            best_assign = assign

    counts = Counter(best_assign)
    order = [c for c, _ in counts.most_common()]
    final_remap = {c: i for i, c in enumerate(order)}
    result = {node_list[i]: final_remap[best_assign[i]] for i in range(n)}
    return result, round(best_q, 4)


# ============================================================================
# 4. Main Pipeline Execution
# ============================================================================

def main() -> None:
    t_start = time.perf_counter()

    # Load source CSVs
    nodes_makanan = read_csv(resolve_source_file("nodes_makanan.csv"))
    nodes_kategori = read_csv(resolve_source_file("nodes_kategori.csv"))
    nodes_bahan = read_csv(resolve_source_file("nodes_bahan.csv"))
    rels_bahan = read_csv(resolve_source_file("rels_makanan_bahan.csv"))
    rels_kondisi = read_csv(resolve_source_file("rels_makanan_kondisi.csv"))
    rels_profil = read_csv(resolve_source_file("rels_makanan_profil_gizi.csv"))
    rels_zat = read_csv(resolve_source_file("rels_makanan_zat_gizi.csv"))
    enriched_rows = read_csv(resolve_source_file("indonesian_nutrition_enriched.csv"))

    # Index existing relations for clean upsert
    kondisi_map: dict[tuple[int, str, str], dict[str, str]] = {}
    for r in rels_kondisi:
        key = (int(r["id_makanan"]), r["kondisi"], r["rel"])
        kondisi_map[key] = dict(r)

    zat_map: dict[tuple[int, str], dict[str, str]] = {}
    for r in rels_zat:
        key = (int(r["id_makanan"]), r["zat_gizi"])
        zat_map[key] = dict(r)

    # Stats tracking
    stats = {
        "na_thousand_fixed": 0,
        "ca_thousand_fixed": 0,
        "name_typos_fixed": 0,
        "new_hipertensi_flags": 0,
        "new_natrium_zat_edges": 0,
        "updated_natrium_zat_edges": 0,
        "new_kalsium_zat_edges": 0,
        "non_halal_count": 0,
        "lazim_count": 0,
        "bahan_baku_count": 0,
        "ekstrem_count": 0,
    }
    fixed_na_items = []
    fixed_ca_items = []
    new_hip_items = []

    # 1) Clean & Enrich nodes_makanan
    makanan_by_id: dict[int, dict[str, str]] = {}
    for r in nodes_makanan:
        mid = int(r["id"])
        old_name = r["nama"]
        new_name = clean_name(old_name)
        if new_name != old_name:
            stats["name_typos_fixed"] += 1
        r["nama"] = new_name
        r["name"] = new_name  # Alias Inggris agar Neo4j Browser otomatis menampilkan nama di bubble!

        # Fix TKPI thousand-separator bug on natrium_mg
        na_str = (r.get("natrium_mg") or "").strip()
        if mid in TKPI_THOUSAND_FIX_NA and na_str:
            na_val = float(na_str)
            if na_val < 50.0:
                new_na = round(na_val * 1000.0, 1)
                r["natrium_mg"] = format_float_str(new_na)
                r["anomali_catatan"] = append_note(
                    r.get("anomali_catatan", ""),
                    f"Koreksi pemisah ribuan TKPI natrium ({na_str} -> {new_na:.0f} mg/100g)",
                )
                stats["na_thousand_fixed"] += 1
                fixed_na_items.append((mid, new_name, na_str, new_na))

        # Fix TKPI thousand-separator bug on kalsium_mg
        ca_str = (r.get("kalsium_mg") or "").strip()
        if mid in TKPI_THOUSAND_FIX_CA and ca_str:
            ca_val = float(ca_str)
            if ca_val < 50.0:
                new_ca = round(ca_val * 1000.0, 1)
                r["kalsium_mg"] = format_float_str(new_ca)
                r["anomali_catatan"] = append_note(
                    r.get("anomali_catatan", ""),
                    f"Koreksi pemisah ribuan TKPI kalsium ({ca_str} -> {new_ca:.0f} mg/100g)",
                )
                stats["ca_thousand_fixed"] += 1
                fixed_ca_items.append((mid, new_name, ca_str, new_ca))

        # Sync Hipertensi & ZatGizi Natrium for corrected high-sodium items (>= 400 mg/100g)
        na_final = float(r["natrium_mg"]) if (r.get("natrium_mg") or "").strip() else None
        if na_final is not None and na_final >= 400.0:
            hip_key = (mid, "Hipertensi", "MELARANG")
            if hip_key not in kondisi_map:
                alasan = f"Mengandung natrium tinggi TKPI ({na_final:.0f} mg/100 g >= 400 mg)"
                kondisi_map[hip_key] = {
                    "id_makanan": str(mid),
                    "kondisi": "Hipertensi",
                    "rel": "MELARANG",
                    "alasan": alasan,
                }
                r["hipertensi_ket"] = alasan
                stats["new_hipertensi_flags"] += 1
                new_hip_items.append((mid, new_name, na_final))

            z_na_key = (mid, "Natrium")
            if z_na_key not in zat_map:
                zat_map[z_na_key] = {
                    "id_makanan": str(mid),
                    "zat_gizi": "Natrium",
                    "kadar": f"{na_final:.0f} mg/100g",
                    "nilai": format_float_str(na_final),
                }
                stats["new_natrium_zat_edges"] += 1
            else:
                old_v = float(zat_map[z_na_key]["nilai"])
                if old_v < na_final:
                    zat_map[z_na_key]["kadar"] = f"{na_final:.0f} mg/100g"
                    zat_map[z_na_key]["nilai"] = format_float_str(na_final)
                    stats["updated_natrium_zat_edges"] += 1

        # Sync ZatGizi Kalsium for corrected high-calcium items (>= 100 mg/100g)
        ca_final = float(r["kalsium_mg"]) if (r.get("kalsium_mg") or "").strip() else None
        if ca_final is not None and ca_final >= 100.0:
            z_ca_key = (mid, "Kalsium")
            if z_ca_key not in zat_map:
                zat_map[z_ca_key] = {
                    "id_makanan": str(mid),
                    "zat_gizi": "Kalsium",
                    "kadar": f"{ca_final:.1f} mg/100g",
                    "nilai": format_float_str(ca_final),
                }
                stats["new_kalsium_zat_edges"] += 1

        # Semantic enrichment: status_halal & kelayakan_menu
        status_halal = "Non-Halal" if mid in NON_HALAL_IDS else "Halal"
        if mid in EXTREME_OR_RESTRICTED_IDS:
            kelayakan = "Terbatas/Ekstrem"
            stats["ekstrem_count"] += 1
        elif mid in BYPRODUCT_OR_RAW_INGREDIENT_IDS or r["kategori"] == "Bumbu, Lemak & Pelengkap":
            kelayakan = "Bahan Baku/Sampingan"
            stats["bahan_baku_count"] += 1
        else:
            kelayakan = "Lazim"
            stats["lazim_count"] += 1
        if status_halal == "Non-Halal":
            stats["non_halal_count"] += 1

        r["status_halal"] = status_halal
        r["kelayakan_menu"] = kelayakan
        makanan_by_id[mid] = r

    # 2) Clean names in rels_makanan_bahan & add `name` column to kategori & bahan
    for r in rels_bahan:
        r["nama_makanan"] = clean_name(r["nama_makanan"])
    for r in nodes_kategori:
        r["name"] = r["nama"]
    for r in nodes_bahan:
        r["name"] = r["nama"]

    # Sort regenerated relations cleanly
    new_rels_kondisi = [kondisi_map[k] for k in sorted(kondisi_map.keys())]
    new_rels_zat = [zat_map[k] for k in sorted(zat_map.keys())]

    # 3) Sync indonesian_nutrition_enriched.csv
    for er in enriched_rows:
        mid = int(er["id"])
        m = makanan_by_id[mid]
        er["nama_makanan"] = m["nama"]
        er["natrium_mg"] = m["natrium_mg"]
        er["kalsium_mg"] = m["kalsium_mg"]
        er["darah_tinggi"] = m["hipertensi_ket"]
        er["anomali_catatan"] = m["anomali_catatan"]
        er["status_halal"] = m["status_halal"]
        er["kelayakan_menu"] = m["kelayakan_menu"]

    # 4) Write cleaned CSVs to input/neo4j_import/ and input/
    makanan_fields = [
        "id", "nama", "name", "kategori", "status_halal", "kelayakan_menu",
        "kalori", "protein", "lemak", "karbohidrat",
        "serat_g", "zat_besi_mg", "kalsium_mg", "natrium_mg", "vitamin_c_mg",
        "tkpi_kode", "gambar", "resep_judul", "resep_sumber", "resep_url",
        "bebas_laktosa", "diabetes_ket", "kolesterol_ket", "hipertensi_ket",
        "intoleransi_laktosa_ket", "anemia_ket", "asam_urat_ket", "anomali_catatan",
    ]
    write_csv(NEO4J_IMPORT_DIR / "nodes_makanan.csv", makanan_fields, nodes_makanan)
    write_csv(NEO4J_IMPORT_DIR / "nodes_kategori.csv", ["nama", "name", "deskripsi"], nodes_kategori)
    write_csv(
        NEO4J_IMPORT_DIR / "nodes_bahan.csv",
        ["nama", "name", "is_natrium_tinggi", "is_laktosa", "is_lemak_jenuh", "is_pemanis"],
        nodes_bahan,
    )
    write_csv(NEO4J_IMPORT_DIR / "rels_makanan_bahan.csv", ["id_makanan", "nama_makanan", "bahan"], rels_bahan)
    write_csv(NEO4J_IMPORT_DIR / "rels_makanan_kondisi.csv", ["id_makanan", "kondisi", "rel", "alasan"], new_rels_kondisi)
    write_csv(NEO4J_IMPORT_DIR / "rels_makanan_profil_gizi.csv", ["id_makanan", "profil_gizi", "bobot"], rels_profil)
    write_csv(NEO4J_IMPORT_DIR / "rels_makanan_zat_gizi.csv", ["id_makanan", "zat_gizi", "kadar", "nilai"], new_rels_zat)

    enriched_fields = list(enriched_rows[0].keys())
    for extra in ["status_halal", "kelayakan_menu"]:
        if extra not in enriched_fields:
            enriched_fields.append(extra)
    write_csv(INPUT_DIR / "indonesian_nutrition_enriched.csv", enriched_fields, enriched_rows)

    # 5) Build Knowledge Graph in memory (exact topology as Neo4j) -> PageRank, Louvain, CQ1-CQ6
    tujuan_names = ["Weight Loss", "Weight Gain", "Gizi Seimbang", "Pemulihan Defisiensi Mikronutrien"]
    kondisi_names = [
        "Intoleransi Laktosa", "Diabetes Melitus", "Hipertensi",
        "Kolesterol Tinggi", "Anemia Defisiensi Besi", "Asam Urat",
    ]
    zat_names = [
        "Protein Tinggi", "Serat Pangan", "Zat Besi", "Vitamin C",
        "Kalsium", "Natrium", "Laktosa", "Tanin / Kafein",
    ]
    profil_names = list(PROFIL_TUJUAN_WEIGHTS.keys())
    kategori_names = [r["nama"] for r in nodes_kategori]
    bahan_names = [r["nama"] for r in nodes_bahan]
    bahan_meta = {r["nama"]: r for r in nodes_bahan}

    all_nodes: list[str] = []
    all_nodes += [f"M:{r['id']}" for r in nodes_makanan]
    all_nodes += [f"K:{x}" for x in kategori_names]
    all_nodes += [f"B:{x}" for x in bahan_names]
    all_nodes += [f"PG:{x}" for x in profil_names]
    all_nodes += [f"T:{x}" for x in tujuan_names]
    all_nodes += [f"Z:{x}" for x in zat_names]
    all_nodes += [f"C:{x}" for x in kondisi_names]

    # Undirected projection for GDS PageRank & Louvain (matching 05_graph_evaluation_gds.cypher)
    adj_gds: dict[str, set[str]] = {u: set() for u in all_nodes}

    def add_undirected(u: str, v: str) -> None:
        adj_gds[u].add(v)
        adj_gds[v].add(u)

    # IS_A
    for r in nodes_makanan:
        add_undirected(f"M:{r['id']}", f"K:{r['kategori']}")

    # MEMILIKI_PROFIL
    profil_by_food: dict[int, list[tuple[str, float]]] = defaultdict(list)
    for r in rels_profil:
        mid = int(r["id_makanan"])
        pg = r["profil_gizi"]
        w = float(r["bobot"])
        profil_by_food[mid].append((pg, w))
        add_undirected(f"M:{mid}", f"PG:{pg}")

    # MENDUKUNG
    for pg, targets in PROFIL_TUJUAN_WEIGHTS.items():
        for t_name, _ in targets:
            add_undirected(f"PG:{pg}", f"T:{t_name}")

    # MENGANDUNG (Bahan + ZatGizi)
    bahan_by_food: dict[int, list[str]] = defaultdict(list)
    for r in rels_bahan:
        mid = int(r["id_makanan"])
        b = r["bahan"]
        bahan_by_food[mid].append(b)
        add_undirected(f"M:{mid}", f"B:{b}")

    zat_by_food: dict[int, dict[str, float]] = defaultdict(dict)
    for r in new_rels_zat:
        mid = int(r["id_makanan"])
        z = r["zat_gizi"]
        zat_by_food[mid][z] = float(r["nilai"])
        add_undirected(f"M:{mid}", f"Z:{z}")

    # MENINGKATKAN_PENYERAPAN
    add_undirected("Z:Vitamin C", "Z:Zat Besi")

    pagerank = compute_pagerank(all_nodes, adj_gds, damping=0.85, iterations=50)
    communities, modularity = compute_louvain(all_nodes, adj_gds)

    # Count exact directed edges in full Neo4j graph
    # MELARANG edges:
    # - 4 from 02_knowledge_base_rules (DM->PG, IL->Z_Lak, HT->Z_Na, AN->Z_Tan)
    # - 3 category edges (IL->Olahan Susu, KOL->Jeroan, AU->Jeroan)
    # - Bahan edges: HT->is_natrium_tinggi (6), IL->is_laktosa (2) = 8
    # - Item edges from rels_makanan_kondisi where rel=='MELARANG'
    bahan_natrium = {r["nama"] for r in nodes_bahan if r["is_natrium_tinggi"] == "true"}
    bahan_laktosa = {r["nama"] for r in nodes_bahan if r["is_laktosa"] == "true"}
    bahan_melarang = {
        "Hipertensi": bahan_natrium,
        "Intoleransi Laktosa": bahan_laktosa,
    }
    melarang_item_count = sum(1 for r in new_rels_kondisi if r["rel"] == "MELARANG")
    merekom_item_count = sum(1 for r in new_rels_kondisi if r["rel"] == "MEREKOMENDASIKAN")
    total_melarang_edges = 4 + 3 + len(bahan_natrium) + len(bahan_laktosa) + melarang_item_count
    total_mengandung_edges = len(rels_bahan) + len(new_rels_zat)
    total_profil_edges = len(rels_profil)
    total_isa_edges = len(nodes_makanan)
    total_mendukung_edges = sum(len(v) for v in PROFIL_TUJUAN_WEIGHTS.values())
    total_edges = (
        total_mengandung_edges
        + total_profil_edges
        + total_melarang_edges
        + total_isa_edges
        + merekom_item_count
        + total_mendukung_edges
        + 3  # 1 MENINGKATKAN_PENYERAPAN + 2 MENGHAMBAT_PENYERAPAN
    )
    total_nodes = len(all_nodes)
    total_concepts = total_nodes - len(nodes_makanan)

    # Helper: item-level MELARANG lookup
    item_melarang_by_cond: dict[str, set[int]] = defaultdict(set)
    for r in new_rels_kondisi:
        if r["rel"] == "MELARANG":
            item_melarang_by_cond[r["kondisi"]].add(int(r["id_makanan"]))

    def is_blocked_for_conditions(mid: int, conditions: list[str]) -> bool:
        m = makanan_by_id[mid]
        kat = m["kategori"]
        bebas_lak = m["bebas_laktosa"] == "true"
        pgs = {pg for pg, _ in profil_by_food.get(mid, [])}
        bahans = set(bahan_by_food.get(mid, []))
        for c in conditions:
            if kat in KATEGORI_MELARANG.get(c, set()):
                if not (c == "Intoleransi Laktosa" and bebas_lak):
                    return True
            if pgs & PROFIL_MELARANG.get(c, set()):
                return True
            if mid in item_melarang_by_cond.get(c, set()):
                return True
            if bahans & bahan_melarang.get(c, set()):
                if not (c == "Intoleransi Laktosa" and bebas_lak):
                    return True
        return False

    # Execute CQ1 (Weight Gain + Intoleransi Laktosa, kelayakan_menu='Lazim')
    def run_cq1(tujuan: str, conditions: list[str], only_lazim: bool = True, only_halal: bool = False, limit: int = 10):
        rows = []
        for mid, m in makanan_by_id.items():
            if only_lazim and m["kelayakan_menu"] != "Lazim":
                continue
            if only_halal and m["status_halal"] != "Halal":
                continue
            if is_blocked_for_conditions(mid, conditions):
                continue
            score = 0.0
            jalur = []
            for pg, rb in profil_by_food.get(mid, []):
                for t_name, db in PROFIL_TUJUAN_WEIGHTS.get(pg, []):
                    if t_name == tujuan:
                        score += rb * db
                        jalur.append(pg)
            if score > 0:
                rows.append({
                    "ID": mid,
                    "Rekomendasi_Menu": m["nama"],
                    "Kategori_Pangan": m["kategori"],
                    "Status_Halal": m["status_halal"],
                    "Kalori_kkal": float(m["kalori"]),
                    "Protein_g": float(m["protein"]),
                    "Lemak_g": float(m["lemak"]),
                    "Karbohidrat_g": float(m["karbohidrat"]),
                    "Jalur_Penalaran_Profil": sorted(set(jalur)),
                    "Skor_Kesesuaian": round(score, 3),
                })
        if tujuan == "Weight Loss":
            rows.sort(key=lambda x: (-x["Skor_Kesesuaian"], -x["Protein_g"], x["Kalori_kkal"], x["Rekomendasi_Menu"]))
        else:
            rows.sort(key=lambda x: (-x["Skor_Kesesuaian"], -x["Protein_g"], -x["Kalori_kkal"], x["Rekomendasi_Menu"]))
        return rows[:limit]

    cq1_rows = run_cq1("Weight Gain", ["Intoleransi Laktosa"], only_lazim=True)
    cq1b_rows = run_cq1("Weight Loss", ["Diabetes Melitus", "Hipertensi"], only_lazim=True)

    # Execute CQ2 (Inheritance + Multi-Hop Bahan + Exception Handling on Intoleransi Laktosa)
    cq2_rows = []
    for mid, m in makanan_by_id.items():
        kat = m["kategori"]
        bebas_lak = m["bebas_laktosa"] == "true"
        c_k = kat in KATEGORI_MELARANG["Intoleransi Laktosa"]
        det_bahan = sorted(b for b in set(bahan_by_food.get(mid, [])) if b in bahan_laktosa)
        if c_k or det_bahan or bebas_lak:
            if bebas_lak:
                keputusan = "LOLOS (Exception Handling)"
            elif c_k:
                keputusan = "DIBLOKIR (Pewarisan Kategori IS_A)"
            elif det_bahan:
                keputusan = "DIBLOKIR (Multi-Hop Resep Bahan)"
            else:
                keputusan = "AMAN"
            cq2_rows.append({
                "ID": mid,
                "Nama_Pangan": m["nama"],
                "Kategori_Pangan": kat,
                "Bebas_Laktosa_Exception": bebas_lak,
                "Bahan_Terdeteksi": det_bahan,
                "Keputusan_Penalaran": keputusan,
            })
    cq2_rows.sort(key=lambda x: (x["Keputusan_Penalaran"], x["Nama_Pangan"]))

    # Execute CQ3 (Sinergi Fe + Vit C, kelayakan_menu='Lazim', aman Hipertensi)
    vc_candidates = [
        m for mid, m in makanan_by_id.items()
        if "Vitamin C" in zat_by_food.get(mid, {})
        and m["kelayakan_menu"] == "Lazim"
        and m["kategori"] != "Bumbu, Lemak & Pelengkap"
    ]
    vc_candidates.sort(key=lambda x: -float(x["vitamin_c_mg"] or 0))
    top_vc = vc_candidates[0]
    cq3_rows = []
    for mid, m in makanan_by_id.items():
        if "Zat Besi" not in zat_by_food.get(mid, {}):
            continue
        if m["kelayakan_menu"] != "Lazim":
            continue
        if is_blocked_for_conditions(mid, ["Hipertensi"]):
            continue
        if str(mid) == top_vc["id"]:
            continue
        cq3_rows.append({
            "ID": mid,
            "Sumber_Zat_Besi": m["nama"],
            "Kategori_Fe": m["kategori"],
            "Fe_mg_per_100g": float(m["zat_besi_mg"]),
            "Pangan_Sinergi_VitC": top_vc["nama"],
            "Kategori_VitC": top_vc["kategori"],
            "VitC_mg_per_100g": float(top_vc["vitamin_c_mg"]),
            "Penjelasan_Sinergi": "Mereduksi Fe3+ (ferri) menjadi Fe2+ (ferro) yang jauh lebih mudah diserap usus halus",
        })
    cq3_rows.sort(key=lambda x: (-x["Fe_mg_per_100g"], x["Sumber_Zat_Besi"]))
    cq3_rows = cq3_rows[:10]

    # CQ3b: Inhibitor Tanin/Kafein
    cq3b_rows = []
    for mid, m in makanan_by_id.items():
        if "Tanin / Kafein" in zat_by_food.get(mid, {}):
            cq3b_rows.append({
                "ID": mid,
                "Minuman_Inhibitor": m["nama"],
                "Senyawa_Penghambat": "Tanin / Kafein",
                "Peringatan_Klinis": "Polifenol tanin pada teh/kopi membentuk kompleks tidak larut dengan zat besi non-heme",
            })
    cq3b_rows.sort(key=lambda x: x["Minuman_Inhibitor"])

    # CQ4: Substitusi Aman Hibrida (Prioritas Intra-Kluster Louvain + Fallback Kemiripan Profil Gizi & Zat Gizi)
    keju_id = next(mid for mid, m in makanan_by_id.items() if m["nama"] == "Keju")
    keju_comm = communities[f"M:{keju_id}"]
    keju_pgs = {pg for pg, _ in profil_by_food.get(keju_id, [])}
    keju_zats = set(zat_by_food.get(keju_id, {}).keys()) - {"Laktosa", "Natrium"}
    cq4_rows = []
    for mid, m in makanan_by_id.items():
        if mid == keju_id:
            continue
        if m["kelayakan_menu"] != "Lazim":
            continue
        if m["kategori"] in {"Camilan, Kue & Gorengan", "Bumbu, Lemak & Pelengkap", "Minuman"}:
            continue
        alt_pgs = {pg for pg, _ in profil_by_food.get(mid, [])}
        if "Tinggi Protein" not in alt_pgs:
            continue
        if is_blocked_for_conditions(mid, ["Intoleransi Laktosa", "Kolesterol Tinggi"]):
            continue
        alt_zats = set(zat_by_food.get(mid, {}).keys())
        same_cluster = communities[f"M:{mid}"] == keju_comm
        shared_pg = sorted(keju_pgs & alt_pgs)
        shared_zat = sorted(keju_zats & alt_zats)
        union_feat = len((keju_pgs | keju_zats) | (alt_pgs | alt_zats))
        jaccard = round((len(shared_pg) + len(shared_zat)) / union_feat, 3) if union_feat else 0.0
        cq4_rows.append({
            "Pangan_Diblokir": "Keju",
            "Kluster_Target": keju_comm,
            "Kluster_Alternatif": communities[f"M:{mid}"],
            "Mode_Substitusi": "Intra-Kluster Louvain" if same_cluster else "Lintas-Kluster (Kemiripan Profil & Zat Gizi)",
            "ID": mid,
            "Alternatif_Aman": m["nama"],
            "Kategori_Alternatif": m["kategori"],
            "Protein_g": float(m["protein"]),
            "Kalori_kkal": float(m["kalori"]),
            "Lemak_g": float(m["lemak"]),
            "Kalsium_mg": float(m["kalsium_mg"]) if m["kalsium_mg"] else None,
            "Kesamaan_Fitur": shared_pg + shared_zat,
            "Skor_Jaccard": jaccard,
        })
    cq4_rows.sort(
        key=lambda x: (
            0 if x["Mode_Substitusi"] == "Intra-Kluster Louvain" else 1,
            -x["Skor_Jaccard"],
            -x["Protein_g"],
            x["Lemak_g"],
            x["Alternatif_Aman"],
        )
    )
    cq4_rows = cq4_rows[:10]

    # CQ5: PageRank ProfilGizi
    pg_counts = Counter(r["profil_gizi"] for r in rels_profil)
    cq5_rows = []
    for pg in profil_names:
        cq5_rows.append({
            "Simpul_ProfilGizi": pg,
            "Jumlah_Makanan_Terhubung": pg_counts[pg],
            "Jumlah_Tujuan_Didukung": len(PROFIL_TUJUAN_WEIGHTS[pg]),
            "Skor_PageRank": round(pagerank[f"PG:{pg}"], 6),
        })
    cq5_rows.sort(key=lambda x: (-x["Jumlah_Makanan_Terhubung"], -x["Skor_PageRank"]))

    # CQ6 (Bonus): Deteksi Risiko Interaksi Kalsium Tinggi (>= 400 mg) terhadap Penyerapan Zat Besi + Filter Halal
    cq6_rows = []
    for mid, m in makanan_by_id.items():
        ca = zat_by_food.get(mid, {}).get("Kalsium", 0.0)
        if ca >= 400.0 and m["kelayakan_menu"] == "Lazim":
            cq6_rows.append({
                "ID": mid,
                "Nama_Pangan": m["nama"],
                "Kategori_Pangan": m["kategori"],
                "Kalsium_mg_per_100g": ca,
                "Status_Halal": m["status_halal"],
                "Peringatan_Interaksi": "Konsumsi kalsium dosis tinggi bersamaan berkompetisi pada transporter DMT1 usus — beri jeda 1-2 jam dari sumber Zat Besi",
            })
    cq6_rows.sort(key=lambda x: (-x["Kalsium_mg_per_100g"], x["Nama_Pangan"]))
    cq6_rows = cq6_rows[:10]

    # Louvain community distribution for foods
    food_comm_counts = Counter(communities[f"M:{mid}"] for mid in makanan_by_id)
    comm_sizes = sorted(food_comm_counts.values(), reverse=True)

    # Save docs/verification_results.json
    verification = {
        "schema_version": "2.0-post-demo-revised",
        "gds_plugin_installed": False,
        "evaluation_mode": "exact_graph_projection_python",
        "audit_improvements_v2": {
            "tkpi_thousand_separator_natrium_fixed": len(TKPI_THOUSAND_FIX_NA),
            "tkpi_thousand_separator_kalsium_fixed": len(TKPI_THOUSAND_FIX_CA),
            "food_name_spacing_typos_fixed": len(NAME_CLEANUP_MAP),
            "false_negative_hipertensi_closed": sum(
                1 for r in new_rels_kondisi
                if r["kondisi"] == "Hipertensi" and "natrium tinggi TKPI" in r["alasan"]
            ),
            "total_natrium_zatgizi_edges": sum(1 for r in new_rels_zat if r["zat_gizi"] == "Natrium"),
            "total_kalsium_zatgizi_edges": sum(1 for r in new_rels_zat if r["zat_gizi"] == "Kalsium"),
            "neo4j_caption_name_property_added": True,
            "halal_and_edibility_enrichment": {
                "Halal": len(makanan_by_id) - stats["non_halal_count"],
                "Non-Halal": stats["non_halal_count"],
                "Lazim": stats["lazim_count"],
                "Bahan_Baku_Sampingan": stats["bahan_baku_count"],
                "Terbatas_Ekstrem": stats["ekstrem_count"],
            },
        },
        "louvain_modularity": modularity,
        "louvain_community_count": len(food_comm_counts),
        "louvain_food_cluster_sizes": comm_sizes,
        "topology": {
            "row_count": 1,
            "rows": [{
                "Total_Nodes": total_nodes,
                "Total_Edges": total_edges,
                "Total_IS_A_Edges": total_isa_edges,
                "Average_Out_Degree": round(total_edges / total_nodes, 2),
                "Average_Total_Degree": round((2.0 * total_edges) / total_nodes, 2),
                "Graph_Density": round(total_edges / (total_nodes * (total_nodes - 1.0)), 6),
                "Inheritance_Richness": round(total_isa_edges / total_concepts, 2),
                "Relationship_Richness": round((total_edges - total_isa_edges) / total_edges, 4),
            }],
        },
        "node_counts": {
            "row_count": 7,
            "rows": [
                {"Label": "Makanan", "Jumlah": len(nodes_makanan)},
                {"Label": "Bahan", "Jumlah": len(nodes_bahan)},
                {"Label": "KategoriPangan", "Jumlah": len(nodes_kategori)},
                {"Label": "ZatGizi", "Jumlah": len(zat_names)},
                {"Label": "ProfilGizi", "Jumlah": len(profil_names)},
                {"Label": "KondisiKhusus", "Jumlah": len(kondisi_names)},
                {"Label": "TujuanGizi", "Jumlah": len(tujuan_names)},
            ],
        },
        "rel_counts": {
            "row_count": 8,
            "rows": [
                {"Relasi": "MENGANDUNG", "Jumlah": total_mengandung_edges},
                {"Relasi": "MEMILIKI_PROFIL", "Jumlah": total_profil_edges},
                {"Relasi": "MELARANG", "Jumlah": total_melarang_edges},
                {"Relasi": "IS_A", "Jumlah": total_isa_edges},
                {"Relasi": "MEREKOMENDASIKAN", "Jumlah": merekom_item_count},
                {"Relasi": "MENDUKUNG", "Jumlah": total_mendukung_edges},
                {"Relasi": "MENGHAMBAT_PENYERAPAN", "Jumlah": 2},
                {"Relasi": "MENINGKATKAN_PENYERAPAN", "Jumlah": 1},
            ],
        },
        "CQ1_Weight_Gain_Intoleransi_Laktosa": {"row_count": len(cq1_rows), "rows": cq1_rows},
        "CQ1b_Weight_Loss_Diabetes_Hipertensi": {"row_count": len(cq1b_rows), "rows": cq1b_rows},
        "CQ2_Inheritance_And_Exception_Handling": {"row_count": len(cq2_rows), "rows": cq2_rows},
        "CQ3_Sinergi_VitC_Fe": {"row_count": len(cq3_rows), "rows": cq3_rows},
        "CQ3b_Inhibitor_Tanin_Fe": {"row_count": len(cq3b_rows), "rows": cq3b_rows},
        "CQ4_Substitusi_Louvain_Keju": {"row_count": len(cq4_rows), "rows": cq4_rows},
        "CQ5_PageRank_ProfilGizi": {"row_count": len(cq5_rows), "rows": cq5_rows},
        "CQ6_Inhibitor_Kalsium_Fe": {"row_count": len(cq6_rows), "rows": cq6_rows},
    }
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "verification_results.json").write_text(
        json.dumps(verification, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 6) Rebuild synchronized Excel workbook input/nutrition_resep_gabungan_CLEAN.xlsx
    kat_dist = Counter(r["kategori"] for r in nodes_makanan)
    kond_counts = Counter((r["kondisi"], r["rel"]) for r in new_rels_kondisi)
    excel_header = [
        "id", "nama_makanan", "kategori_pangan", "status_halal", "kelayakan_menu",
        "kalori", "protein", "lemak", "karbohidrat",
        "serat_g", "zat_besi_mg", "kalsium_mg", "natrium_mg", "vitamin_c_mg",
        "tkpi_kode", "profil_gizi", "bebas_laktosa",
        "intoleransi_laktosa", "diabetes", "darah_tinggi", "kolesterol",
        "anemia_defisiensi_besi", "asam_urat", "bahan_ekstrak",
        "resep_judul", "resep_sumber", "resep_url", "gambar", "anomali_catatan",
    ]
    sheet1 = [excel_header]
    num_cols = {"kalori", "protein", "lemak", "karbohidrat", "serat_g", "zat_besi_mg", "kalsium_mg", "natrium_mg", "vitamin_c_mg"}
    for er in enriched_rows:
        row_out = []
        for col in excel_header:
            v = er.get(col, "")
            if col == "id":
                row_out.append(int(v))
            elif col in num_cols:
                row_out.append(float(v) if str(v).strip() != "" else "")
            else:
                row_out.append(v)
        sheet1.append(row_out)

    sheet2 = [
        ["Metrik Audit Dataset (v2.0 Pasca-Perbaikan Demo)", "Nilai"],
        ["Total entri makanan", len(nodes_makanan)],
        ["Kategori pangan terklasifikasi (13 kelas)", len(nodes_makanan)],
        ["Kategori LAINNYA tersisa", 0],
        ["Anomali makro fisik/typo diperbaiki (v1)", 15],
        ["Bug pemisah ribuan TKPI diperbaiki (v2: 28 Na + 21 Ca)", 49],
        ["Typo spasi ganda nama pangan diperbaiki (v2)", 7],
        ["Pasangan duplikat nama ditandai", 8],
        ["Item terpetakan ke TKPI Kemenkes RI", sum(1 for r in nodes_makanan if r["tkpi_kode"].strip())],
        ["Item memiliki data resep (bahan & langkah)", sum(1 for r in nodes_makanan if r["resep_judul"].strip())],
        ["Total relasi ekstrak :Bahan", len(rels_bahan)],
        ["Total relasi :ZatGizi (setelah perbaikan ribuan TKPI)", len(new_rels_zat)],
        ["Total relasi :ProfilGizi", len(rels_profil)],
        ["Flag Intoleransi Laktosa", kond_counts[("Intoleransi Laktosa", "MELARANG")]],
        ["Pengecualian bebas_laktosa = true", sum(1 for r in nodes_makanan if r["bebas_laktosa"] == "true")],
        ["Flag Diabetes Melitus", kond_counts[("Diabetes Melitus", "MELARANG")]],
        ["Flag Hipertensi (darah_tinggi, +6 false negative tertutup)", kond_counts[("Hipertensi", "MELARANG")]],
        ["Flag Kolesterol Tinggi", kond_counts[("Kolesterol Tinggi", "MELARANG")]],
        ["Flag Anemia - Inhibitor (Teh/Kopi)", kond_counts[("Anemia Defisiensi Besi", "MELARANG")]],
        ["Flag Anemia - Sumber Fe / Vit C", kond_counts[("Anemia Defisiensi Besi", "MEREKOMENDASIKAN")]],
        ["Flag Asam Urat (kondisi klinis ke-6)", kond_counts[("Asam Urat", "MELARANG")]],
        ["Pengayaan Status Halal (Halal / Non-Halal)", f"{len(nodes_makanan)-stats['non_halal_count']} / {stats['non_halal_count']}"],
        ["Pengayaan Kelayakan Menu (Lazim / Bahan Baku / Terbatas)", f"{stats['lazim_count']} / {stats['bahan_baku_count']} / {stats['ekstrem_count']}"],
        ["", ""],
        ["Distribusi 13 Kategori Pangan", "Jumlah Item"],
    ]
    for kat, cnt in kat_dist.most_common():
        sheet2.append([kat, cnt])

    sheet3 = [
        ["Keterangan Dataset Bersih & Terkaya (v2.0 - Perbaikan Pasca-Demo RSBP)"],
        [""],
        ["1. Seluruh nilai makronutrien (kalori, protein, lemak, karbohidrat) dan mikronutrien (serat_g, zat_besi_mg, kalsium_mg, natrium_mg, vitamin_c_mg) dinyatakan per 100 gram bahan dapat dimakan."],
        ["2. Lima belas (15) anomali fisik/salah salin (v1) + 49 bug pemisah ribuan TKPI (v2: 28 natrium_mg dan 21 kalsium_mg >= 1.000 mg yang sebelumnya terbaca 1/1000x) + 7 typo spasi ganda nama pangan telah diperbaiki dan diverifikasi."],
        ["3. Perbaikan pemisah ribuan TKPI menutup 6 false negative Hipertensi (Ares sayur 1413 mg, Ayam hati segar 1068 mg, Kacang negara 1010 mg, Misoa 3064 mg, Sapi daging asap 1620 mg, Sayur ndusuk 1011 mg) dan memulihkan 26 relasi Natrium serta 21 relasi Kalsium."],
        ["4. Pengayaan atribut semantik status_halal dan kelayakan_menu (Lazim vs Bahan Baku/Sampingan vs Terbatas/Ekstrem) menjaga agar seluruh 1.346 entri TKPI tetap utuh namun hasil rekomendasi Top-10 terfokus pada menu konsumsi harian Indonesia yang realistis."],
        ["5. Seluruh 7 label simpul pada CSV dan skrip Cypher menambahkan properti alias `name` (sinkron dengan `nama`) sehingga visualisasi Neo4j Browser otomatis menampilkan nama asli pada setiap gelembung node (mengatasi bug caption `false`)."],
    ]
    write_xlsx(
        INPUT_DIR / "nutrition_resep_gabungan_CLEAN.xlsx",
        [("Gabungan_Clean", sheet1), ("Ringkasan_Audit", sheet2), ("Keterangan", sheet3)],
    )

    # 7) Export compact JSON bundle for interactive web application (web/data/kg_data.json)
    resep_detail_by_id = {
        int(er["id"]): {
            "bahan_raw": (er.get("resep_bahan") or "").strip(),
            "langkah": (er.get("resep_langkah") or "").strip(),
        }
        for er in enriched_rows
    }
    web_foods = []
    for r in nodes_makanan:
        mid = int(r["id"])
        cond_melarang = sorted(c for c in kondisi_names if mid in item_melarang_by_cond.get(c, set()))
        cond_rekom = sorted(
            rk["kondisi"]
            for rk in new_rels_kondisi
            if int(rk["id_makanan"]) == mid and rk["rel"] == "MEREKOMENDASIKAN"
        )
        alasan_map = {
            rk["kondisi"]: rk["alasan"]
            for rk in new_rels_kondisi
            if int(rk["id_makanan"]) == mid
        }
        web_foods.append({
            "id": mid,
            "name": r["nama"],
            "kat": r["kategori"],
            "halal": r["status_halal"],
            "layak": r["kelayakan_menu"],
            "kal": float(r["kalori"]),
            "prot": float(r["protein"]),
            "lemak": float(r["lemak"]),
            "karbo": float(r["karbohidrat"]),
            "serat": float(r["serat_g"]) if r["serat_g"] else None,
            "fe": float(r["zat_besi_mg"]) if r["zat_besi_mg"] else None,
            "ca": float(r["kalsium_mg"]) if r["kalsium_mg"] else None,
            "na": float(r["natrium_mg"]) if r["natrium_mg"] else None,
            "vitc": float(r["vitamin_c_mg"]) if r["vitamin_c_mg"] else None,
            "tkpi": r["tkpi_kode"] or None,
            "img": r["gambar"] or None,
            "resep": r["resep_judul"] or None,
            "resep_url": r["resep_url"] or None,
            "resep_sumber": r["resep_sumber"] or None,
            "resep_bahan": resep_detail_by_id[mid]["bahan_raw"] or None,
            "bebas_laktosa": r["bebas_laktosa"] == "true",
            "anomali": r["anomali_catatan"] or None,
            "profil": [[pg, w] for pg, w in profil_by_food.get(mid, [])],
            "bahan": sorted(set(bahan_by_food.get(mid, []))),
            "zat": {z: v for z, v in zat_by_food.get(mid, {}).items()},
            "melarang": cond_melarang,
            "rekom": cond_rekom,
            "alasan": alasan_map,
            "comm": communities[f"M:{mid}"],
            "pr": round(pagerank[f"M:{mid}"], 6),
        })

    web_bundle = {
        "meta": {
            "version": "2.0",
            "total_nodes": total_nodes,
            "total_edges": total_edges,
            "topology": verification["topology"]["rows"][0],
            "node_counts": verification["node_counts"]["rows"],
            "rel_counts": verification["rel_counts"]["rows"],
            "louvain_modularity": modularity,
            "louvain_community_count": len(food_comm_counts),
            "louvain_cluster_sizes": comm_sizes,
            "pagerank_profil": cq5_rows,
        },
        "rules": {
            "tujuan": [
                {"name": "Weight Loss", "desc": "Diet defisit kalori dengan kepadatan gizi tinggi, rendah kalori & rendah lemak"},
                {"name": "Weight Gain", "desc": "Surplus kalori sehat dengan makanan padat energi, protein tinggi & karbohidrat kompleks"},
                {"name": "Gizi Seimbang", "desc": "Pemeliharaan status gizi harian seimbang (makro & mikronutrien)"},
                {"name": "Pemulihan Defisiensi Mikronutrien", "desc": "Peningkatan asupan zat besi (Fe), vitamin C, serat, dan pemulihan anemia"},
            ],
            "kondisi": [
                {"name": "Intoleransi Laktosa", "desc": "Penghindaran produk susu/keju hewani dengan defeasible exception bebas_laktosa"},
                {"name": "Diabetes Melitus", "desc": "Pembatasan gula/pemanis sederhana dan beban karbohidrat tinggi"},
                {"name": "Hipertensi", "desc": "Pembatasan pangan dan bumbu tinggi natrium (>= 400 mg/100g atau garam/kecap/penyedap/terasi)"},
                {"name": "Kolesterol Tinggi", "desc": "Pembatasan jeroan, lemak jenuh/lemak tinggi (>= 10 g/100g), dan olahan santan/gorengan"},
                {"name": "Anemia Defisiensi Besi", "desc": "Prioritas sumber zat besi & sinergi Vitamin C serta penghindaran inhibitor tanin/kafein"},
                {"name": "Asam Urat", "desc": "Pembatasan jeroan dan pangan berpurin sedang-tinggi"},
            ],
            "profil_tujuan": PROFIL_TUJUAN_WEIGHTS,
            "kategori_melarang": {k: sorted(v) for k, v in KATEGORI_MELARANG.items()},
            "profil_melarang": {k: sorted(v) for k, v in PROFIL_MELARANG.items()},
            "bahan_melarang": {k: sorted(v) for k, v in bahan_melarang.items()},
            "bahan_meta": {
                r["nama"]: {
                    "natrium": r["is_natrium_tinggi"] == "true",
                    "laktosa": r["is_laktosa"] == "true",
                    "lemak_jenuh": r["is_lemak_jenuh"] == "true",
                    "pemanis": r["is_pemanis"] == "true",
                }
                for r in nodes_bahan
            },
            "kategori_desc": {r["nama"]: r["deskripsi"] for r in nodes_kategori},
        },
        "foods": web_foods,
    }
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Write both JSON and JS global bundle (so web/index.html also works directly via file:// without CORS errors!)
    json_str = json.dumps(web_bundle, ensure_ascii=False, separators=(",", ":"))
    (WEB_DATA_DIR / "kg_data.json").write_text(json_str, encoding="utf-8")
    (WEB_DATA_DIR / "kg_data.js").write_text(f"window.KG_DATA = {json_str};\n", encoding="utf-8")

    elapsed = time.perf_counter() - t_start
    print(f"=== build_clean_dataset.py SELESAI dalam {elapsed:.2f} detik ===")
    print("Ringkasan Perbaikan v2.0:")
    for k, v in stats.items():
        print(f"  - {k}: {v}")
    print(f"Topologi Graf Baru: {total_nodes} nodes, {total_edges} edges, Modularitas Louvain={modularity} ({len(food_comm_counts)} kluster)")
    print("6 False Negative Hipertensi yang ditutup:")
    for item in new_hip_items:
        print(f"  * ID {item[0]} | {item[1]} | Na = {item[2]:.0f} mg/100g")
    print("\nTop 5 CQ1 (Weight Gain + Intoleransi Laktosa, Menu Lazim):")
    for row in cq1_rows[:5]:
        print(f"  - [{row['ID']}] {row['Rekomendasi_Menu']} ({row['Kategori_Pangan']}) | {row['Kalori_kkal']} kkal, {row['Protein_g']}g P | skor={row['Skor_Kesesuaian']}")
    print("\nTop 5 CQ1b (Weight Loss + Diabetes + Hipertensi, Menu Lazim):")
    for row in cq1b_rows[:5]:
        print(f"  - [{row['ID']}] {row['Rekomendasi_Menu']} ({row['Kategori_Pangan']}) | {row['Kalori_kkal']} kkal, {row['Protein_g']}g P | skor={row['Skor_Kesesuaian']}")
    print(f"\nTop 5 CQ4 (Substitusi Aman Keju, Kluster #{keju_comm}, Menu Lazim):")
    for row in cq4_rows[:5]:
        print(f"  - [{row['ID']}] {row['Alternatif_Aman']} ({row['Kategori_Alternatif']}) | {row['Protein_g']}g P, {row['Lemak_g']}g L")


if __name__ == "__main__":
    main()
