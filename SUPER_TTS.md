# Super TTS 1.0.0

A Modulkezelőből telepíthető Super TTS a Könyvek menübe kerül. A Teljes hangcsomag telepítése gomb egyszer letölti és ellenőrzi a 824 MB-os offline telepítőt. Külön Python vagy modellletöltés nincs. Telepítés után újra kell indítani a SuperDL-t. A telepítő a Könyvek 1.5.1 modult is tartalmazza.

40 profil: Piper Anna/Berta/Imre, Supertonic 3 (10), Multivox (24), MOSS Ava/Bella (2), MBROLA HU1 (1). Gyenge gépre Piper vagy Multivox ajánlott. A profilok nem minden esetben külön beszélők. A hangok a SuperDL könyvolvasójában és hangoskönyv-készítőjében érhetők el, nem Windows SAPI- vagy NVDA-hangok.

A FlexVoice a felhasználó meglévő saját példányát ismeri fel. Jogvédett FlexVoice-hangadat nincs a terjesztett csomagban. SAM, TruVoice és DECtalk saját példányaihoz vannak helyi adapterek, motorjaik nem részei a nyilvános csomagnak. Kokorónak nincs hivatalos magyar hangja.

## Források és licencek

- [Piper hangmodellek](https://huggingface.co/OHF-Voice/piper-voices): a kiválasztott magyar hangadatok CC0 licence és modellkártyái mellékelve.
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx): Apache 2.0; a használt fonemizáló forrása és licence mellékelve.
- [Supertonic 3](https://huggingface.co/Supertone/supertonic-3): a modell OpenRAIL-M licence mellékelve.
- [OpenMOSS](https://github.com/OpenMOSS): a használt ONNX modellek és kodek Apache 2.0 forrásai a csomag FORRASOK.json fájljában.
- Multivox 4: BME TTT, eredeti teljes csomag, dokumentáció és licenc mellékelve; ingyenes, változatlan továbbadás feltételeivel.
- [MBROLA](https://github.com/numediart/MBROLA) és [HU1 hangadat](https://github.com/numediart/MBROLA-voices/tree/master/data/hu1): motor és hangadat külön licence mellékelve; a HU1 értékesítése külön engedélyhez kötött.

A telepítő megőrzi az eredeti licenceket, forrásmegjelöléseket és a szükséges forráskódokat. A kész csomag ingyenes terjesztésre készült. A felolvasott szöveg helyben marad.

## Ellenőrzés

A teljes telepítő 3218 fájlja izolált telepítés után egyezik az összeállított csomaggal; a 40 profil szintézispróbája sikeres. A modul letöltési tesztjei ellenőrzik a hiteles csomagot, sérülést, megszakítást és sikertelen telepítést. Az eredeti motorok szerzői jogai megmaradnak.
