#!/usr/bin/env python3
"""
load_and_verify_neo4j.py
========================
Loader & Verifier Lintas-Platform (Windows / Linux / macOS / Neo4j Aura)
untuk Knowledge Graph Gizi Pangan Indonesia (RSBP v2.0).

Keunggulan:
- Tidak memerlukan penyalinan manual CSV ke folder `import/` Neo4j (memuat langsung via Bolt UNWIND).
- Mengisi properti `name` (sinkron dengan `nama`) pada seluruh 7 label node sehingga
  Neo4j Browser / Aura / Bloom otomatis menampilkan nama asli pada gelembung node (anti-bug `false`).
- Otomatis mendeteksi plugin Neo4j GDS (`gds.version()`); jika belum terpasang, menghitung
  PageRank (damping=0.85, 50 iterasi) & Louvain Community Detection secara eksak lalu menuliskan
  properti `pagerank` & `community_id` kembali ke Neo4j.
- Mengeksekusi seluruh Competency Questions (CQ1–CQ6) & metrik topologi serta mencatat latensi live
  ke `docs/verification_results.json`.

Contoh pemakaian:
    pip install -r requirements.txt
    python code/python/load_and_verify_neo4j.py --uri bolt://localhost:7687 --user neo4j --password <password> --reset
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IMPORT_DIR = ROOT / "input" / "neo4j_import"
CYPHER_DIR = ROOT / "code" / "cypher"
DOCS_DIR = ROOT / "docs"

# Reuse exact PageRank & Louvain from build_clean_dataset.py
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_clean_dataset import compute_louvain, compute_pagerank  # noqa: E402


def split_cypher_statements(sql_text: str) -> list[str]:
    """Pisahkan skrip Cypher menjadi daftar statement bersih tanpa komentar baris."""
    cleaned_lines = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        cleaned_lines.append(line)
    joined = "\n".join(cleaned_lines)
    return [stmt.strip() for stmt in joined.split(";") if stmt.strip()]


def read_csv_rows(filename: str) -> list[dict[str, str]]:
    path = IMPORT_DIR / filename
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def chunked(items: list[dict], size: int = 250):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def run_timed_query(session, query: str, params: dict | None = None) -> dict:
    t0 = time.perf_counter()
    res = session.run(query, params or {})
    rows = [dict(rec) for rec in res]
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {"latency_ms": latency_ms, "row_count": len(rows), "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description="Load & verify Indonesian Nutrition Knowledge Graph in Neo4j.")
    parser.add_argument("--uri", default=os.getenv("NEO4J_URI", "bolt://localhost:7687"), help="Neo4j Bolt URI")
    parser.add_argument("--user", default=os.getenv("NEO4J_USER", "neo4j"), help="Neo4j username")
    parser.add_argument("--password", default=os.getenv("NEO4J_PASSWORD", "neo4j"), help="Neo4j password")
    parser.add_argument("--database", default=os.getenv("NEO4J_DATABASE", "neo4j"), help="Target database name")
    parser.add_argument("--reset", action="store_true", help="Hapus seluruh node/relasi lama sebelum import")
    args = parser.parse_args()

    try:
        from neo4j import GraphDatabase
    except ImportError:
        print("[ERROR] Paket Python `neo4j` belum terpasang. Jalankan: pip install -r requirements.txt")
        sys.exit(1)

    driver = GraphDatabase.driver(args.uri, auth=(args.user, args.password))
    driver.verify_connectivity()
    print(f"[OK] Terhubung ke Neo4j: {args.uri} (database={args.database})")

    with driver.session(database=args.database) as session:
        if args.reset:
            print("[1/6] Mereset isi graf lama (MATCH (n) DETACH DELETE n)...")
            session.run("MATCH (n) DETACH DELETE n").consume()

        print("[2/6] Menerapkan schema constraints & indexes (01_schema_constraints.cypher)...")
        for stmt in split_cypher_statements((CYPHER_DIR / "01_schema_constraints.cypher").read_text(encoding="utf-8")):
            session.run(stmt).consume()

        print("[3/6] Membangun simpul inti & aturan domain (02_knowledge_base_rules.cypher)...")
        for stmt in split_cypher_statements((CYPHER_DIR / "02_knowledge_base_rules.cypher").read_text(encoding="utf-8")):
            session.run(stmt).consume()

        print("[4/6] Memuat 7 file CSV dari input/neo4j_import/ via Bolt batch UNWIND...")
        # KategoriPangan
        kat_rows = read_csv_rows("nodes_kategori.csv")
        session.run(
            """
            UNWIND $rows AS row
            MERGE (k:KategoriPangan {nama: row.nama})
            SET k.name = row.nama,
                k.deskripsi = row.deskripsi
            """,
            rows=kat_rows,
        ).consume()

        # Aturan pewarisan kategori
        session.run(
            """
            MATCH (c_il:KondisiKhusus {nama: 'Intoleransi Laktosa'}),
                  (c_kol:KondisiKhusus {nama: 'Kolesterol Tinggi'}),
                  (c_au:KondisiKhusus {nama: 'Asam Urat'}),
                  (k_susu:KategoriPangan {nama: 'Olahan Susu'}),
                  (k_jeroan:KategoriPangan {nama: 'Jeroan'})
            MERGE (c_il)-[:MELARANG {tingkat: 'Kategori', pengecualian: 'bebas_laktosa = true'}]->(k_susu)
            MERGE (c_kol)-[:MELARANG {tingkat: 'Kategori'}]->(k_jeroan)
            MERGE (c_au)-[:MELARANG {tingkat: 'Kategori'}]->(k_jeroan)
            """
        ).consume()

        # Bahan
        bahan_rows = read_csv_rows("nodes_bahan.csv")
        session.run(
            """
            UNWIND $rows AS row
            MERGE (b:Bahan {nama: row.nama})
            SET b.name = row.nama,
                b.is_natrium_tinggi = (row.is_natrium_tinggi = 'true'),
                b.is_laktosa = (row.is_laktosa = 'true'),
                b.is_lemak_jenuh = (row.is_lemak_jenuh = 'true'),
                b.is_pemanis = (row.is_pemanis = 'true')
            """,
            rows=bahan_rows,
        ).consume()

        session.run(
            """
            MATCH (c_ht:KondisiKhusus {nama: 'Hipertensi'}), (b:Bahan)
            WHERE b.is_natrium_tinggi = true
            MERGE (c_ht)-[:MELARANG {tingkat: 'Bahan'}]->(b)
            """
        ).consume()
        session.run(
            """
            MATCH (c_il:KondisiKhusus {nama: 'Intoleransi Laktosa'}), (b:Bahan)
            WHERE b.is_laktosa = true
            MERGE (c_il)-[:MELARANG {tingkat: 'Bahan'}]->(b)
            """
        ).consume()

        # Makanan + IS_A
        makanan_rows = read_csv_rows("nodes_makanan.csv")
        for batch in chunked(makanan_rows, 250):
            session.run(
                """
                UNWIND $rows AS row
                MERGE (m:Makanan {id: toInteger(row.id)})
                SET m.nama = row.nama,
                    m.name = row.nama,
                    m.status_halal = coalesce(NULLIF(trim(row.status_halal), ''), 'Halal'),
                    m.kelayakan_menu = coalesce(NULLIF(trim(row.kelayakan_menu), ''), 'Lazim'),
                    m.kalori = toFloat(row.kalori),
                    m.protein = toFloat(row.protein),
                    m.lemak = toFloat(row.lemak),
                    m.karbohidrat = toFloat(row.karbohidrat),
                    m.serat_g = CASE WHEN trim(coalesce(row.serat_g, '')) <> '' THEN toFloat(row.serat_g) ELSE null END,
                    m.zat_besi_mg = CASE WHEN trim(coalesce(row.zat_besi_mg, '')) <> '' THEN toFloat(row.zat_besi_mg) ELSE null END,
                    m.kalsium_mg = CASE WHEN trim(coalesce(row.kalsium_mg, '')) <> '' THEN toFloat(row.kalsium_mg) ELSE null END,
                    m.natrium_mg = CASE WHEN trim(coalesce(row.natrium_mg, '')) <> '' THEN toFloat(row.natrium_mg) ELSE null END,
                    m.vitamin_c_mg = CASE WHEN trim(coalesce(row.vitamin_c_mg, '')) <> '' THEN toFloat(row.vitamin_c_mg) ELSE null END,
                    m.tkpi_kode = CASE WHEN trim(coalesce(row.tkpi_kode, '')) <> '' THEN trim(row.tkpi_kode) ELSE null END,
                    m.gambar = CASE WHEN trim(coalesce(row.gambar, '')) <> '' THEN trim(row.gambar) ELSE null END,
                    m.resep_judul = CASE WHEN trim(coalesce(row.resep_judul, '')) <> '' THEN trim(row.resep_judul) ELSE null END,
                    m.resep_sumber = CASE WHEN trim(coalesce(row.resep_sumber, '')) <> '' THEN trim(row.resep_sumber) ELSE null END,
                    m.resep_url = CASE WHEN trim(coalesce(row.resep_url, '')) <> '' THEN trim(row.resep_url) ELSE null END,
                    m.bebas_laktosa = (row.bebas_laktosa = 'true'),
                    m.anomali_catatan = CASE WHEN trim(coalesce(row.anomali_catatan, '')) <> '' THEN trim(row.anomali_catatan) ELSE null END
                WITH m, row
                MATCH (k:KategoriPangan {nama: row.kategori})
                MERGE (m)-[:IS_A]->(k)
                """,
                rows=batch,
            ).consume()

        # Relasi Makanan -> Bahan
        for batch in chunked(read_csv_rows("rels_makanan_bahan.csv"), 400):
            session.run(
                """
                UNWIND $rows AS row
                MATCH (m:Makanan {id: toInteger(row.id_makanan)}), (b:Bahan {nama: row.bahan})
                MERGE (m)-[:MENGANDUNG]->(b)
                """,
                rows=batch,
            ).consume()

        # Relasi Makanan -> ZatGizi
        for batch in chunked(read_csv_rows("rels_makanan_zat_gizi.csv"), 400):
            session.run(
                """
                UNWIND $rows AS row
                MATCH (m:Makanan {id: toInteger(row.id_makanan)}), (z:ZatGizi {nama: row.zat_gizi})
                MERGE (m)-[r:MENGANDUNG]->(z)
                SET r.kadar = row.kadar, r.nilai = toFloat(row.nilai)
                """,
                rows=batch,
            ).consume()

        # Relasi Makanan -> ProfilGizi
        for batch in chunked(read_csv_rows("rels_makanan_profil_gizi.csv"), 400):
            session.run(
                """
                UNWIND $rows AS row
                MATCH (m:Makanan {id: toInteger(row.id_makanan)}), (pg:ProfilGizi {nama: row.profil_gizi})
                MERGE (m)-[r:MEMILIKI_PROFIL]->(pg)
                SET r.bobot = toFloat(row.bobot)
                """,
                rows=batch,
            ).consume()

        # Relasi KondisiKhusus -> Makanan
        for batch in chunked(read_csv_rows("rels_makanan_kondisi.csv"), 400):
            session.run(
                """
                UNWIND $rows AS row
                MATCH (m:Makanan {id: toInteger(row.id_makanan)}), (c:KondisiKhusus {nama: row.kondisi})
                FOREACH (_ IN CASE WHEN row.rel = 'MELARANG' THEN [1] ELSE [] END |
                  MERGE (c)-[r:MELARANG {tingkat: 'Item'}]->(m)
                  SET r.alasan = row.alasan
                )
                FOREACH (_ IN CASE WHEN row.rel = 'MEREKOMENDASIKAN' THEN [1] ELSE [] END |
                  MERGE (c)-[r:MEREKOMENDASIKAN]->(m)
                  SET r.alasan = row.alasan
                )
                """,
                rows=batch,
            ).consume()

        print("[5/6] Menjalankan PageRank & Louvain Community Detection (GDS / fallback eksak)...")
        gds_installed = False
        modularity = None
        try:
            gds_ver = session.run("RETURN gds.version() AS v").single()
            if gds_ver and gds_ver["v"]:
                gds_installed = True
                print(f"      Plugin Neo4j GDS terdeteksi: v{gds_ver['v']}")
                session.run("CALL gds.graph.drop('gizi-semantic-net', false)").consume()
                session.run(
                    """
                    CALL gds.graph.project(
                      'gizi-semantic-net',
                      ['Makanan', 'KategoriPangan', 'Bahan', 'ProfilGizi', 'TujuanGizi', 'ZatGizi', 'KondisiKhusus'],
                      {
                        IS_A: {orientation: 'UNDIRECTED'},
                        MEMILIKI_PROFIL: {orientation: 'UNDIRECTED'},
                        MENDUKUNG: {orientation: 'UNDIRECTED'},
                        MENGANDUNG: {orientation: 'UNDIRECTED'},
                        MENINGKATKAN_PENYERAPAN: {orientation: 'UNDIRECTED'}
                      }
                    )
                    """
                ).consume()
                session.run(
                    "CALL gds.pageRank.write('gizi-semantic-net', {maxIterations: 50, dampingFactor: 0.85, writeProperty: 'pagerank'})"
                ).consume()
                lv = session.run(
                    "CALL gds.louvain.write('gizi-semantic-net', {writeProperty: 'community_id'}) YIELD modularity, communityCount RETURN modularity, communityCount"
                ).single()
                modularity = round(float(lv["modularity"]), 4)
                session.run("CALL gds.graph.drop('gizi-semantic-net', false)").consume()
        except Exception:
            gds_installed = False

        if not gds_installed:
            print("      Plugin GDS tidak terpasang -> menghitung PageRank & Louvain secara eksak dari graf Neo4j...")
            all_node_recs = list(session.run("MATCH (n) RETURN elementId(n) AS eid"))
            all_eids = [r["eid"] for r in all_node_recs]
            adj: dict[str, set[str]] = {eid: set() for eid in all_eids}
            edge_recs = session.run(
                """
                MATCH (a)-[r:IS_A|MEMILIKI_PROFIL|MENDUKUNG|MENGANDUNG|MENINGKATKAN_PENYERAPAN]-(b)
                RETURN elementId(a) AS u, elementId(b) AS v
                """
            )
            for rec in edge_recs:
                u, v = rec["u"], rec["v"]
                if u in adj and v in adj and u != v:
                    adj[u].add(v)
                    adj[v].add(u)
            pr_map = compute_pagerank(all_eids, adj, damping=0.85, iterations=50)
            comm_map, modularity = compute_louvain(all_eids, adj)
            updates = [{"eid": eid, "pr": pr_map[eid], "cid": comm_map[eid]} for eid in all_eids]
            for batch in chunked(updates, 300):
                session.run(
                    """
                    UNWIND $rows AS row
                    MATCH (n) WHERE elementId(n) = row.eid
                    SET n.pagerank = row.pr, n.community_id = row.cid
                    """,
                    rows=batch,
                ).consume()

        print("[6/6] Mengeksekusi seluruh kueri evaluasi & Competency Questions (CQ1–CQ6)...")
        cq_stmts = split_cypher_statements((CYPHER_DIR / "04_competency_questions_cq1_cq5.cypher").read_text(encoding="utf-8"))
        topo_stmt = split_cypher_statements((CYPHER_DIR / "05_graph_evaluation_gds.cypher").read_text(encoding="utf-8"))[0]

        food_comms = list(session.run("MATCH (m:Makanan) RETURN m.community_id AS cid, count(*) AS cnt ORDER BY cnt DESC"))

        results = {
            "schema_version": "2.0-live-neo4j",
            "gds_plugin_installed": gds_installed,
            "louvain_modularity": modularity,
            "louvain_community_count": len(food_comms),
            "louvain_food_cluster_sizes": [r["cnt"] for r in food_comms],
            "topology": run_timed_query(session, topo_stmt),
            "node_counts": run_timed_query(
                session, "MATCH (n) RETURN labels(n)[0] AS Label, count(*) AS Jumlah ORDER BY Jumlah DESC"
            ),
            "rel_counts": run_timed_query(
                session, "MATCH ()-[r]->() RETURN type(r) AS Relasi, count(*) AS Jumlah ORDER BY Jumlah DESC"
            ),
            "CQ1_Weight_Gain_Intoleransi_Laktosa": run_timed_query(session, cq_stmts[0]),
            "CQ1b_Weight_Loss_Diabetes_Hipertensi": run_timed_query(session, cq_stmts[1]),
            "CQ2_Inheritance_And_Exception_Handling": run_timed_query(session, cq_stmts[2]),
            "CQ3_Sinergi_VitC_Fe": run_timed_query(session, cq_stmts[3]),
            "CQ3b_Inhibitor_Tanin_Fe": run_timed_query(session, cq_stmts[4]),
            "CQ4_Substitusi_Louvain_Keju": run_timed_query(session, cq_stmts[5]),
            "CQ5_PageRank_ProfilGizi": run_timed_query(session, cq_stmts[6]),
            "CQ6_Inhibitor_Kalsium_Fe": run_timed_query(session, cq_stmts[7]),
        }

        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        out_path = DOCS_DIR / "verification_results.json"
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[SELESAI] Verifikasi live Neo4j tersimpan di: {out_path}")
        print(f"          Topologi: {results['topology']['rows'][0]}")

    driver.close()


if __name__ == "__main__":
    main()
