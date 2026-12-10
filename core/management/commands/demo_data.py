"""Maakt de organisaties, testgebruikers en demodata aan.

Gebruik:  python manage.py demo_data            (organisaties + gebruikers + demodata)
          python manage.py demo_data --leeg     (enkel organisaties + eigenaar, geen demodata)
"""
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Gebruiker, Lidmaatschap, Organisatie, Rol
from core.utils import volgend_nummer
from inventaris.models import Artikel, Categorie, Locatie, Toestel, Voorraadmutatie
from klanten.models import Contactpersoon, Klant
from magazijn.models import BonRegel, Uitleverbon
from offertes.models import Offerte, OfferteRegel
from personeel.models import Afwezigheid, Functie, Medewerker
from planning.models import CrewToewijzing, Opdracht, Reservering


class Command(BaseCommand):
    help = 'Maakt S&L Productions en Ambiance Fabriek aan met gebruikers en demodata.'

    def add_arguments(self, parser):
        parser.add_argument('--leeg', action='store_true', help='Geen demodata, enkel organisaties en eigenaar.')

    @transaction.atomic
    def handle(self, *args, **opts):
        sl, _ = Organisatie.objects.get_or_create(naam='S&L Productions', defaults={
            'gemeente': 'Gent', 'postcode': '9000', 'straat': 'Industrieweg 12', 'email': 'info@sl-productions.be',
            'telefoon': '+32 9 123 45 67', 'ondernemingsnummer': 'BE 0123.456.789', 'iban': 'BE68 5390 0754 7034',
            'prefix_offerte': 'SLO', 'prefix_opdracht': 'SLP', 'prefix_bon': 'SLU',
            'offerte_voorwaarden': 'Prijzen excl. btw. Offerte geldig tot de vermelde datum. Op al onze verhuringen zijn '
                                   'onze algemene verhuurvoorwaarden van toepassing.'})
        af, _ = Organisatie.objects.get_or_create(naam='Ambiance Fabriek', defaults={
            'gemeente': 'Kortrijk', 'postcode': '8500', 'email': 'hallo@ambiancefabriek.be',
            'prefix_offerte': 'AFO', 'prefix_opdracht': 'AFP', 'prefix_bon': 'AFU'})
        for org in (sl, af):
            Categorie.maak_standaard(org)

        eigenaar = self._gebruiker('eigenaar', 'Eigenaar', 'S&L', 'admin1234', superuser=True)
        for org in (sl, af):
            Lidmaatschap.objects.get_or_create(gebruiker=eigenaar, organisatie=org,
                                               defaults={'rol': Rol.standaard(org, 'eigenaar')})
        if opts['leeg']:
            self.stdout.write(self.style.SUCCESS('Organisaties aangemaakt. Login: eigenaar / admin1234'))
            return

        rollen = [('beheerder', 'Bart', 'Beheer', 'beheerder'), ('medewerker', 'Mieke', 'Planning', 'medewerker'),
                  ('magazijn', 'Wout', 'Magazijn', 'magazijn'), ('freelancer', 'Fien', 'Freelance', 'freelancer')]
        gebruikers = {}
        for username, vn, an, rol in rollen:
            g = self._gebruiker(username, vn, an, 'demo1234')
            Lidmaatschap.objects.get_or_create(gebruiker=g, organisatie=sl, defaults={'rol': Rol.standaard(sl, rol)})
            gebruikers[username] = g
        Lidmaatschap.objects.get_or_create(gebruiker=gebruikers['medewerker'], organisatie=af,
                                           defaults={'rol': Rol.standaard(af, 'beheerder')})

        if Artikel.objects.filter(organisatie=sl).exists():
            self.stdout.write('Demodata bestaat al – enkel gebruikers gecontroleerd.')
            return
        self._demodata(sl, gebruikers, eigenaar)
        self._demodata_af(af)
        self.stdout.write(self.style.SUCCESS(
            'Klaar. Logins: eigenaar/admin1234 · beheerder, medewerker, magazijn, freelancer / demo1234'))

    def _gebruiker(self, username, vn, an, pw, superuser=False):
        g, nieuw = Gebruiker.objects.get_or_create(username=username, defaults={
            'first_name': vn, 'last_name': an, 'is_staff': superuser, 'is_superuser': superuser})
        if nieuw:
            g.set_password(pw)
            g.save()
        return g

    def _demodata(self, org, gebr, eigenaar):
        cat = {c.naam: c for c in Categorie.objects.filter(organisatie=org)}
        loc = {n: Locatie.objects.create(organisatie=org, naam=n) for n in
               ['Rek A – Licht', 'Rek B – Geluid', 'Kabelwand', 'Truss-zone', 'Rek C – SFX', 'Verbruik – kast 1']}
        vandaag = timezone.localdate()

        def art(naam, c, soort, l, huur, aankoop, **kw):
            return Artikel.objects.create(organisatie=org, naam=naam, categorie=cat[c], soort=soort, locatie=loc[l],
                                          huurprijs_dag=Decimal(huur), aankoopprijs=Decimal(aankoop), **kw)

        def toestellen(a, prefix, n, keuring=None):
            for i in range(1, n + 1):
                Toestel.objects.create(organisatie=org, artikel=a, serienummer=f'{prefix}{i:04d}', locatie=a.locatie,
                                       aankoopdatum=vandaag - timedelta(days=400),
                                       laatste_keuring=keuring and vandaag - timedelta(days=300),
                                       volgende_keuring=keuring and vandaag + timedelta(days=keuring - 300 + i * 5))

        mh = art('Moving head spot 300W', 'Licht', 'serie', 'Rek A – Licht', '45', '1850', merk='Robe', model='Robin T1',
                 vermogen_w=300, gewicht_kg=Decimal('24'), keuring_interval_maanden=12)
        toestellen(mh, 'MH', 8, keuring=330)
        par = art('LED PAR RGBW 12x10W', 'Licht', 'aantal', 'Rek A – Licht', '12', '240', merk='Showtec', aantal=24)
        wash = art('LED wash zoom', 'Licht', 'serie', 'Rek A – Licht', '35', '1200', merk='Chauvet', model='Rogue R2 Wash')
        toestellen(wash, 'WZ', 6)
        art('Lichttafel grandMA3 compact', 'Licht', 'serie', 'Rek A – Licht', '150', '9000', merk='MA Lighting')
        top = art('Topspeaker 12" actief', 'Geluid', 'serie', 'Rek B – Geluid', '40', '1600', merk='d&b', model='E12')
        toestellen(top, 'TS', 8)
        sub = art('Subwoofer 18" actief', 'Geluid', 'serie', 'Rek B – Geluid', '55', '2100', merk='d&b', model='B6')
        toestellen(sub, 'SB', 4)
        mic = art('Draadloze microfoon handheld', 'Geluid', 'serie', 'Rek B – Geluid', '25', '650', merk='Shure', model='QLXD24/SM58')
        toestellen(mic, 'MIC', 6)
        mixer = art('Digitale mengtafel 32 kanalen', 'Geluid', 'serie', 'Rek B – Geluid', '120', '4500', merk='Allen & Heath', model='SQ-6')
        toestellen(mixer, 'MX', 2)
        dmx = art('DMX-kabel 3-pin 10m', 'Bekabeling', 'aantal', 'Kabelwand', '2', '18', aantal=60)
        art('Schuko verlengkabel 10m', 'Bekabeling', 'aantal', 'Kabelwand', '2', '15', aantal=80)
        art('CEE 32A 5-polig 25m', 'Bekabeling', 'aantal', 'Kabelwand', '12', '210', aantal=10)
        xlr = art('XLR-kabel 10m', 'Bekabeling', 'aantal', 'Kabelwand', '2', '20', aantal=50)
        truss = art('Truss F34 2m', 'Truss & Rigging', 'aantal', 'Truss-zone', '15', '320', merk='Prolyte', aantal=30)
        takel = art('Kettingtakel 500kg D8+', 'Truss & Rigging', 'serie', 'Truss-zone', '45', '1400', merk='Chainmaster',
                    keuring_interval_maanden=12)
        toestellen(takel, 'KT', 6, keuring=360)
        rook = art('Hazer', 'SFX', 'serie', 'Rek C – SFX', '45', '1100', merk='MDG', model='ATMe')
        toestellen(rook, 'HZ', 2)
        art('Confettikanon CO2', 'SFX', 'aantal', 'Rek C – SFX', '60', '450', aantal=4)
        gaffa = art('Gaffa tape zwart 50mm', 'Overige', 'verbruik', 'Verbruik – kast 1', '0', '9', eenheid='rol',
                    voorraad=Decimal('8'), min_voorraad=Decimal('12'), verkoopprijs=Decimal('14'))
        vloeistof = art('Hazervloeistof (5 l)', 'SFX', 'verbruik', 'Verbruik – kast 1', '0', '45', eenheid='bidon',
                        voorraad=Decimal('6'), min_voorraad=Decimal('2'), verkoopprijs=Decimal('65'))
        for a in (gaffa, vloeistof):
            Voorraadmutatie.objects.create(organisatie=org, artikel=a, hoeveelheid=a.voorraad, reden='Beginvoorraad')

        # klanten
        k1 = Klant.objects.create(organisatie=org, naam='Brouwerij De Vos bv', btw_nummer='BE 0456.789.123',
                                  straat='Kerkstraat 5', postcode='9300', gemeente='Aalst', email='events@brouwerijdevos.be',
                                  telefoon='053 11 22 33', standaard_korting=Decimal('5'), octopus_klantcode='DEVOS01')
        Contactpersoon.objects.create(klant=k1, naam='Sarah Peeters', functie='Eventmanager', email='sarah@brouwerijdevos.be',
                                      telefoon='0478 12 34 56', hoofdcontact=True)
        k2 = Klant.objects.create(organisatie=org, naam='Stad Gent – Cultuurdienst', btw_nummer='BE 0207.451.227',
                                  straat='Botermarkt 1', postcode='9000', gemeente='Gent', email='cultuur@stad.gent')
        Contactpersoon.objects.create(klant=k2, naam='Jan De Smet', functie='Technisch coördinator', telefoon='09 266 00 00',
                                      hoofdcontact=True)
        k3 = Klant.objects.create(organisatie=org, type='particulier', naam='Lotte Janssens', gemeente='Lokeren',
                                  postcode='9160', straat='Molenstraat 18', gsm='0496 55 44 33', email='lotte.j@example.be')
        k4 = Klant.objects.create(organisatie=org, naam='Eventbureau Nord BV', btw_nummer='NL 8123.45.678.B01',
                                  btw_regime='intracom', gemeente='Breda', postcode='4811', land='Nederland')

        # personeel
        f = {n: Functie.objects.create(organisatie=org, naam=n, dagprijs=Decimal(p), kostprijs=Decimal(k)) for n, p, k in
             [('Lichttechnieker', '450', '300'), ('Geluidstechnieker', '450', '300'), ('Stagehand', '280', '180'),
              ('Rigger', '520', '360'), ('Chauffeur', '300', '200')]}
        m1 = Medewerker.objects.create(organisatie=org, voornaam='Tom', achternaam='Claes', dagprijs=Decimal('250'),
                                       telefoon='0470 00 11 22', rijbewijs='B, C')
        m1.functies.set([f['Lichttechnieker'], f['Chauffeur']])
        m2 = Medewerker.objects.create(organisatie=org, voornaam='Nina', achternaam='Verhoeven', dagprijs=Decimal('250'))
        m2.functies.set([f['Geluidstechnieker']])
        m3 = Medewerker.objects.create(organisatie=org, voornaam='Fien', achternaam='Freelance', type='freelancer',
                                       dagprijs=Decimal('320'), gebruiker=gebr['freelancer'], btw_nummer='BE 0712.345.678')
        m3.functies.set([f['Rigger'], f['Stagehand']])
        m4 = Medewerker.objects.create(organisatie=org, voornaam='Wout', achternaam='Magazijn', dagprijs=Decimal('200'),
                                       gebruiker=gebr['magazijn'])
        m4.functies.set([f['Stagehand'], f['Chauffeur']])
        Afwezigheid.objects.create(organisatie=org, medewerker=m2, start=vandaag + timedelta(days=10),
                                   einde=vandaag + timedelta(days=14), reden='verlof')

        nu = timezone.localtime().replace(minute=0, second=0, microsecond=0)

        def opdracht(titel, klant, dag, duur, type_='crew', status='bevestigd', **kw):
            start = (nu + timedelta(days=dag)).replace(hour=8)
            return Opdracht.objects.create(
                organisatie=org, nummer=volgend_nummer(Opdracht, org, org.prefix_opdracht), titel=titel, klant=klant,
                type=type_, status=status, opbouw_start=start, afbraak_einde=start + timedelta(days=duur, hours=10),
                projectleider=eigenaar, **kw)

        o1 = opdracht('Brouwerijfeesten 2026', k1, -1, 3, locatie_naam='Binnenkoer brouwerij',
                      locatie_adres='Kerkstraat 5, 9300 Aalst', contactpersoon=k1.contactpersonen.first())
        o1.event_start = o1.opbouw_start + timedelta(hours=10)
        o1.event_einde = o1.afbraak_einde - timedelta(hours=8)
        o1.status = 'lopend'
        o1.save()
        for a, n in [(mh, 6), (par, 16), (top, 4), (sub, 2), (mixer, 1), (dmx, 20), (xlr, 16), (truss, 12), (takel, 4),
                     (gaffa, 3)]:
            Reservering.objects.create(opdracht=o1, artikel=a, aantal=n)
        for m, fn in [(m1, 'Lichttechnieker'), (m2, 'Geluidstechnieker'), (m3, 'Rigger')]:
            CrewToewijzing.objects.create(opdracht=o1, medewerker=m, functie=f[fn], start=o1.opbouw_start,
                                          einde=o1.afbraak_einde, bevestigd=True)
        bon = Uitleverbon.objects.create(organisatie=org, nummer=volgend_nummer(Uitleverbon, org, org.prefix_bon),
                                         opdracht=o1, omschrijving='Levering 1 – volledig', datum_uit=o1.opbouw_start,
                                         verwacht_retour=o1.afbraak_einde, locatie=o1.locatie_adres, status='uitgegeven',
                                         uitgegeven_door=gebr['magazijn'], ontvanger_naam='Sarah Peeters')
        for a, n in [(mh, 6), (top, 4), (sub, 2), (mixer, 1), (takel, 4)]:
            for t in a.toestellen.all()[:n]:
                BonRegel.objects.create(bon=bon, artikel=a, toestel=t, aantal=1)
                t.status = 'uitgegeven'
                t.save()
        for a, n in [(par, 16), (dmx, 20), (xlr, 16), (truss, 12), (gaffa, 3)]:
            BonRegel.objects.create(bon=bon, artikel=a, aantal=n)
        gaffa.voorraad -= 3
        gaffa.save()

        o2 = opdracht('Gentse Feesten – podium Sint-Baafs', k2, 6, 4, locatie_naam='Sint-Baafsplein', locatie_adres='Sint-Baafsplein, 9000 Gent')
        for a, n in [(mh, 8), (wash, 6), (top, 8), (sub, 4), (mic, 6), (truss, 20), (takel, 6), (rook, 1), (vloeistof, 1)]:
            Reservering.objects.create(opdracht=o2, artikel=a, aantal=n)
        CrewToewijzing.objects.create(opdracht=o2, medewerker=m1, functie=f['Lichttechnieker'], start=o2.opbouw_start,
                                      einde=o2.afbraak_einde)
        CrewToewijzing.objects.create(opdracht=o2, functie=f['Geluidstechnieker'], start=o2.opbouw_start, einde=o2.afbraak_einde)
        CrewToewijzing.objects.create(opdracht=o2, functie=f['Rigger'], start=o2.opbouw_start, einde=o2.afbraak_einde)

        o3 = opdracht('Verhuur verjaardagsfeest', k3, 3, 1, type_='verhuur', status='bevestigd',
                      locatie_naam='Ophaling in magazijn')
        for a, n in [(par, 8), (top, 2), (mic, 1), (xlr, 4)]:
            Reservering.objects.create(opdracht=o3, artikel=a, aantal=n)

        opdracht('Bedrijfsevent (optie)', k4, 20, 1, status='optie', locatie_naam='Breda Expo')

        off = Offerte.objects.create(organisatie=org, nummer=volgend_nummer(Offerte, org, org.prefix_offerte),
                                     titel='Zomerbar brouwerij – licht & geluid', klant=k1, contactpersoon=k1.contactpersonen.first(),
                                     status='verzonden', korting_pct=Decimal('5'), opgemaakt_door=eigenaar,
                                     opbouw_start=(nu + timedelta(days=30)).replace(hour=9),
                                     afbraak_einde=(nu + timedelta(days=32)).replace(hour=2), locatie_naam='Binnenkoer brouwerij')
        regels = [('materiaal', par, None, 12, 2), ('materiaal', top, None, 2, 2), ('materiaal', sub, None, 1, 2),
                  ('materiaal', mixer, None, 1, 2), ('personeel', None, f['Geluidstechnieker'], 1, 2),
                  ('verbruik', gaffa, None, 2, 1)]
        for i, (soort, a, fn, aantal, dagen) in enumerate(regels):
            OfferteRegel.objects.create(offerte=off, volgorde=i, soort=soort, artikel=a, functie=fn,
                                        omschrijving=str(a or fn), aantal=aantal, dagen=dagen,
                                        eenheidsprijs=(a.verkoopprijs if a and a.is_verbruik else a.huurprijs_dag) if a else fn.dagprijs)
        OfferteRegel.objects.create(offerte=off, volgorde=9, soort='transport', omschrijving='Transport heen en terug',
                                    aantal=1, dagen=1, eenheidsprijs=Decimal('120'))

    def _demodata_af(self, org):
        cat = {c.naam: c for c in Categorie.objects.filter(organisatie=org)}
        Artikel.objects.create(organisatie=org, naam='Sfeerverlichting lichtsnoer 20m', categorie=cat['Licht'],
                               soort='aantal', aantal=40, huurprijs_dag=Decimal('8'))
        Artikel.objects.create(organisatie=org, naam='Statafel met hoes', categorie=cat['Overige'], soort='aantal',
                               aantal=60, huurprijs_dag=Decimal('9'))
        Klant.objects.create(organisatie=org, naam='Trouwzaal Het Hof', gemeente='Kortrijk')
