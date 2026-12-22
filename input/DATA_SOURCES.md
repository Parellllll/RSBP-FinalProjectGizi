# Sumber Data dan Perlakuan Data

Folder `input/` berisi dataset bersih hasil penggabungan, validasi anomali, dan pengayaan atribut yang digunakan pada graf Neo4j serta aplikasi web.

## Sumber Data

1. Indonesian Food and Drink Nutrition Dataset (Anas Fikri Hanif, 2023): 1.346 entri makanan dan minuman Indonesia (kalori, protein, lemak, karbohidrat, URL gambar).
   https://www.kaggle.com/datasets/anasfikrihanif/indonesian-food-and-drink-nutrition-dataset
2. Indonesian Food Recipes Dataset (Albert Nathaniel, 2024): 14.945 resep masakan Indonesia yang dikurasi menjadi 289 resep tervalidasi dan diekstrak menjadi 21 simpul `:Bahan` (1.340 relasi `MENGANDUNG`).
   https://www.kaggle.com/datasets/albertnathaniel12/food-recipes-dataset
3. Tabel Komposisi Pangan Indonesia (TKPI) / Panganku (Kemenkes RI, 2020): 987 item terpetakan untuk pengayaan Zat Besi, Vitamin C, Kalsium, Natrium, dan Serat beserta kode TKPI.
   https://www.panganku.org/
4. Permenkes RI No. 28 Tahun 2019 tentang Angka Kecukupan Gizi (AKG): acuan ambang batas profil gizi, kondisi khusus, dan interaksi penyerapan zat gizi.

## Daftar File

- `indonesian_nutrition_enriched.csv`: dataset master terintegrasi (1.346 baris).
- `nutrition_resep_gabungan_CLEAN.xlsx`: workbook Excel 3 sheet (`Gabungan_Clean`, `Ringkasan_Audit`, `Keterangan`).
- `neo4j_import/`: 7 file CSV untuk import ke Neo4j (`nodes_makanan.csv`, `nodes_kategori.csv`, `nodes_bahan.csv`, `rels_makanan_bahan.csv`, `rels_makanan_kondisi.csv`, `rels_makanan_profil_gizi.csv`, `rels_makanan_zat_gizi.csv`).

## Perlakuan Data (Cleaning dan Enrichment)

1. Koreksi 15 anomali makronutrien (karbohidrat > 100 g, total makro > 100 g, salah salin kolom pada Bubur dan Pepaya segar, serta typo TKPI pada Santan dan Kue Koya) dan penandaan 4 pasang duplikat nama menggunakan kunci primer `id`.
2. Koreksi 49 nilai mikronutrien TKPI >= 1.000 mg (28 natrium dan 21 kalsium) yang sebelumnya terbaca 1/1000x akibat titik pemisah ribuan, sehingga menutup 6 false negative Hipertensi dan memulihkan 26 relasi Natrium serta 21 relasi Kalsium.
3. Pembersihan 7 typo spasi ganda pada nama makanan.
4. Penambahan properti `name` (sinkron dengan `nama`) pada seluruh simpul agar Neo4j Browser menampilkan nama asli entitas secara otomatis.
5. Penambahan atribut `status_halal` (1.318 Halal, 28 Non-Halal) dan `kelayakan_menu` (1.240 Lazim, 71 Bahan Baku/Sampingan, 35 Terbatas/Ekstrem) untuk menyaring rekomendasi menu konsumsi harian.
