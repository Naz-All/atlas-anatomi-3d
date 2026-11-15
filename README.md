# Atlas Anatomi 3D

Atlas anatomi 3D berlapis untuk belajar, berjalan di browser. Tubuh bisa "dikupas" lapis demi lapis: kulit, otot, tulang, organ dalam, jantung, pembuluh darah, saraf, dan indra. Setiap bagian bisa diklik untuk melihat namanya dalam gaya bahasa ringan atau istilah kesehatan.

Sekarang ada dua badan. Badan perempuan (tahap 2, dibuka pertama) dirakit dari data asli perempuan (organ HuBMAP HRA, tulang BoneHub, otot tungkai Andreassen dkk., otot punggung dalam dari CT-nya), ditambah bagian yang dipasang dari model laki-laki dan ditandai begitu. Badan laki-laki berasal dari BodyParts3D. Jantung berdetak, aliran darah, dan napas menyusul di tahap berikutnya. Rancangan lengkapnya ada di [`docs/superpowers/specs/2026-10-23-atlas-anatomi-3d-design.md`](docs/superpowers/specs/2026-10-23-atlas-anatomi-3d-design.md).

## Menjalankan

Butuh Node.js 22 atau lebih baru.

```sh
npm install
npm run dev
```

Buka <http://localhost:5173>. Tambahkan `?fps=1` di alamat untuk melihat penghitung fps.

### Dari HP

Sambungkan HP ke Wi-Fi yang sama dengan laptop, lalu jalankan:

```sh
npm run dev:hp
```

Buka `http://<IP-laptop>:5173` di browser HP. Alamat IP laptop ditampilkan Vite di terminal, di baris `Network`.

## Cara pakai

- **Atas:** pilih badan, ganti gaya **Istilah** (Ringan / Kesehatan), dan cari bagian tubuh.
- **Bawah:** nyalakan atau matikan lapisan. Tombol **Semua sistem** membuka daftar per sistem.
- **Kanan:** tampak Depan, Samping, Belakang, atau Awal; **Tembus pandang**; slider **Urai**; dan **Sorot bagian dipasang** (mewarnai semua bagian badan perempuan yang dipasang dari model laki-laki).
- **Klik atau ketuk** satu bagian untuk melihat nama, sistem, sisi, asal dan sumber datanya, serta catatannya bila ada, lalu Isolasi, Sembunyikan, atau Fokus.

## Membangun ulang data

Data olahan sudah ada di `public/models/`, jadi langkah ini tidak wajib. Untuk membangunnya ulang dari sumber, butuh Python 3.13:

```sh
cd pipeline
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
cd ..
npm run models:male
```

Perintah itu mengunduh BodyParts3D ke `data/raw/` (sekitar 143 MB, server sumbernya lambat), mengubahnya menjadi GLB per sistem di `data/work/`, menyederhanakan dan mengompresnya ke `public/models/male/`, lalu memvalidasi hasilnya. `npm run models:validate -- male` hanya menjalankan validasinya.

### Badan perempuan

Badan perempuan dirakit dari empat sumber (lihat [`ATTRIBUTION.md`](ATTRIBUTION.md)). Satu file harus diunduh sendiri lewat browser, karena situsnya menolak unduhan skrip:

1. Buka https://digitalcommons.du.edu/visiblehuman/1/
2. Klik **Download** di samping "Final 3D STL Models (87.8 MB)".
3. Simpan file `.zip` itu di folder `data/raw/andreassen/` (buat foldernya bila belum ada).

Lalu jalankan:

```sh
npm run models:female
```

Perintah itu mengunduh sendiri HRA (374,5 MB) dan BoneHub (289,5 MB, 143 file) ke `data/raw/`, juga BodyParts3D bila belum ada. Setelah itu ia menaruh tulang BoneHub ke pose berdiri HRA, memindah otot Andreassen dan bagian BodyParts3D yang dipasang, memeriksa semuanya (sisi kiri/kanan, nama ganda, bagian yang menembus kulit, paru di dalam rongga rusuk, otak di dalam tengkorak), lalu menulis `public/models/female/`. Angka pemeriksaannya ada di `data/work/female/build-report.json`. Langkah Python butuh waktu sekitar setengah jam. Langkah optimasi memakai memori Node yang dinaikkan (`--max-old-space-size=8192`), jadi siapkan RAM sekitar 8 GB.

Kalau zip Andreassen belum ada, perintah berhenti dengan pesan berisi langkah di atas.

## Tes

```sh
npm test
npm run typecheck
cd pipeline && .venv/Scripts/python -m pytest -q
```

Tes yang memakai data asli (`data/raw/`) dilewati secara bawaan. Jalankan dengan `cd pipeline && .venv/Scripts/python -m pytest -m realdata -q` setelah data diunduh.

## Lisensi

- Kode: MIT, lihat [`LICENSE`](LICENSE).
- Data anatomi: lisensi masing-masing sumber, lihat [`ATTRIBUTION.md`](ATTRIBUTION.md). Atribusinya juga bisa dibuka dari tombol **Sumber data** di dalam atlas.
