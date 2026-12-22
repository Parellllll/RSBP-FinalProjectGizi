// ============================================================================
// 04_competency_questions_cq1_cq5.cypher (v2.0 - Pasca-Perbaikan Demo)
// Kumpulan Kueri Mesin Inferensi untuk Menguji CQ1 - CQ5 (+ CQ6 Bonus)
// Perbaikan v2.0:
//   - Menambahkan filter `m.kelayakan_menu = 'Lazim'` agar rekomendasi Top-10
//     menghasilkan menu konsumsi harian Indonesia (bukan bungkil/darah/ekstrem).
//   - Melengkapi pengecekan kontraindikasi 3-lapis (Kategori IS_A + Bahan + Item)
//     pada CQ1b dan CQ4.
//   - Memperbarui CQ4 menjadi Substitusi Hibrida (Intra-Kluster Louvain +
//     fallback Kemiripan Profil & Zat Gizi Jaccard jika seluruh kluster terblokir).
//   - Menambahkan CQ6 untuk menguji relasi inhibitor Kalsium -> Zat Besi.
// ============================================================================

// ----------------------------------------------------------------------------
// CQ1: Rekomendasi Menu Multi-Hop Berbobot + Explainability
// Skenario: Tujuan 'Weight Gain' + Kondisi 'Intoleransi Laktosa' (Menu Lazim)
// ----------------------------------------------------------------------------
MATCH (m:Makanan)-[:IS_A]->(k:KategoriPangan),
      (m)-[r:MEMILIKI_PROFIL]->(pg:ProfilGizi)-[d:MENDUKUNG]->(t:TujuanGizi {nama: 'Weight Gain'})
WHERE m.kelayakan_menu = 'Lazim'
  // Opsional: aktifkan baris di bawah untuk membatasi khusus menu Halal
  // AND m.status_halal = 'Halal'
  AND NOT (
    EXISTS { MATCH (:KondisiKhusus {nama: 'Intoleransi Laktosa'})-[:MELARANG]->(k) }
    AND coalesce(m.bebas_laktosa, false) = false
  )
  AND NOT EXISTS { MATCH (:KondisiKhusus {nama: 'Intoleransi Laktosa'})-[:MELARANG]->(pg) }
  AND NOT EXISTS { MATCH (:KondisiKhusus {nama: 'Intoleransi Laktosa'})-[:MELARANG]->(m) }
  AND NOT (
    EXISTS { MATCH (m)-[:MENGANDUNG]->(b:Bahan)<-[:MELARANG]-(:KondisiKhusus {nama: 'Intoleransi Laktosa'}) }
    AND coalesce(m.bebas_laktosa, false) = false
  )
RETURN m.id AS ID,
       m.nama AS Rekomendasi_Menu,
       k.nama AS Kategori_Pangan,
       m.status_halal AS Status_Halal,
       m.kalori AS Kalori_kkal,
       m.protein AS Protein_g,
       collect(DISTINCT pg.nama) AS Jalur_Penalaran_Profil,
       round(sum(r.bobot * d.bobot), 3) AS Skor_Kesesuaian
ORDER BY Skor_Kesesuaian DESC, m.protein DESC, m.kalori DESC
LIMIT 10;

// ----------------------------------------------------------------------------
// CQ1b: Rekomendasi Diet 'Weight Loss' Aman untuk 'Diabetes Melitus' & 'Hipertensi'
// ----------------------------------------------------------------------------
MATCH (m:Makanan)-[:IS_A]->(k:KategoriPangan),
      (m)-[r:MEMILIKI_PROFIL]->(pg:ProfilGizi)-[d:MENDUKUNG]->(t:TujuanGizi {nama: 'Weight Loss'})
WHERE m.kelayakan_menu = 'Lazim'
  AND NOT EXISTS {
    MATCH (c:KondisiKhusus)-[:MELARANG]->(k)
    WHERE c.nama IN ['Diabetes Melitus', 'Hipertensi']
  }
  AND NOT EXISTS {
    MATCH (c:KondisiKhusus)-[:MELARANG]->(m)
    WHERE c.nama IN ['Diabetes Melitus', 'Hipertensi']
  }
  AND NOT EXISTS {
    MATCH (c:KondisiKhusus)-[:MELARANG]->(pg)
    WHERE c.nama IN ['Diabetes Melitus', 'Hipertensi']
  }
  AND NOT EXISTS {
    MATCH (m)-[:MENGANDUNG]->(b:Bahan)<-[:MELARANG]-(c:KondisiKhusus)
    WHERE c.nama IN ['Diabetes Melitus', 'Hipertensi']
  }
RETURN m.id AS ID,
       m.nama AS Rekomendasi_Menu,
       k.nama AS Kategori_Pangan,
       m.status_halal AS Status_Halal,
       m.kalori AS Kalori_kkal,
       m.protein AS Protein_g,
       m.lemak AS Lemak_g,
       m.karbohidrat AS Karbohidrat_g,
       collect(DISTINCT pg.nama) AS Jalur_Penalaran_Profil,
       round(sum(r.bobot * d.bobot), 3) AS Skor_Kesesuaian
ORDER BY Skor_Kesesuaian DESC, m.protein DESC, m.kalori ASC
LIMIT 10;

// ----------------------------------------------------------------------------
// CQ2: Uji Pewarisan Taksonomi [:IS_A], Multi-Hop Bahan, & Exception Handling
// Menampilkan item yang DIBLOKIR oleh Kategori/Bahan vs LOLOS karena
// defeasible exception (bebas_laktosa = true) untuk Intoleransi Laktosa.
// ----------------------------------------------------------------------------
MATCH (m:Makanan)-[:IS_A]->(k:KategoriPangan)
OPTIONAL MATCH (m)-[:MENGANDUNG]->(b:Bahan)<-[:MELARANG]-(:KondisiKhusus {nama: 'Intoleransi Laktosa'})
OPTIONAL MATCH (c_k:KondisiKhusus {nama: 'Intoleransi Laktosa'})-[:MELARANG]->(k)
WITH m, k, c_k, collect(DISTINCT b.nama) AS Bahan_Terdeteksi
WHERE c_k IS NOT NULL OR size(Bahan_Terdeteksi) > 0 OR coalesce(m.bebas_laktosa, false) = true
RETURN m.id AS ID,
       m.nama AS Nama_Pangan,
       k.nama AS Kategori_Pangan,
       coalesce(m.bebas_laktosa, false) AS Bebas_Laktosa_Exception,
       Bahan_Terdeteksi,
       CASE
         WHEN coalesce(m.bebas_laktosa, false) = true THEN 'LOLOS (Exception Handling)'
         WHEN c_k IS NOT NULL THEN 'DIBLOKIR (Pewarisan Kategori IS_A)'
         WHEN size(Bahan_Terdeteksi) > 0 THEN 'DIBLOKIR (Multi-Hop Resep Bahan)'
         ELSE 'AMAN'
       END AS Keputusan_Penalaran
ORDER BY Keputusan_Penalaran, m.nama;

// ----------------------------------------------------------------------------
// CQ3: Deteksi Sinergi Penyerapan (Fe + Vitamin C) vs Inhibitor (Tanin Teh/Kopi)
// ----------------------------------------------------------------------------
MATCH (k_fe:KategoriPangan)<-[:IS_A]-(m_fe:Makanan)-[:MENGANDUNG]->(fe:ZatGizi {nama: 'Zat Besi'})
      <-[sin:MENINGKATKAN_PENYERAPAN]-(vc:ZatGizi {nama: 'Vitamin C'})
      <-[:MENGANDUNG]-(m_vc:Makanan)-[:IS_A]->(k_vc:KategoriPangan)
WHERE m_fe.kelayakan_menu = 'Lazim'
  AND m_vc.kelayakan_menu = 'Lazim'
  AND NOT EXISTS { MATCH (:KondisiKhusus {nama: 'Hipertensi'})-[:MELARANG]->(m_fe) }
  AND NOT EXISTS { MATCH (m_fe)-[:MENGANDUNG]->(:Bahan)<-[:MELARANG]-(:KondisiKhusus {nama: 'Hipertensi'}) }
  AND m_fe.id <> m_vc.id
WITH m_fe, k_fe, m_vc, k_vc, sin
ORDER BY m_vc.vitamin_c_mg DESC
WITH m_fe, k_fe, sin, collect({nama: m_vc.nama, kat: k_vc.nama, vitc: m_vc.vitamin_c_mg})[0] AS top_vc
RETURN m_fe.id AS ID,
       m_fe.nama AS Sumber_Zat_Besi,
       k_fe.nama AS Kategori_Fe,
       m_fe.zat_besi_mg AS Fe_mg_per_100g,
       top_vc.nama AS Pangan_Sinergi_VitC,
       top_vc.kat AS Kategori_VitC,
       top_vc.vitc AS VitC_mg_per_100g,
       sin.mekanisme AS Penjelasan_Sinergi
ORDER BY m_fe.zat_besi_mg DESC
LIMIT 10;

MATCH (m_inh:Makanan)-[:MENGANDUNG]->(inh:ZatGizi)-[h:MENGHAMBAT_PENYERAPAN]->(fe:ZatGizi {nama: 'Zat Besi'})
WHERE inh.nama = 'Tanin / Kafein'
RETURN m_inh.id AS ID,
       m_inh.nama AS Minuman_Inhibitor,
       inh.nama AS Senyawa_Penghambat,
       h.mekanisme AS Peringatan_Klinis
ORDER BY m_inh.nama;

// ----------------------------------------------------------------------------
// CQ4: Substitusi Pangan Alternatif Hibrida (Prioritas Intra-Kluster Louvain
//      + Fallback Kemiripan Profil & Zat Gizi Jaccard untuk 3-Lapis Kontraindikasi)
// Contoh: Pengganti aman untuk 'Keju' bagi penderita Intoleransi Laktosa + Kolesterol
// ----------------------------------------------------------------------------
MATCH (target:Makanan {nama: 'Keju'})
OPTIONAL MATCH (target)-[:MEMILIKI_PROFIL]->(t_pg:ProfilGizi)
WITH target, collect(DISTINCT t_pg.nama) AS target_pgs
MATCH (alt:Makanan)-[:IS_A]->(k_alt:KategoriPangan),
      (alt)-[:MEMILIKI_PROFIL]->(:ProfilGizi {nama: 'Tinggi Protein'})
WHERE alt.id <> target.id
  AND alt.kelayakan_menu = 'Lazim'
  AND NOT k_alt.nama IN ['Camilan, Kue & Gorengan', 'Bumbu, Lemak & Pelengkap', 'Minuman']
  // Kontraindikasi 3-lapis (Kategori IS_A + Bahan Resep + Item) untuk Laktosa & Kolesterol
  AND NOT (
    EXISTS { MATCH (:KondisiKhusus {nama: 'Intoleransi Laktosa'})-[:MELARANG]->(k_alt) }
    AND coalesce(alt.bebas_laktosa, false) = false
  )
  AND NOT EXISTS { MATCH (:KondisiKhusus {nama: 'Kolesterol Tinggi'})-[:MELARANG]->(k_alt) }
  AND NOT (
    EXISTS { MATCH (alt)-[:MENGANDUNG]->(:Bahan)<-[:MELARANG]-(:KondisiKhusus {nama: 'Intoleransi Laktosa'}) }
    AND coalesce(alt.bebas_laktosa, false) = false
  )
  AND NOT EXISTS {
    MATCH (c:KondisiKhusus)-[:MELARANG]->(alt)
    WHERE c.nama IN ['Intoleransi Laktosa', 'Kolesterol Tinggi']
  }
OPTIONAL MATCH (alt)-[:MEMILIKI_PROFIL]->(a_pg:ProfilGizi)
WITH target, target_pgs, alt, k_alt, collect(DISTINCT a_pg.nama) AS alt_pgs
WITH target, alt, k_alt,
     [x IN target_pgs WHERE x IN alt_pgs] AS shared_pgs,
     (alt.community_id = target.community_id) AS same_cluster
RETURN target.nama AS Pangan_Diblokir,
       target.community_id AS Kluster_Target,
       alt.community_id AS Kluster_Alternatif,
       CASE WHEN same_cluster THEN 'Intra-Kluster Louvain' ELSE 'Lintas-Kluster (Kemiripan Profil Gizi)' END AS Mode_Substitusi,
       alt.id AS ID,
       alt.nama AS Alternatif_Aman,
       k_alt.nama AS Kategori_Alternatif,
       alt.protein AS Protein_g,
       alt.kalori AS Kalori_kkal,
       alt.lemak AS Lemak_g,
       alt.kalsium_mg AS Kalsium_mg,
       shared_pgs AS Kesamaan_Profil
ORDER BY same_cluster DESC, size(shared_pgs) DESC, alt.protein DESC, alt.lemak ASC
LIMIT 10;

// ----------------------------------------------------------------------------
// CQ5: Evaluasi Sentralitas Graf (PageRank & Degree Centrality)
// ----------------------------------------------------------------------------
MATCH (pg:ProfilGizi)
OPTIONAL MATCH (m:Makanan)-[:MEMILIKI_PROFIL]->(pg)
OPTIONAL MATCH (pg)-[:MENDUKUNG]->(t:TujuanGizi)
RETURN pg.nama AS Simpul_ProfilGizi,
       count(DISTINCT m) AS Jumlah_Makanan_Terhubung,
       count(DISTINCT t) AS Jumlah_Tujuan_Didukung,
       round(coalesce(pg.pagerank, 0.0), 6) AS Skor_PageRank
ORDER BY Jumlah_Makanan_Terhubung DESC, Skor_PageRank DESC;

// ----------------------------------------------------------------------------
// CQ6 (Bonus v2.0): Peringatan Interaksi Kalsium Dosis Tinggi vs Zat Besi
// Menguji relasi (:ZatGizi {nama:'Kalsium'})-[:MENGHAMBAT_PENYERAPAN]->(:ZatGizi {nama:'Zat Besi'})
// pasca perbaikan 21 bug pemisah ribuan TKPI Kalsium.
// ----------------------------------------------------------------------------
MATCH (k:KategoriPangan)<-[:IS_A]-(m:Makanan)-[r:MENGANDUNG]->(ca:ZatGizi {nama: 'Kalsium'})
      -[h:MENGHAMBAT_PENYERAPAN]->(fe:ZatGizi {nama: 'Zat Besi'})
WHERE m.kelayakan_menu = 'Lazim'
  AND r.nilai >= 400.0
RETURN m.id AS ID,
       m.nama AS Pangan_Tinggi_Kalsium,
       k.nama AS Kategori_Pangan,
       r.nilai AS Kalsium_mg_per_100g,
       m.status_halal AS Status_Halal,
       h.mekanisme AS Peringatan_Interaksi_Fe
ORDER BY r.nilai DESC
LIMIT 10;
