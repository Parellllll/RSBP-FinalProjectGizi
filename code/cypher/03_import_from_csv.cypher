// ============================================================================
// 03_import_from_csv.cypher (v2.0)
// Memuat seluruh entitas & relasi dari direktori input/neo4j_import/*.csv
// Catatan:
//   - Jika menggunakan Neo4j Browser LOAD CSV, salin seluruh file di
//     `input/neo4j_import/` ke folder `import/` Neo4j lokal Anda.
//   - Atau jalankan `python code/python/load_and_verify_neo4j.py` yang
//     melakukan import otomatis lewat Bolt driver lintas OS (Windows/Linux/Mac).
// Perbaikan v2.0:
//   - Mengisi properti `name` (sama dengan `nama`) pada seluruh label node
//     sehingga gelembung Neo4j Browser otomatis menampilkan nama asli,
//     bukan `false` (properti `bebas_laktosa`).
//   - Mengonversi string kosong CSV menjadi `null` agar Node Details bersih.
//   - Memuat atribut pengayaan `status_halal` dan `kelayakan_menu`.
// ============================================================================

// 1. Muat 13 Kategori Pangan (:KategoriPangan)
LOAD CSV WITH HEADERS FROM 'file:///nodes_kategori.csv' AS row
MERGE (k:KategoriPangan {nama: row.nama})
SET k.name = row.nama,
    k.deskripsi = row.deskripsi;

// Aturan Pewarisan Pantangan Tingkat Kategori (:KondisiKhusus)-[:MELARANG]->(:KategoriPangan)
MATCH (c_il:KondisiKhusus {nama: 'Intoleransi Laktosa'}),
      (c_kol:KondisiKhusus {nama: 'Kolesterol Tinggi'}),
      (c_au:KondisiKhusus {nama: 'Asam Urat'}),
      (k_susu:KategoriPangan {nama: 'Olahan Susu'}),
      (k_jeroan:KategoriPangan {nama: 'Jeroan'})
MERGE (c_il)-[:MELARANG {tingkat: 'Kategori', pengecualian: 'bebas_laktosa = true'}]->(k_susu)
MERGE (c_kol)-[:MELARANG {tingkat: 'Kategori'}]->(k_jeroan)
MERGE (c_au)-[:MELARANG {tingkat: 'Kategori'}]->(k_jeroan);

// 2. Muat 21 Bahan Ekstraksi Resep (:Bahan) & aturan risiko bahan
LOAD CSV WITH HEADERS FROM 'file:///nodes_bahan.csv' AS row
MERGE (b:Bahan {nama: row.nama})
SET b.name = row.nama,
    b.is_natrium_tinggi = (row.is_natrium_tinggi = 'true'),
    b.is_laktosa = (row.is_laktosa = 'true'),
    b.is_lemak_jenuh = (row.is_lemak_jenuh = 'true'),
    b.is_pemanis = (row.is_pemanis = 'true');

MATCH (c_ht:KondisiKhusus {nama: 'Hipertensi'}),
      (b:Bahan)
WHERE b.is_natrium_tinggi = true
MERGE (c_ht)-[:MELARANG {tingkat: 'Bahan'}]->(b);

MATCH (c_il:KondisiKhusus {nama: 'Intoleransi Laktosa'}),
      (b:Bahan)
WHERE b.is_laktosa = true
MERGE (c_il)-[:MELARANG {tingkat: 'Bahan'}]->(b);

// 3. Muat 1.346 Makanan (:Makanan) dan relasi Taksonomi [:IS_A]
LOAD CSV WITH HEADERS FROM 'file:///nodes_makanan.csv' AS row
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
MERGE (m)-[:IS_A]->(k);

// 4. Relasi (:Makanan)-[:MENGANDUNG]->(:Bahan)
LOAD CSV WITH HEADERS FROM 'file:///rels_makanan_bahan.csv' AS row
MATCH (m:Makanan {id: toInteger(row.id_makanan)}),
      (b:Bahan {nama: row.bahan})
MERGE (m)-[:MENGANDUNG]->(b);

// 5. Relasi (:Makanan)-[:MENGANDUNG]->(:ZatGizi)
LOAD CSV WITH HEADERS FROM 'file:///rels_makanan_zat_gizi.csv' AS row
MATCH (m:Makanan {id: toInteger(row.id_makanan)}),
      (z:ZatGizi {nama: row.zat_gizi})
MERGE (m)-[r:MENGANDUNG]->(z)
SET r.kadar = row.kadar,
    r.nilai = toFloat(row.nilai);

// 6. Relasi (:Makanan)-[:MEMILIKI_PROFIL]->(:ProfilGizi)
LOAD CSV WITH HEADERS FROM 'file:///rels_makanan_profil_gizi.csv' AS row
MATCH (m:Makanan {id: toInteger(row.id_makanan)}),
      (pg:ProfilGizi {nama: row.profil_gizi})
MERGE (m)-[r:MEMILIKI_PROFIL]->(pg)
SET r.bobot = toFloat(row.bobot);

// 7. Relasi (:KondisiKhusus)-[:MELARANG|:MEREKOMENDASIKAN]->(:Makanan)
LOAD CSV WITH HEADERS FROM 'file:///rels_makanan_kondisi.csv' AS row
MATCH (m:Makanan {id: toInteger(row.id_makanan)}),
      (c:KondisiKhusus {nama: row.kondisi})
FOREACH (_ IN CASE WHEN row.rel = 'MELARANG' THEN [1] ELSE [] END |
  MERGE (c)-[r:MELARANG {tingkat: 'Item'}]->(m)
  SET r.alasan = row.alasan
)
FOREACH (_ IN CASE WHEN row.rel = 'MEREKOMENDASIKAN' THEN [1] ELSE [] END |
  MERGE (c)-[r:MEREKOMENDASIKAN]->(m)
  SET r.alasan = row.alasan
);
