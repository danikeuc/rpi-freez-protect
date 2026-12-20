# Zajem Pi-ja za obnovitveni paket

To je postopek za **lokalni** zajem nameščenega Freeze Protect Pi-ja in uvoz
šifrirane kapsule na Windows računalnik. Trenutni testni rezultat temelji na
sintetičnih datotekah; ne pomeni, da je bila dejanska naprava zajeta ali
obnovljena. Nadaljnje pečatenje in oblačni koraki so v
[navodilih za obnovitveni paket](../recovery-bundle/README.md).

## Profil za zajem in obnovo

Zajem pričakuje celoten pregledani profil Pi 4. Pri osnovi Debian 13 mora
zapis `/boot/dietpi/.version` potrditi polja 10/6/2 iz
[diagnostike 18. oktobra](../../docs/evidence/2026-10-18-dietpi-system-diagnostic.md).
Sam Debian ne zadostuje. Drugačna različica zahteva pregled profila.
Kapsula ohrani oznako platforme `dietpi`.

Vsak dodatek mora imeti
pravo ime, vsebino in lastnika. Lokalni systemd mora uporabljati prav te
datoteke brez čakajočega ponovnega nalaganja. Če kakšna manjka ali se
razlikuje, zajem ustavi. Dodatkov zaradi zajema ne odstranjuj.

| Sklop | Kaj preveriti na nadomestni napravi pred ločenim prevzemom |
| --- | --- |
| Hub | Osnovno enoto, `30-node-red-readiness.conf`, `35-time-ready.conf` in prehod `freeze-protect-display.conf`. |
| Parni GPIO | Enoto z `40-paired-gpio.conf`, `Restart=no`, okolje `paired-gpio.env`, Python 3.13 in `gpiod 2.3.0`. Zasebni arhiv hrani opis okolja, metapodatke in preverjene module. Interpreter in združljivo okolje je treba pripraviti ločeno. |
| Luč | Krmilnik z `35-time-ready.conf`, gonilnik brez dodatkov, javni prehod `light-camera.conf` in zasebni `light-dial.conf`. Ločen adapter kamere na VM zahteva lasten zajem. |
| Skupna ura | Primerjaj `freeze-protect-time-ready.service` in pripadajočo skripto pri obeh komponentah. Pri skupni obnovi se morata kopiji ujemati. |

Vsaka komponenta ima svoj `public-restore-map.json`, vključno s potjo do
izvornega okolja za `installed-package.tar`. Zasebne poti ostanejo v
šifriranem seznamu `restore-map.json`. Primerjaj vsebino in kontrolne vsote
z odobrenimi viri. Samo ujemanje z lokalnim `RECORD` ne potrjuje izvora kode.
Oznaki `paired-gpio-migration-approved` in `commissioned` se ne prenašata.
Vsaka nadomestna naprava potrebuje svojo odobritev in nov zapis preverjanja.

## Pred dejanskim zajemom

Skrbnik na sami Pi konzoli preveri identiteto Raspberry Pi 4 Model B,
nameščeni sistem in storitve, trenutno stanje DRAIN/OFF ter fizično odklopi
24 V dovod ventilov in breme luči. Odčitani GPIO ne potrjuje položaja ventilov.
Zajem ne pošilja ukazov izhodom in ne uporablja SSH. Če se identiteta, vir ali
stanje ne ujema, se postopek ustavi; storitev se ne zaganja ponovno in zajema
se ne ponovi na slepo. Za posege v napravo veljata še
[navodilo za komisijo](../WORKSTATION_CODEX_COMMISSIONING.md) in
[omejeni operaterski postopek](../workstation-codex/CODEX_COMMISSIONING_PROMPT.md).

Na Pi-ju pripravi `/var/lib/pi-recovery-private` kot obstoječo mapo v lasti
`root` z dovoljenji `0700` na sistemskem disku; ne sme biti povezava ali
priklopljen USB oziroma omrežni disk. Na zunanjem USB disku ločeno pripravi
prostor za šifrirano kapsulo. Pred izvozom na fizični konzoli pripravi javne
kandidate v **novi** podmapi zasebne lokalne mape:

```sh
recovery-pi review-public --destination /var/lib/pi-recovery-private/public-review-2026-10-20
```

Preglej **vsako** datoteko v `public/`, vključno z vsebino vseh članov
`installed-package.tar`. `source-map.json` poveže kandidata z nameščenim virom,
`review.json` pa vsebuje točne velikosti in SHA-256. Pregled mora zajeti tudi
neobičajne ali v kodi vdelane poverilnice, ki jih samodejni filter ne prepozna.
Če je v kateremkoli kandidatu zasebna vrednost ali če ni mogoče pregledati
celotne vsebine, ne izvozi kapsule: pusti `approved: false` in zahtevaj ločeno
razvrstitev zasebnih bajtov ter pregledano javno predlogo. Šele po uspešnem
ročnem pregledu v `review.json` nastavi `approved: true` in v `reviewed_by`
zapiši ime operaterja. Pregledane datoteke ostanejo samo v zasebni lokalni mapi;
ne kopiraj jih v OneDrive ali Git. Po koncu varno upravljaj to lokalno kopijo.

Po potrditvi `review.json` ne spreminjaj `public/` ali `source-map.json`.
Izvoz ponovno preveri vse pregledane bajte in izvorni zemljevid ter zavrne
manjkajoče, dodatne ali spremenjene kandidate.

`recovery-pi export` zahteva privilegirano fizično konzolo Pi-ja,
preveri, da je cilj na drugi napravi s transportom USB, in za vsak zagon zahteva
vtipkanje `DISCONNECTED`. Vtipkana potrditev je operaterjeva izjava, ne meritev
napetosti. Program preveri točno določen seznam nameščenih virov, identiteto
Pi-ja, točno ujemanje vseh javnih hashov s potrjenim pregledom, koherentne
SQLite posnetke in `age v1.3.2`. Spremenjen ali nepregledan kandidat ustavi
izvoz pred kopiranjem na USB. Program zaženi iz pregledane
namestitve istega izvornega drevesa:

```sh
recovery-pi export --scratch /var/lib/pi-recovery-private \
  --usb-target /media/usb/pi-capsule-2026-10-20 \
  --age /usr/local/bin/age \
  --public-review /var/lib/pi-recovery-private/public-review-2026-10-20/review.json
```

Osebno geslo za `age` vnesi samo interaktivno. Ne zapisuj ga v ukaz, dnevnik,
repozitorij ali OneDrive. `captured_local` pomeni le dokončan lokalni zajem in
preverjeno kopijo na USB; ne pomeni obnovljivosti. Če se pojavi napaka, USB
kapsule ne uporabljaj za pečatenje. Napaka pri branju vira ali USB prenosa
prekine postopek brez spremembe storitev in zahtevano stanje ostane DRAIN/OFF.

## Uvoz na Windows

USB kapsulo prenesi na računalnik Windows. Pred uvozom preveri, da je lokalni
delovni disk šifriran (npr. BitLocker) in da je delovna mapa **izven OneDrive**.
V naprednih varnostnih nastavitvah mape preveri še lastnika: trenutni uporabnik
mora biti lastnik, dovoljenja za branje pa smejo imeti le ta uporabnik,
`SYSTEM` in `Administrators`. Podedovane pravice za `Users`, `Everyone` ali
druge uporabnike odstrani pred uvozom. Program to preveri in ob nejasni ACL
postopek ustavi; običajna nova mapa lahko podeduje preširoke pravice.
Začasne dešifrirane datoteke se odstranijo po koncu, vendar to ni varno brisanje
zgodovine diska. Program zahteva vtipkanje `ENCRYPTED`, nato dvakrat interaktivno
uporabi `age` za preverjanje in pripravo v2 osnutka. Primeri poti so lažni:

```powershell
recovery-pi import --capsule 'E:\pi-capsule-2026-10-20' `
  --scratch 'C:\EncryptedRecoveryScratch' `
  --destination 'C:\EncryptedRecoveryScratch\pi-stage-2026-10-20' `
  --age 'C:\Tools\age\age.exe'
```

Rezultat `staged_not_sealed` je lokalni `draft.json` in mapa `staging`.
Na tej stopnji je na voljo samo `freeze`; `light` je označen kot nepopoln, če
manjka ločen zajem VM-adapterja za kamero. Uvoz ne podpiše paketa in ničesar ne
pošlje v oblak. Nadaljuj s koraki `recovery-bundle seal`, `verify`,
`verify-private`, nato kopijo v **osebni** OneDrive in neodvisnim pregledom na
drugem računalniku po [navodilih za paket](../recovery-bundle/README.md).

Oznaka `recoverable` pripada samo točno tistim komponentam, za katere obstaja
uspešen podpisan preizkus obnove z odklopljenimi bremeni. Sintetični testi,
preverjen USB zajem, podpis paketa ali sinhronizacija sami tega ne dokazujejo.
