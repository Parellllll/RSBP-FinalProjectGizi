// ============================================================================
// 02_knowledge_base_rules.cypher (v2.0)
// Pembentukan Simpul Konsep Inti, Aturan Domain, Interaksi Zat Gizi,
// dan Pewarisan Kontraindikasi Medis (Controlled Vocabulary)
// Perbaikan v2.0: Setiap simpul menyertakan properti `name` (sinkron dengan `nama`)
// agar Neo4j Browser / Aura / Bloom otomatis menampilkan nama simpul pada gelembung.
// ============================================================================

// 1. Tujuan Gizi (4 Sasaran Utama Proposal Bab 1.3)
UNWIND [
  {nama: 'Weight Loss', deskripsi: 'Diet defisit kalori dengan kepadatan gizi tinggi, rendah kalori & rendah lemak'},
  {nama: 'Weight Gain', deskripsi: 'Surplus kalori sehat dengan makanan padat energi, protein tinggi & karbohidrat kompleks'},
  {nama: 'Gizi Seimbang', deskripsi: 'Pemeliharaan status gizi harian seimbang (makro & mikronutrien)'},
  {nama: 'Pemulihan Defisiensi Mikronutrien', deskripsi: 'Peningkatan asupan zat besi (Fe), vitamin C, serat, dan pemulihan anemia'}
] AS row
MERGE (t:TujuanGizi {nama: row.nama})
SET t.name = row.nama,
    t.deskripsi = row.deskripsi;

// 2. Kondisi Khusus (5 Kondisi Proposal Bab 1.3 + Asam Urat hasil akuisisi dataset)
UNWIND [
  {nama: 'Intoleransi Laktosa', kolom: 'intoleransi_laktosa', deskripsi: 'Penghindaran produk susu/keju hewani dengan defeasible exception untuk produk bebas_laktosa'},
  {nama: 'Diabetes Melitus', kolom: 'diabetes', deskripsi: 'Pembatasan gula/pemanis sederhana dan beban karbohidrat tinggi'},
  {nama: 'Hipertensi', kolom: 'darah_tinggi', deskripsi: 'Pembatasan pangan dan bumbu tinggi natrium (>= 400 mg/100g atau garam/kecap/penyedap/terasi)'},
  {nama: 'Kolesterol Tinggi', kolom: 'kolesterol', deskripsi: 'Pembatasan jeroan, lemak jenuh/lemak tinggi (>= 10 g/100g), dan olahan santan/gorengan berlemak'},
  {nama: 'Anemia Defisiensi Besi', kolom: 'anemia_defisiensi_besi', deskripsi: 'Prioritas sumber zat besi & sinergi Vitamin C serta penghindaran inhibitor tanin/kafein (teh/kopi)'},
  {nama: 'Asam Urat', kolom: 'asam_urat', deskripsi: 'Pembatasan jeroan dan pangan berpurin sedang-tinggi (kondisi klinis ke-6 dari dataset gabungan)'}
] AS row
MERGE (c:KondisiKhusus {nama: row.nama})
SET c.name = row.nama,
    c.kolom_dataset = row.kolom,
    c.deskripsi = row.deskripsi;

// 3. Zat Gizi & Relasi Interaksi Biokimia (Sinergi & Inhibitor)
UNWIND [
  {nama: 'Protein Tinggi', akg: '60-65 g/hari', ambang: '>= 15.0 g/100g'},
  {nama: 'Serat Pangan', akg: '30-37 g/hari', ambang: '>= 3.0 g/100g'},
  {nama: 'Zat Besi', akg: '9-18 mg/hari', ambang: '>= 2.5 mg/100g'},
  {nama: 'Vitamin C', akg: '75-90 mg/hari', ambang: '>= 15.0 mg/100g'},
  {nama: 'Kalsium', akg: '1000 mg/hari', ambang: '>= 100.0 mg/100g'},
  {nama: 'Natrium', akg: '< 1500-2000 mg/hari', ambang: '>= 400 mg/100g atau bumbu natrium'},
  {nama: 'Laktosa', akg: 'Dibatasi pada intoleransi', ambang: 'Turunan susu hewani'},
  {nama: 'Tanin / Kafein', akg: 'Dibatasi saat makan sumber Fe', ambang: 'Teh & Kopi'}
] AS row
MERGE (z:ZatGizi {nama: row.nama})
SET z.name = row.nama,
    z.akg_referensi = row.akg,
    z.ambang_ekstraksi = row.ambang;

MATCH (vitc:ZatGizi {nama: 'Vitamin C'}),
      (fe:ZatGizi {nama: 'Zat Besi'}),
      (tanin:ZatGizi {nama: 'Tanin / Kafein'}),
      (ca:ZatGizi {nama: 'Kalsium'})
MERGE (vitc)-[:MENINGKATKAN_PENYERAPAN {
  mekanisme: 'Mereduksi Fe3+ (ferri) menjadi Fe2+ (ferro) yang jauh lebih mudah diserap usus halus',
  bobot: 0.95
}]->(fe)
MERGE (tanin)-[:MENGHAMBAT_PENYERAPAN {
  mekanisme: 'Polifenol tanin pada teh/kopi membentuk kompleks tidak larut dengan zat besi non-heme',
  bobot: 0.90
}]->(fe)
MERGE (ca)-[:MENGHAMBAT_PENYERAPAN {
  mekanisme: 'Konsumsi kalsium dosis tinggi bersamaan berkompetisi pada transporter DMT1 usus',
  bobot: 0.65
}]->(fe);

// 4. Profil Gizi & Pemetaan Bobot ke Tujuan Gizi
UNWIND [
  {nama: 'Tinggi Protein', aturan: 'protein >= 15.0 g/100g'},
  {nama: 'Padat Energi', aturan: 'kalori >= 250.0 kkal AND protein >= 8.0 g'},
  {nama: 'Rendah Kalori', aturan: 'kalori <= 120.0 kkal AND lemak <= 5.0 g'},
  {nama: 'Rendah Lemak', aturan: 'lemak <= 3.0 g/100g'},
  {nama: 'Tinggi Karbohidrat Kompleks', aturan: 'karbohidrat >= 30.0 g pada Makanan Pokok / Lauk Nabati'},
  {nama: 'Tinggi Gula / Kalori Kosong', aturan: 'kalori >= 200.0 kkal AND protein < 3.0 g pada Camilan/Minuman/Pelengkap'},
  {nama: 'Kaya Zat Besi', aturan: 'zat_besi_mg >= 2.5 mg/100g (non-inhibitor)'},
  {nama: 'Kaya Vitamin C', aturan: 'vitamin_c_mg >= 15.0 mg/100g (non-inhibitor)'}
] AS row
MERGE (pg:ProfilGizi {nama: row.nama})
SET pg.name = row.nama,
    pg.aturan = row.aturan;

MATCH (pg_tp:ProfilGizi {nama: 'Tinggi Protein'}),
      (pg_pe:ProfilGizi {nama: 'Padat Energi'}),
      (pg_rk:ProfilGizi {nama: 'Rendah Kalori'}),
      (pg_rl:ProfilGizi {nama: 'Rendah Lemak'}),
      (pg_kk:ProfilGizi {nama: 'Tinggi Karbohidrat Kompleks'}),
      (pg_gk:ProfilGizi {nama: 'Tinggi Gula / Kalori Kosong'}),
      (pg_fe:ProfilGizi {nama: 'Kaya Zat Besi'}),
      (pg_vc:ProfilGizi {nama: 'Kaya Vitamin C'}),
      (t_wg:TujuanGizi {nama: 'Weight Gain'}),
      (t_wl:TujuanGizi {nama: 'Weight Loss'}),
      (t_gs:TujuanGizi {nama: 'Gizi Seimbang'}),
      (t_pm:TujuanGizi {nama: 'Pemulihan Defisiensi Mikronutrien'})
MERGE (pg_tp)-[:MENDUKUNG {bobot: 0.95}]->(t_wg)
MERGE (pg_tp)-[:MENDUKUNG {bobot: 0.90}]->(t_wl)
MERGE (pg_tp)-[:MENDUKUNG {bobot: 0.85}]->(t_gs)
MERGE (pg_pe)-[:MENDUKUNG {bobot: 0.90}]->(t_wg)
MERGE (pg_rk)-[:MENDUKUNG {bobot: 0.95}]->(t_wl)
MERGE (pg_rl)-[:MENDUKUNG {bobot: 0.85}]->(t_wl)
MERGE (pg_rl)-[:MENDUKUNG {bobot: 0.85}]->(t_gs)
MERGE (pg_kk)-[:MENDUKUNG {bobot: 0.85}]->(t_wg)
MERGE (pg_kk)-[:MENDUKUNG {bobot: 0.80}]->(t_gs)
MERGE (pg_fe)-[:MENDUKUNG {bobot: 0.95}]->(t_pm)
MERGE (pg_fe)-[:MENDUKUNG {bobot: 0.75}]->(t_gs)
MERGE (pg_vc)-[:MENDUKUNG {bobot: 0.90}]->(t_pm)
MERGE (pg_vc)-[:MENDUKUNG {bobot: 0.75}]->(t_gs);

// 5. Aturan Kontraindikasi Tingkat Kategori, Profil, & Zat Gizi
MATCH (c_il:KondisiKhusus {nama: 'Intoleransi Laktosa'}),
      (c_dm:KondisiKhusus {nama: 'Diabetes Melitus'}),
      (c_ht:KondisiKhusus {nama: 'Hipertensi'}),
      (c_kol:KondisiKhusus {nama: 'Kolesterol Tinggi'}),
      (c_an:KondisiKhusus {nama: 'Anemia Defisiensi Besi'}),
      (c_au:KondisiKhusus {nama: 'Asam Urat'}),
      (pg_gk:ProfilGizi {nama: 'Tinggi Gula / Kalori Kosong'}),
      (z_lak:ZatGizi {nama: 'Laktosa'}),
      (z_na:ZatGizi {nama: 'Natrium'}),
      (z_tan:ZatGizi {nama: 'Tanin / Kafein'})
MERGE (c_dm)-[:MELARANG {tingkat: 'Profil', bobot: 0.95}]->(pg_gk)
MERGE (c_il)-[:MELARANG {tingkat: 'ZatGizi', bobot: 1.0}]->(z_lak)
MERGE (c_ht)-[:MELARANG {tingkat: 'ZatGizi', bobot: 0.90}]->(z_na)
MERGE (c_an)-[:MELARANG {tingkat: 'ZatGizi', peran: 'Inhibitor', bobot: 0.90}]->(z_tan);
