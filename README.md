# Sistem Berbasis Pengetahuan Gizi Pangan Indonesia (RSBP)

Repositori proyek akhir mata kuliah Rekayasa Sistem Berbasis Pengetahuan (RSBP), Departemen Teknik Informatika, Institut Teknologi Sepuluh Nopember (ITS).

Dosen Pengampu: Dr. Adhatus Solichah Ahmadiyah, S.Kom., M.Sc.

Anggota Kelompok:
- Ageng Prayogo (5025241225)
- Farrel Prastita Ramadhan (5025241219)
- Safa Maulana Efendi (5025241227)

## Deskripsi Singkat

Proyek ini membangun basis pengetahuan pangan Indonesia berbasis Semantic Network menggunakan Neo4j dan aturan logika predikat (First-Order Logic) untuk rekomendasi menu harian sesuai tujuan gizi (Weight Loss, Weight Gain, Gizi Seimbang, Pemulihan Defisiensi Mikronutrien) dan penyaringan 6 kondisi kesehatan (Intoleransi Laktosa, Diabetes Melitus, Hipertensi, Kolesterol Tinggi, Anemia Defisiensi Besi, dan Asam Urat).

Basis pengetahuan terdiri dari 1.406 simpul (1.346 entri pangan lokal Indonesia, 13 kategori pangan, 21 bahan ekstrak resep, 8 profil gizi, 8 zat gizi, 6 kondisi khusus, dan 4 tujuan gizi) serta 9.498 relasi.

## Struktur Folder

- `input/`: dataset nutrisi terintegrasi (`indonesian_nutrition_enriched.csv`, `nutrition_resep_gabungan_CLEAN.xlsx`), dokumentasi sumber data (`DATA_SOURCES.md`), dan 7 file CSV siap muat di `input/neo4j_import/`.
- `code/cypher/`: skrip skema constraint (`01`), aturan basis pengetahuan (`02`), import CSV (`03`), kueri uji Competency Questions CQ1-CQ6 (`04`), evaluasi topologi dan proyeksi GDS (`05`), reset graf (`00`), serta stylesheet Neo4j Browser (`neo4j_style.grass`).
- `code/python/`: skrip pembersihan dan pengayaan dataset (`build_clean_dataset.py`) serta loader dan verifikasi Neo4j lintas OS (`load_and_verify_neo4j.py`).
- `web/` dan `index.html`: antarmuka web konsultasi gizi dan visualisasi subgraf interaktif.

## Cara Menjalankan

### 1. Reproduksi Dataset dan Data Web
Jalankan skrip ETL (tidak memerlukan library eksternal):

```bash
python code/python/build_clean_dataset.py
```

### 2. Import ke Neo4j
Opsi 1 - Menggunakan Python driver (Bolt):

```bash
pip install -r requirements.txt
python code/python/load_and_verify_neo4j.py --uri bolt://localhost:7687 --user neo4j --password <password> --reset
```

Opsi 2 - Menggunakan Neo4j Browser (`LOAD CSV`):
1. Salin semua file CSV di `input/neo4j_import/` ke folder `import/` pada instalasi Neo4j.
2. Jalankan skrip di `code/cypher/` secara berurutan dari `01_schema_constraints.cypher` sampai `05_graph_evaluation_gds.cypher`.
3. Untuk tampilan label di Neo4j Browser, ketik `:style` lalu masukkan file `code/cypher/neo4j_style.grass`.

### 3. Menjalankan Antarmuka Web
Buka file `web/index.html` langsung di browser, atau jalankan server lokal:

```bash
python -m http.server 8000
```

Kemudian buka `http://localhost:8000` di browser.
