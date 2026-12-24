# Sumber data anatomi

Kode aplikasi ini berlisensi MIT (lihat `LICENSE`). Data anatomi **tidak**: setiap sumber di bawah punya lisensinya sendiri, dan atribusinya wajib ikut setiap kali data ini disebarkan.

## BodyParts3D — badan laki-laki

BodyParts3D, © The Database Center for Life Science, licensed under CC Attribution 4.0 International.

- Lisensi: https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html
- Unduhan: https://dbarchive.biosciencedbc.jp/en/bodyparts3d/download.html
- Teks lisensi: https://creativecommons.org/licenses/by/4.0/
- Data yang dipakai: `isa_BP3D_4.0_obj_99.zip` (BodyParts3D 4.0, 2.234 mesh) serta tabel `isa_*` dan `partof_*` untuk nama dan hubungan konsep.
- Publikasi: Mitsuhashi dkk. (2009), *BodyParts3D: 3D structure database for anatomical concepts*. https://doi.org/10.1093/nar/gkn613

Komentar di dalam file OBJ masih menyebut lisensi lama CC BY-SA 2.1 Japan. Halaman lisensi resmi di atas (diperbarui 27 Februari 2025) menggantikannya dan secara tegas mengizinkan penyebaran ulang dan adaptasi di bawah CC BY 4.0.

**Adaptasi yang dilakukan:**

- satuan dan sumbu diubah dari milimeter dengan Z ke atas menjadi meter dengan Y ke atas (sumbu `(x, z, −y)`);
- seluruh badan digeser supaya berdiri di lantai (y = 0) dan berada di tengah;
- titik-titik yang diulang file OBJ di sepanjang sambungan mesh disatukan, supaya bayangan permukaan tidak patah di sambungan itu; otot yang segitiganya besar (rata-rata sisi lebih dari 4 mm) dan permukaannya tertutup dibagi halus sekali (*loop subdivision*), dengan segitiga ganda yang tebalnya nol dibuang dulu;
- bagian yang menembus lapisan luar kulit (misalnya vena saphena magna, traktus iliotibial, tepi gastrocnemius, platysma, dan tulang rawan hidung) dibawa ke 0,5 mm di bawah kulit, paling jauh 12 mm, dengan peralihan halus; bagian ini bercatatan "bentuknya disesuaikan". Mata, telinga luar, bibir, rambut, dan kuku dibiarkan, karena memang berada di permukaan;
- klavikula kiri dan kanan digeser 2–2,5 mm menjauhi sternum, karena di BodyParts3D keduanya masuk ke manubrium 5–6 mm; keduanya bercatatan "posisinya disesuaikan";
- setiap mesh disederhanakan dengan meshoptimizer (batas galat 0,2% dari ukuran bagian itu; kulit 0,01%), lalu dikuantisasi dan dikompres dengan `EXT_meshopt_compression`;
- setiap bagian dikelompokkan ke satu sistem tampilan (kulit, otot, tulang, organ, jantung, arteri, vena, saraf, dan seterusnya) berdasarkan pohon IS-A dan PART-OF BodyParts3D, ditambah aturan nama; aturannya ada di `pipeline/atlas_pipeline/systems.py`. Retinakulum fleksor pergelangan tangan termasuk sendi dan jaringan ikat (sebelumnya salah masuk indra karena namanya mengandung "retina").

Semua 2.234 mesh tetap ada, dan setiap bagian menyimpan ID file BodyParts3D (`sourceRef`) serta ID konsep FMA (`fma`) di `public/models/male/manifest.json`.

**Di badan perempuan**, bagian yang tidak ada di sumber perempuan (misalnya otot lengan, badan, dan kepala, saraf tepi, banyak pembuluh, tulang rawan iga, dan hioid) diambil dari BodyParts3D lalu dipasang: dipindah dengan *thin-plate spline* dari pasangan tulang laki-laki ke tulang perempuan (tulang panjang diregang ujung-ke-ujung, karena tulang laki-laki 9–45 mm lebih panjang), lalu dari kulit laki-laki ke kulit perempuan. Bagian yang masih menonjol keluar dimampatkan ke bawah kulit dengan urutan kedalamannya dijaga, supaya tonjolannya tidak tergencet rata. Permukaan otot yang dipasang lalu dihaluskan (Taubin, 25 putaran, ukurannya tetap) karena pelengkungan tadi membuatnya berkerut; titik-titik sambungan mesh disatukan dulu, supaya setiap potongan tidak menyusut sendiri-sendiri dan otot tidak berserabut. Bentuknya perkiraan. Bagian ini selalu berlabel "Dipasang dari model laki-laki" di panel info, dan tombol **Sorot bagian dipasang** mewarnai semuanya.

## HuBMAP Human Reference Atlas — organ badan perempuan

*3D Reference Organ Set* (united female, v1.10) dari HuBMAP Human Reference Atlas, © Human Reference Atlas Consortium, licensed under CC Attribution 4.0 International.

- Teks lisensi: https://creativecommons.org/licenses/by/4.0/
- Situs: https://humanatlas.io/
- Unduhan: https://cdn.humanatlas.io/digital-objects/ref-organ/united-female/v1.10/assets/3d-vh-f-united.glb
- Publikasi: Börner dkk. (2021), *Anatomical structures, cell types and biomarkers of the Human Reference Atlas*, Nature Cell Biology 23:1117–1128. https://doi.org/10.1038/s41556-021-00788-6

**Adaptasi yang dilakukan:**

- plasenta, amnion, dan tali pusat tidak dipakai;
- tulang yang juga ada di BoneHub, ligamen dan tulang rawan lutut yang juga ada di Andreassen, serta tambalan permukaan hati dan hilum paru yang menumpuk di atas mesh lain tidak dipakai;
- setiap mesh disederhanakan, dikuantisasi, dan dikompres seperti BodyParts3D;
- setiap bagian dikelompokkan ke satu sistem tampilan; aturannya ada di `pipeline/atlas_pipeline/hra_parts.py`.

Setiap bagian menyimpan nama node HRA (`sourceRef`) serta ID FMA atau UBERON-nya di `public/models/female/manifest.json`.

## BoneHub — tulang badan perempuan

*Visible Human Full-Skeleton 3D Bone Models*, Alavi dan Asseln (2026), licensed under CC Attribution 4.0 International.

- Teks lisensi: https://creativecommons.org/licenses/by/4.0/
- Unduhan: https://huggingface.co/datasets/BoneHub/visible-human-3d-models (143 file STL perempuan)
- Sitasi: https://doi.org/10.57967/hf/10464

**Adaptasi yang dilakukan:**

- satuan dan sumbu diubah dari milimeter dengan Z ke atas menjadi meter dengan Y ke atas;
- tulang batang tubuh, kepala, dan rusuk dipindah bersama dengan satu transformasi kaku ditambah skala, dicocokkan ke kerangka HRA;
- tulang paha, tempurung lutut, dan betis dicocokkan satu per satu ke tulang HRA;
- gelang bahu, lengan, tangan, dan telapak kaki diputar di sendinya agar masuk ke kulit HRA yang berpose berdiri; bagian ini bercatatan "posisinya disesuaikan";
- bahu dan lengan atas kanan dicocokkan ke cerminan sisi kiri (kulit HRA hampir simetris), supaya kedua bahu sama;
- tangan ditaruh mengikuti jari-jari kulit HRA, lalu lengan dibawa ke tangan seperti lengan sungguhan bergerak: humerus berputar di bahu, ulna mengikuti humerus lewat engsel siku, dan radius berputar mengelilingi ulna (pronasi). Sendi siku dan sendi radius-ulna dibiarkan seperti di CT; sisa yang tidak terjangkau tertinggal sebagai celah di pergelangan;
- radius dan ulna kanan terpotong di CT (ulna kurang 85 mm), jadi lengan kanan dari humerus sampai pergelangan diganti dengan humerus, radius, dan ulna kiri yang dicerminkan dan dicocokkan ke humerus kanan, sehingga siku kanan adalah cerminan siku kiri yang utuh; ketiganya bercatatan "dicerminkan";
- mulut di CT terbuka, sedangkan wajah kulit HRA tertutup, jadi rahang bawah diputar 10° di sendinya sampai dagu sekitar 10 mm di bawah kulit;
- kaki diputar di pergelangan supaya masuk ke kulit dan hanya boleh bergeser 6 mm, karena tiap milimeter geseran membuat talus masuk ke tibia;
- ujung tulang yang menyentuh atau menembus kulit HRA (ujung jari tangan dan kaki, tumit) ditekuk masuk sampai 0,5 mm di bawah kulit, paling jauh 8 mm, dengan peralihan halus ke bagian tulang di sekitarnya; bagian ini bercatatan "bentuknya disesuaikan";
- jari pada CT tertekuk karena tangan terbaring di pemindai, dan BoneHub menggabungkan falang satu jari menjadi satu mesh. Mesh jari itu diluruskan mengikuti garis tengahnya, diarahkan ke ujung jari kulit, diperpanjang atau diperpendek sampai 20% (ibu jari bersama tulang telapaknya sampai 15%), dan dirampingkan sampai 25% bila lebih gemuk daripada jari kulit; bagian ini bercatatan "bentuknya disesuaikan";
- bentuk tulang lain tidak diubah, lalu mesh disederhanakan, dikuantisasi, dan dikompres.

Keterbatasan sumber: radius dan ulna kanan terpotong di CT (lihat di atas), falang digabung per jari, dan tidak ada tulang rawan iga, hioid, maupun sesamoid kaki (ketiganya dipasang dari BodyParts3D).

## Andreassen dkk. (2023) — otot dan sendi tungkai perempuan

Andreassen, T. E., Hume, D. R., Hamilton, L. D., Walker, K. E., Higinbotham, S. E., & Shelburne, K. B. (2023). *Three Dimensional Lower Extremity Musculoskeletal Geometry of the Visible Human Female and Male.* Scientific Data 10:34. https://doi.org/10.1038/s41597-022-01905-2. Licensed under CC Attribution 4.0 International.

- Teks lisensi: https://creativecommons.org/licenses/by/4.0/
- Data: https://doi.org/10.56902/COB.vh.2022.1 (unduhan lewat https://digitalcommons.du.edu/visiblehuman/1/, file *Final 3D STL Models*)

**Adaptasi yang dilakukan:**

- dipakai 76 otot tungkai (38 per sisi), ligamen lutut, dan tulang rawan sendi; tulang dan lemaknya tidak dipakai;
- data ini hanya berisi perut otot. Tendonnya diambil dari otot BodyParts3D yang sama, yang dipasang dari model laki-laki: hanya bagian tipis di luar perut otot perempuan yang dipakai, dan ujung yang bertemu perut otot disambungkan ke perut otot itu ("Proximal/Distal tendon of …", berlabel dipasang dari model laki-laki);
- kerangka koordinatnya diluruskan ke BoneHub (satu CT yang sama) lewat femur dan tibia, lalu semuanya dipindah dengan *thin-plate spline* mengikuti tempat tulang BoneHub ditaruh;
- bagian yang menonjol keluar kulit dibawa ke bawahnya, lalu permukaannya dihaluskan (Taubin, 25 putaran, ukurannya tetap) supaya tidak bergerigi;
- mesh disederhanakan, dikuantisasi, dan dikompres.

## TotalSegmentator pada CT Visible Human Female — otot punggung dalam perempuan

Otot punggung dalam kiri dan kanan (erector spinae dan transversospinalis, digabung per sisi) disegmentasi otomatis dari CT Visible Human Female.

- CT: *Visible Human Full-Skeleton 3D Bone Models* (BoneHub), berkas `CT/Image/02_Female.nii.gz`, CC Attribution 4.0 International. https://huggingface.co/datasets/BoneHub/visible-human-3d-models
- Alat: TotalSegmentator (Apache-2.0), model `total` mode cepat (3 mm). Wasserthal dkk. (2023), *TotalSegmentator: Robust Segmentation of 104 Anatomic Structures in CT Images*, Radiology: Artificial Intelligence. https://doi.org/10.1148/ryai.230024

**Adaptasi yang dilakukan:**

- label `autochthon_left` dan `autochthon_right` diubah menjadi mesh (dihaluskan, serpihan lepas dibuang) dengan `pipeline/tools/totalseg_meshes.py`; hasilnya disimpan di `pipeline/assets/totalseg/`;
- dipindah mengikuti tempat tulang BoneHub ditaruh, sama seperti otot Andreassen, lalu dibawa ke bawah kulit dan dihaluskan;
- otot BodyParts3D yang dipasang dan sebagian besar terletak di dalam mesh ini tidak dipakai, supaya jaringan yang sama tidak tampil dua kali.

Keterbatasan: ini segmentasi otomatis beresolusi 3 mm tanpa koreksi tangan, jadi bentuknya kasar dan otot-otot di dalamnya tidak dipisah per nama.

## Wikidata — nama Indonesia dan Latin

Label bahasa Indonesia dan Latin diambil dari Wikidata, yang didedikasikan ke domain publik di bawah CC0 1.0.

- Sumber: https://www.wikidata.org/ (properti P1402, Foundational Model of Anatomy ID, dan P1554, UBERON ID)
- Lisensi: https://creativecommons.org/publicdomain/zero/1.0/
- Cache: `pipeline/cache/wikidata-fma-labels.json` dan `pipeline/cache/wikidata-uberon-labels.json`

Label dicocokkan lewat ID FMA (atau UBERON untuk bagian HRA yang tidak punya FMA), bukan lewat nama. Kalau satu ID dimiliki beberapa item, dipakai item dengan nomor Q terkecil. Bagian yang tidak punya label tampil dengan nama gaya lain atau nama Inggris; nama tidak ditebak.

## Human-Atlas — acuan teknik

[Human-Atlas](https://github.com/slorksmo/Human-Atlas) (MIT) dipakai sebagai acuan cara mengolah BodyParts3D, menggabungkan geometri per sistem, dan memilih bagian. Tidak ada kode Human-Atlas yang disalin ke repo ini.
