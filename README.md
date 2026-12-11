# S&L Rental Manager

Nederlandstalige verhuur- en planningsapplicatie (Django) voor licht, geluid, evenementen en materiaalverhuur.
Facturatie en boekhouding gebeuren in **Octopus**; deze app is de masterdata voor materiaal, planning, klanten en magazijn.

## Starten

```powershell
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py demo_data          # organisaties + testgebruikers + demodata
#   of: python manage.py demo_data --leeg            # enkel S&L Productions, Ambiance Fabriek en eigenaar
.\.venv\Scripts\python manage.py runserver
```

Open http://127.0.0.1:8000 – logins na `demo_data`:

| Gebruiker  | Wachtwoord | Rol (S&L Productions) |
|------------|------------|------------------------|
| eigenaar   | admin1234  | Eigenaar (beide organisaties, ook superuser) |
| beheerder  | demo1234   | Beheerder |
| medewerker | demo1234   | Medewerker (en beheerder in Ambiance Fabriek) |
| magazijn   | demo1234   | Magazijnmedewerker |
| freelancer | demo1234   | Freelancer |

**Wijzig deze wachtwoorden** voor je de app echt gebruikt.

Tests: `python manage.py test core`

## Deployen met Docker / Dockhand

De repo bevat een `Dockerfile` en `compose.yaml` (de standaardnaam die Dockhand verwacht).

**In Dockhand:** Stacks → *From Git* → kies deze repository en branch `main`, compose-bestand `compose.yaml`.
Vul bij de stack minstens deze variabelen in (alle opties staan in `.env.example`):

| Variabele | Waarde |
|-----------|--------|
| `ADMIN_GEBRUIKER` / `ADMIN_WACHTWOORD` | Eerste superadmin (min. 10 tekens). Enkel gebruikt zolang er geen superadmin is. |
| `POORT` | Poort op de server, standaard `8000`. |
| `DJANGO_ALLOWED_HOSTS` | Je domeinnaam, bv. `rental.voorbeeld.be` (standaard `*`). |

Achter een reverse proxy met HTTPS zet je daarbij `DJANGO_CSRF_TRUSTED_ORIGINS=https://rental.voorbeeld.be`,
`DJANGO_ACHTER_PROXY=1` en `DJANGO_HTTPS=1`. Achter een Cloudflare Tunnel zet je ook
`DJANGO_IP_HEADER=HTTP_CF_CONNECTING_IP`, zodat het echte IP-adres van bezoekers gebruikt wordt.

Wat de container doet bij elke start (`docker/entrypoint.sh`):
1. maakt een geheime sleutel aan op het volume (als `DJANGO_SECRET_KEY` leeg is);
2. voert de databasemigraties uit, dus een nieuwe versie deployen is gewoon opnieuw builden;
3. maakt bij een lege database de organisaties en de superadmin aan (`python manage.py opstart`).

Alle gegevens (SQLite-database, geüploade logo's, projectbestanden, geheime sleutel) staan in het volume
**`rental-data`** (`/data`). Verwijder dat volume niet. *Instellingen → Systeem → Back-up downloaden* bevat enkel
de database; kopieer het volume om ook de projectbestanden (`/data/bestanden`) mee te nemen.
Healthcheck: `/gezond/`.

Lokaal zonder Docker verandert er niets: zonder omgevingsvariabelen draait de app in ontwikkelmodus met `db.sqlite3`
in de projectmap.

## Modules

| App | Inhoud |
|-----|--------|
| `accounts` | Gebruikers, organisaties, rollen per organisatie met instelbare rechten (modules in `accounts/rollen.py`), uitnodigingen, organisatiewissel |
| `inventaris` | Artikelen (op serienummer, op aantal, verbruiksmateriaal), toestellen, QR-codes & labels, RFID/NFC-tag, locaties, keuringen, kisten/flightcases met hun inhoud in aantallen |
| `klanten` | Bedrijven/particulieren, contactpersonen, btw-regime, historiek |
| `planning` | Opdrachten (crew of losse verhuur), kalender dag/week/maand, reserveringen met controle op dubbele boekingen, externe inhuur, crew, projectsjablonen, agenda-abonnement (iCal) |
| `offertes` | Offertes met materiaal/verbruik/personeel/transport, kortingen, Belgische btw, PDF, online laten ondertekenen via een link, omzetten naar opdracht |
| `personeel` | Medewerkers & freelancers, functies & dagprijzen, afwezigheden, beschikbaarheidsraster |
| `magazijn` | Uitleverbonnen (laden/aanvinken, scannen, handtekening, PDF, gedeeltelijke retour), retour scannen, schade, ontbrekend, onderhoud |
| `instellingen` | Instellingenpagina per organisatie (bedrijfsgegevens, werking, huisstijl, CSV-export); tabblad Systeem met back-up en organisatiebeheer enkel voor de superadmin |
| `core` | Dashboard, zoeken, generieke views/mixins, PDF/QR-hulpfuncties |

## Toegang en rollen

- Een gebruiker ziet enkel de organisaties waar hij lid van is. Per organisatie heeft hij een eigen rol.
- Elke organisatie krijgt bij het aanmaken vijf standaardrollen (eigenaar, beheerder, medewerker,
  magazijnmedewerker, freelancer). Die zijn per organisatie aan te passen bij **Gebruikers & rollen**,
  en je kan er nieuwe bij maken: per onderdeel geen / lezen / schrijven.
- Het recht **Prijzen, tarieven en kosten** bepaalt of iemand bedragen ziet (huurprijzen, dagprijzen,
  crewkost, herstelkosten, ...). Offertes bevatten altijd prijzen.
- **Enkel eigen opdrachten**: de gebruiker ziet alleen opdrachten waarop hij zelf als crew staat.
- Niemand kan een rol toekennen of maken met meer rechten dan hij zelf heeft; er blijft altijd
  minstens één actieve eigenaar.
- Toegang geven gebeurt met een **uitnodigingslink** (eenmalig, standaard 7 dagen geldig). Wie al een
  account heeft (bv. bij een andere organisatie), meldt aan en aanvaardt; anders maakt hij een account.
  Met `EMAIL_HOST` e.a. ingesteld wordt de link ook gemaild.

## Kisten en online tekenen

- **Kisten** (*Inventaris → Kisten*): een flightcase of kabelkist met haar inhoud in aantallen
  ("4 × Moving head", "50 × XLR 10 m"). Een kist onthoudt geen serienummers: welke toestellen meegaan,
  blijkt uit wat er gescand wordt, in welke kist ze ook zitten. Zit er minder in, pas dan het aantal aan
  en print het label of A4-blad opnieuw. Op een conceptbon stelt de app kisten voor, zonder meer mee te
  geven dan nodig (12 moving heads met kisten van 4 = 3 kisten). Een kist scannen bij het laden zet de
  kist op de bon en neemt het materiaal op aantal mee; de bon toont hoeveel toestellen er nog gescand
  moeten worden. Bij het retour boekt de kist het materiaal op aantal terug; toestellen scan je apart.
  Kisten en toestellen kunnen een RFID-tag hebben; het scanveld aanvaardt ook een hele reeks codes in
  één keer (RFID-poort of plakken). Wat daarna nog bij "Nog buiten" staat, is niet teruggekomen.
- **Offerte online ondertekenen**: bij een offerte maak je een geheime link (of mail je die naar de klant).
  De klant bekijkt de offerte zonder account, downloadt de PDF en tekent of weigert. Na het tekenen
  staat de offerte op *Aanvaard*, wordt de getekende PDF bewaard en kan de offerte niet meer gewijzigd
  worden (dupliceren kan wel). Is de offerte intussen aangepast, dan moet de klant de nieuwe versie
  opnieuw bekijken voor hij kan tekenen. Wie de offerte opmaakte, krijgt een mail (als e-mail ingesteld is).

## Sjablonen, meldingen en agenda

- **Projectsjablonen** (*Planning → Sjablonen*): een vaste set materiaal en crewfuncties, bv. "Klein
  feest met DJ-set". Kies een sjabloon bij een nieuwe opdracht of pas het toe op een bestaande opdracht:
  het materiaal wordt gereserveerd (bij bestaande reserveringen opgeteld, met de gewone controle op
  tekorten) en de crew komt als open posities op de opdracht. Een opdracht bewaren als sjabloon kan
  via het menu *Status* op de opdracht.
- **E-mailmeldingen** (*Instellingen → Werking → E-mailmeldingen*, enkel met `EMAIL_HOST`):
  - crew krijgt een mail bij inplannen, verplaatsen en uitplannen, en als de opdracht bevestigd of
    geannuleerd wordt; de projectleider krijgt een mail als iemand bevestigt;
  - de klant krijgt na het online tekenen een kopie van de getekende offerte (PDF);
  - elke ochtend een dagoverzicht (opdrachten van vandaag en morgen, vervallen keuringen, open
    crewposities, te laat terug, in te huren, ...) naar de eigenaars en beheerders of naar zelf gekozen
    adressen. Het wordt verstuurd bij het eerste bezoek na 6 uur; wil je het op een vast uur, zet dan
    `DJANGO_DAGOVERZICHT_AUTOMATISCH=0` en draai `python manage.py dagoverzicht` via cron.
- **Agenda-abonnement (iCal)**: in *Mijn planning* maakt elk crewlid een link voor de eigen agenda
  (iPhone, Outlook, Google Agenda). Op de *Kalender* maakt een planner een link met alle opdrachten.
  Voor crew zonder account maakt een beheerder de link op de fiche van de medewerker. De link bevat een
  geheime sleutel: een nieuwe link maken of intrekken maakt de oude ongeldig.

## Projecten: kosten, bestanden en verhuurdagen

- **Vraagprijs & kosten** (op de opdracht, enkel met het recht *Prijzen*): de vraagprijs komt uit de
  gekoppelde offerte of vul je zelf in. Daartegenover staan de kosten: externe inhuur (bedrag bij de
  reservering), personeel (dagprijs × dagen, open posities aan de kostprijs van de functie),
  verbruiksmateriaal aan aankoopprijs en extra kosten zoals hotel of transport. De marge is wat
  overblijft voor het eigen materiaal en de winst. Ter vergelijking staat erbij wat de opdracht volgens
  de prijslijst zou kosten.
- **Bestanden** per opdracht met een soort (infodocument, parkeerkaart, showfile licht/geluid/video,
  rider, plan, ...). Standaard zichtbaar voor de crew die op de opdracht staat; vink dat uit voor
  interne documenten. Bestanden staan buiten de publieke map en gaan enkel na een rechtencontrole naar
  buiten. Maximaal 100 MB per bestand (`DJANGO_MAX_BESTAND_MB`; een gratis Cloudflare-tunnel laat niet
  meer toe).
- **Opslag in de hand houden**: per organisatie een maximum voor alle bestanden samen (standaard 2 GB,
  *Instellingen → Werking → Bestanden*). Bij *Instellingen → Opslag* zie je het verbruik, de bestanden
  van opdrachten die al lang afgesloten zijn (per opdracht, in één klik weg) en de grootste bestanden.
  Stel je een bewaartermijn in (bv. 12 maanden), dan worden bestanden van afgeronde en geannuleerde
  opdrachten daarna dagelijks automatisch verwijderd; lopende opdrachten blijven altijd ongemoeid. De
  opdrachten zelf blijven bestaan. Op een vast uur opkuisen kan ook: `DJANGO_OPKUIS_AUTOMATISCH=0` en
  `python manage.py opkuisen` via cron.
- **Verhuurdagen op een offerte** volgen de periode: vul je de data in, dan krijgen de materiaal- en
  personeelsregels meteen het juiste aantal dagen (kalenderdagen van het evenement, of anders van
  ophaling tot terugbrengen). Regels die je met de hand aanpaste, blijven staan.

## Beveiliging

- **Tweestapsverificatie (2FA/MFA)** met een authenticator-app (TOTP), in te stellen via
  *Profiel → Beveiliging*. Je krijgt er 10 eenmalige herstelcodes bij voor als je je telefoon kwijt bent.
  Een organisatie kan 2FA verplichten (*Instellingen → Werking → Beveiliging*); wie het dan nog niet heeft,
  moet het eerst instellen. Een superadmin kan de 2FA van een account wissen bij *Alle accounts*.
- **Aangemelde toestellen**: bij *Beveiliging* zie je waar je aangemeld bent en meld je één toestel,
  alle andere of alles af. Een beheerder kan een lid op alle toestellen afmelden (*Gebruikers & rollen*).
  Wachtwoord wijzigen of 2FA inschakelen meldt alle andere toestellen af.
- **Raadpogingen**: na 10 foute wachtwoorden voor een gebruikersnaam (of 50 vanaf één IP-adres) binnen
  15 minuten wordt aanmelden een kwartier geblokkeerd. Ook foute 2FA-codes worden geteld.
- De Django-admin (`/django-admin/`) gebruikt dezelfde aanmelding, dus ook met 2FA.

## Belangrijke werking

- **Gegevensscheiding**: elk record heeft een `organisatie`. Alle views filteren op de actieve organisatie
  (`accounts/middleware.py`), keuzelijsten in formulieren worden automatisch beperkt (`core/mixins.py`).
- **Dubbele boekingen**: `planning/beschikbaarheid.py` berekent het maximaal gelijktijdig gereserveerde aantal
  in de periode opbouw → afbraak. Defect/ontbrekend en te laat teruggekomen materiaal telt mee.
- **Scannen**: QR-labels bevatten een link `/scan/<code>/`. Handscanners en NFC/RFID-lezers die als toetsenbord
  werken kan je in elk scanveld gebruiken; op smartphone/tablet kan de camera gebruikt worden.
- **Octopus**: klantcode, artikelcode, offertenummer en factuurnummer kunnen bij de records ingevuld worden;
  opdrachten hebben een facturatiestatus (te factureren / gefactureerd / niet factureren).

Bootstrap, Bootstrap Icons, FullCalendar en de camerascanner worden via CDN geladen (internet nodig).
