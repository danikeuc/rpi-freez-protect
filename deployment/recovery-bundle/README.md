# Obnovitveni paket: prvi, lokalni del

Ta ukazni program na računalniku Windows zgradi in preveri **offline** obnovitveni
paket iz datotek, ki jih je skrbnik že zbral in popisal. Sam ne bere trenutnega
stanja Pi-ja, Synologyja ali ESP naprav in ničesar ne zapisuje vanje. Za lokalni
zajem Pi-ja in uvoz njegove šifrirane kapsule glej
[postopek Pi](../pi-recovery-capture/README.md). Sedanji sistem s tem še ni
označen kot obnovljiv.

## Priprava

1. Namesti Python 3.12 in iz te delovne kopije ustvari okolje:

   ```powershell
   py -3.12 -m venv .venv-recovery
   .\.venv-recovery\Scripts\python.exe -m pip install '.[recovery]'
   ```

2. Pridobi **age v1.3.2** z [uradne strani izdaje](https://github.com/FiloSottile/age/releases/tag/v1.3.2).
   Zabeleži vir in preveri podpis oziroma kontrolno vsoto izdaje pred uporabo.
   Pot do `age.exe` podaj z `--age`. Program zavrne drugo različico.
3. Na varnem lokalnem disku izven OneDrive ustvari mapo za šifrirani podpisni
   ključ. Geslo za podpisni ključ in geslo za age hrani v upravljalniku gesel,
   **izven OneDrive**. Ne zapisuj ju v ukaz, skripto, okoljsko spremenljivko ali
   manifest. Javni ključ na drugem računalniku vpiši kot zaupanja vrednega po
   preverjenem prstnem odtisu.

Primeri spodaj so namenoma označeni z lažnimi potmi. `example-manifest.json`
vsebuje lažne identitete in neskladne hashe, zato ni dejanski vir za obnovo.

```powershell
$Recovery = '.\.venv-recovery\Scripts\recovery-bundle.exe'
& $Recovery init-trust --key 'C:\RecoveryKeys\signing.pem' --public-key 'C:\RecoveryKeys\trusted.pub' --onedrive-root 'D:\OneDrivePersonal'
```

Pred pečatenjem pripravi svojo datoteko draft JSON po primeru in potrdi vsako
identiteto, različico, metodo zajema, čas, velikost, SHA-256 ter klasifikacijo.
`environment`, NVS, polna slika bliskovnega pomnilnika, tokeni, podatki Bridgea
in Docker slika so zasebni. Zasebnih datotek, žetonov ali njihovih imen ne
kopiraj v javno dokumentacijo. Manjkajoči ali spremenjeni vhod prekine pečatenje.

```powershell
& $Recovery seal --draft 'C:\RecoveryStage\draft.json' --staging 'C:\RecoveryStage\files' --output 'C:\RecoveryBundles\bundle-2026-10-20' --age 'C:\Tools\age\age.exe' --signing-key 'C:\RecoveryKeys\signing.pem'
& $Recovery verify --bundle 'C:\RecoveryBundles\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub'
& $Recovery verify-private --bundle 'C:\RecoveryBundles\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub' --age 'C:\Tools\age\age.exe' --scratch 'C:\EncryptedRecoveryScratch'
```

Če osnutek izhaja iz `recovery-pi import`, uporabi `draft.json` in `staging`
iz izbrane lokalne delovne mape kot `--draft` in `--staging`. Pečatenje ne
spremeni morebitnega statusa Light `incomplete`: dokler ne obstaja ločen zajem
VM-adapterja, je izbor omejen na Freeze Protect.

`verify-private` zahteva age geslo na interaktivnem terminalu in obstoječo
lokalno delovno mapo `--scratch` na šifriranem disku, izven OneDrive. Lastnik
mape mora biti trenutni uporabnik; branje je omejeno nanj, `SYSTEM` in
`Administrators`. Zasebni arhiv se za pregled dešifrira samo pod to mapo;
program začasne datoteke po koncu odstrani, ne obljublja pa varnega brisanja
zgodovine diska.

## OneDrive in neodvisen pregled

```powershell
& $Recovery copy-onedrive --bundle 'C:\RecoveryBundles\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub' --onedrive-root 'D:\OneDrivePersonal'
```

`--onedrive-root` mora biti točna obstoječa korenska mapa **osebnega** OneDrive,
ki jo Windows trenutno izpostavi kot `OneDriveConsumer`. Poslovna mapa, podmapa,
simbolna povezava ali nejasna identiteta se zavrnejo. Pred kopiranjem preveri
pot v nastavitvah OneDrive; program je ne ugiba. Podpisni ključ in gesla ostanejo
izven te mape.

Rezultat `copy_pending` pomeni samo lokalno kopijo. Počakaj, da odjemalec
OneDrive potrdi končano sinhronizacijo vseh datotek. Shrani redigirano dokazilo
brez poverilnic in šele nato ustvari potrdilo `uploaded`:

Program najprej sestavi in preveri začasno kopijo poleg podane OneDrive mape;
šele preverjeno mapo preimenuje vanjo. Zato naj `--onedrive-root` kaže na
dejansko korensko mapo za sinhronizacijo, ne na podmapo znotraj nje.

```powershell
& $Recovery record-uploaded --bundle 'C:\RecoveryBundles\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub' --signing-key 'C:\RecoveryKeys\signing.pem' --evidence-file 'C:\RecoveryEvidence\sync-redacted.txt' --sync-confirmed
```

Na **drugem računalniku Windows** paket prenesi iz oblaka v lokalno mapo izven
izvorne OneDrive mape. Vnesi izvorno ime računalnika in izvorno pot OneDrive;
primer preveri podano identiteto računalnika in zavrne izvorno mapo. To je
operaterjev dokaz o drugem računalniku, ne kriptografsko potrjena identiteta
stroja. Šifrirani podpisni ključ prenesi po zasebni poti iz upravljalnika gesel.

```powershell
& $Recovery verify-download --download 'C:\DownloadedRecovery\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub' --signing-key 'C:\RecoveryKeys\signing.pem' --origin-machine-id 'ORIGIN-PC' --origin-onedrive-root 'D:\OneDrive\Recovery'
```

Vrnjena podpisana potrdila `receipts/*.json` prenesi nazaj in vsako uvozi:

```powershell
& $Recovery import-receipt --bundle 'C:\RecoveryBundles\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub' --receipt 'C:\ImportedReceipts\receipt.json'
```

## Preizkus obnove in status

Obnovo strojne opreme izvedi po posebej odobrenem postopku za posamezno
napravo, z odklopljenimi bremeni. Za Freeze Protect ostane 24 V dovod ventilov
odklopljen in zahtevano stanje DRAIN. Ta program **ne izvede obnove ali ukaza
ventilom**; podpisano potrdilo samo zabeleži. Po dejanskem pregledu redigiranega
dokazila zapiši rezultat za točno napravo:

```powershell
& $Recovery record-restore --bundle 'C:\RecoveryBundles\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub' --signing-key 'C:\RecoveryKeys\signing.pem' --component 'pi_freeze' --device 'pi-a' --evidence-file 'C:\RecoveryEvidence\restore-redacted.txt' --result passed --reviewed
& $Recovery status --bundle 'C:\RecoveryBundles\bundle-2026-10-20' --trusted-key 'C:\RecoveryKeys\trusted.pub'
```

`prepared_not_tested` pomeni le lokalno preverjen paket. `uploaded` pomeni
podpisano izjavo o koncu sinhronizacije. `cloud_verified` pomeni preverjeno
preneseno kopijo na drugem računalniku in uvoženo potrdilo. `recoverable` se
pojavi šele s temi dokazili in uspešnim podpisanim preizkusom obnove za isti
podpisani manifest, komponento in identiteto naprave. Potrdilo `failed` za
katerokoli fazo vrne oceno `failed_evidence` in je v istem paketu ni mogoče
preklicati s starejšim ali novim potrdilom `passed`; za nov poskus zgradi nov
paket. Repo testi, kopija v oblak in uspešen
podpis sami po sebi ne dokazujejo fizične obnove.
