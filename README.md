# Liner

Een muziekspeler voor GNOME die je eigen muziekbibliotheek afspeelt en aanvult met gegevens van
internet. De naam komt van *liner notes*, het boekje met achtergrondinformatie in een albumhoes.

Gebouwd met GTK 4, libadwaita en GStreamer, net als [Gelei](../gelei). Voorlopig gericht op
Fedora GNOME als Flatpak; een Windows-versie en een Android-app zijn voorzien (zie *Opzet*).

## Wat het nu kan

- **Bronnen** (Voorkeuren → Bibliotheek), los of samen:
  - **Mappen**: kies één of meer mappen, ook op een netwerkschijf. Alleen nieuwe of gewijzigde
    bestanden worden opnieuw gelezen. Is de schijf even niet aangekoppeld, dan blijft je
    bibliotheek staan en wordt hij bij de volgende scan bijgewerkt.
  - **Jellyfin**: inloggen op je server (10.9 of nieuwer); het originele bestand wordt gestreamd,
    zonder transcoderen. Het wachtwoord wordt niet bewaard, alleen het toegangstoken.
  - Staat een album in beide bronnen, dan zie je het één keer en gaat het lokale bestand voor.
- **Startpagina** (tab *Start*):
  - *Verder luisteren* met het laatst beluisterde album (of *Probeer eens* als je nog niets luisterde)
  - *Meest beluisterd*, *Recent beluisterd*, *Nieuw toegevoegd*, *Lang niet gehoord* (albums die je vaak
    luisterde maar al 45 dagen niet) en *Nog nooit beluisterd* (elke dag een andere selectie)
  - *Ontdekken*: artiesten die lijken op wat jij veel luistert (Deezer en ListenBrainz), met hun albums
    en links naar Deezer en Bandcamp; uit te zetten in Voorkeuren
  - luistergegevens: bij Jellyfin van de server (en wat je in Liner luistert telt daar ook mee), bij
    mappen houdt Liner ze zelf bij; een nummer telt na de helft of na 4 minuten
- Uiterlijk dat van de hoes komt: wazige hoes achter de kop van de startpagina en albumpagina's en
  in de afspeelbalk, en knoppen en balken in de kleur van de hoes
- Albumoverzicht met hoezen en zoeken (Ctrl+F); albumpagina met nummers en kwaliteit
  (bijv. *FLAC · 24-bit · 96 kHz*) en een markering bij het nummer dat speelt
- Hoezen: ingebed in het bestand → `cover.jpg`/`folder.jpg` → Jellyfin → online
  (Cover Art Archive, Deezer, iTunes; uit te zetten)
- **Afspeelbalk** zoals in Gelei: links groot de hoes, titel, artiest, album en kwaliteit (*Hi-Res*,
  *Lossless*); in het midden de bediening met tijdlijn; rechts volume, songtekst en het paneel
- **Speelt nu-paneel** rechts (Ctrl+P): grote hoes, artiest en album (klikbaar), bediening met
  willekeurig en herhalen, volume en de wachtrij
- **Meelopende songteksten** (Ctrl+L): de actieve regel licht op en scrolt mee, klik op een regel om
  erheen te springen. Bronnen: een `.lrc`-bestand naast het nummer, de tekst in het bestand zelf,
  je Jellyfin-server, of online via [LRCLIB](https://lrclib.net)
- **Artiestenpagina's** (tab *Artiesten*, of klik op een artiestnaam): foto (van Jellyfin of Deezer)
  als wazige achtergrond, populaire nummers, albums en *Lijkt op* (eerst artiesten uit je eigen
  bibliotheek, daarna nieuwe tips)
- Afspelen met wachtrij, naadloos (gapless), willekeurig, herhalen; spatie = afspelen/pauzeren
- Bibliotheek bijwerken: Ctrl+R of F5 (gebeurt ook bij het opstarten)
- **Vergelijken met MusicBrainz** (alleen bekijken; er wordt niets aangepast):
  - op elke albumpagina: welke release het is (met link naar musicbrainz.org), hoe zeker Liner is,
    en waar jouw tags afwijken: titels, tracknummers, artiest, albumtitel, jaar van eerste uitgave
  - ontbrekende nummers, en nummers die niet op de release staan (bonusnummers, andere versie)
  - verschillen die alleen schrijfwijze zijn (hoofdletters, ’ of ', “feat.” in de titel in plaats van
    bij de artiest) staan apart, zodat de echte verschillen opvallen
  - verkeerde versie gekozen? Via ⋮ kies je zelf een andere release; Liner onthoudt dat
  - pagina **Controle** (knop linksboven): alle albums met hun status, en *Alles controleren*
  - albums zonder MusicBrainz-ID worden gezocht op titel en artiest, ook bij afwijkende namen
    ("ACDC" ↔ "AC/DC", "[Disc 1]", "(50th Anniversary)", "b/w"), en gekozen op basis van welke
    release qua titels, volgorde en duur van de nummers het best past

## Plannen

1. **Correcties overnemen** uit de vergelijking: per verschil of per album, in de bestanden zelf
   (mutagen) of op de Jellyfin-server (vereist een beheerdersaccount). Daarna: nummers met
   rommelige tags herkennen via een audio-fingerprint (Chromaprint/AcoustID).
2. Achtergrond van Wikipedia bij nummer, album en artiest (de code hiervoor komt uit Gelei).
3. Afspeellijsten, MPRIS (mediatoetsen en GNOME-mediaregeling).
4. Windows-versie.
5. Android-app.

## Opzet

```
liner/
  core/        bronnen, database, online metadata – puur Python, géén GTK
    sources/   folder.py (mappen), jellyfin.py
  player.py    afspelen met GStreamer (werkt ook op Windows)
  ui/          GNOME-interface (GTK 4 + libadwaita)
```

- `core/` hangt niet af van GTK of Linux; paden voor instellingen en cache komen uit
  `core/paths.py` (XDG op Linux, `%APPDATA%` op Windows). Zo kan dezelfde kern straks in een
  Windows-versie of op een server voor de Android-app draaien.
- De bibliotheek is een SQLite-database (`~/.local/share/liner/library.db`); instellingen staan in
  `~/.config/liner/config.json` (alleen leesbaar voor jou), hoezen in `~/.cache/liner/covers`.

## Ontwikkelen

Open de map in GNOME Builder en kies de configuratie `io.github.PalmTheFirst.Liner.json`, of bouw
en installeer de Flatpak zelf:

```sh
flatpak install flathub org.gnome.Sdk//51
flatpak-builder --user --install --force-clean build-dir io.github.PalmTheFirst.Liner.json
flatpak run io.github.PalmTheFirst.Liner
```

Snel starten vanuit de bronmap kan ook:

```sh
sudo dnf install python3-gobject gtk4 libadwaita python3-mutagen gstreamer1-plugins-good
python3 -m liner
```

Tests voor de kern: `python3 -m unittest discover tests`.

### Mappen en de Flatpak

Liner krijgt geen toegang tot je hele schijf. Mappen kies je via de bestandskiezer van het
systeem; het documentportaal geeft de app daarna blijvend toegang tot precies die mappen. Een
netwerkschijf werkt als hij is aangekoppeld, via *Bestanden → Andere locaties* (GVfs) of via
`/etc/fstab`.

## Privacy

Online gaan alleen album- en artiestnamen of MusicBrainz-ID's naar buiten, nooit bestandspaden.
MusicBrainz krijgt maximaal één verzoek per seconde, zoals de site vraagt.
Antwoorden worden 30 dagen bewaard in `~/.cache/liner/web`.

## Notities

Zie `NOTITIES.md` voor de stand van zaken en de volgende stappen.

## Licentie

GPL-3.0-or-later, zie `LICENSE`.
