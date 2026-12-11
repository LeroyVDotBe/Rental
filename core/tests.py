from datetime import timedelta
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gebruiker, Organisatie
from inventaris.models import Artikel, Toestel
from klanten.models import Klant
from magazijn.models import BonRegel, Ontbrekend, Schademelding, Uitleverbon
from offertes.models import Offerte
from planning.beschikbaarheid import beschikbaar
from planning.models import Opdracht, Reservering


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('demo_data', verbosity=0)
        cls.sl = Organisatie.objects.get(naam='S&L Productions')
        cls.af = Organisatie.objects.get(naam='Ambiance Fabriek')

    def login(self, naam, org=None):
        self.client.force_login(Gebruiker.objects.get(username=naam))
        if org:
            s = self.client.session
            s['organisatie_id'] = org.pk
            s.save()


class RookTest(Basis):
    """Alle pagina's laden zonder fouten voor elke rol."""

    def pagina_urls(self):
        o = Opdracht.objects.get(organisatie=self.sl, titel='Brouwerijfeesten 2026')
        a = Artikel.objects.filter(organisatie=self.sl, soort='serie').first()
        t = a.toestellen.first()
        b = Uitleverbon.objects.filter(organisatie=self.sl).first()
        off = Offerte.objects.filter(organisatie=self.sl).first()
        k = Klant.objects.filter(organisatie=self.sl).first()
        m = o.toewijzingen.exclude(medewerker=None).first().medewerker
        return [
            '/', '/zoeken/?q=moving', '/scan/', '/profiel/',
            '/inventaris/', '/inventaris/?categorie=1', f'/inventaris/{a.pk}/', f'/inventaris/toestel/{t.pk}/',
            '/inventaris/nieuw/', f'/inventaris/{a.pk}/wijzig/', f'/inventaris/qr/{t.code}.svg',
            f'/inventaris/{a.pk}/labels/', '/inventaris/keuringen/', '/inventaris/categorieen/', '/inventaris/locaties/',
            '/klanten/', f'/klanten/{k.pk}/', '/klanten/nieuw/',
            '/personeel/', f'/personeel/{m.pk}/', '/personeel/functies/', '/personeel/beschikbaarheid/',
            '/personeel/afwezigheid/nieuw/',
            '/planning/', '/planning/kalender.json', '/planning/opdrachten/', '/planning/opdrachten/?periode=alle',
            f'/planning/opdrachten/{o.pk}/', '/planning/opdrachten/nieuw/', f'/planning/opdrachten/{o.pk}/wijzig/',
            f'/planning/opdrachten/{o.pk}/crew/nieuw/', '/planning/mijn/',
            '/offertes/', f'/offertes/{off.pk}/', '/offertes/nieuw/', f'/offertes/{off.pk}/wijzig/',
            f'/offertes/{off.pk}/pdf/',
            '/magazijn/', '/magazijn/bonnen/', f'/magazijn/bonnen/{b.pk}/', f'/magazijn/bonnen/{b.pk}/retour/',
            f'/magazijn/bonnen/{b.pk}/handtekening/', f'/magazijn/bonnen/{b.pk}/pdf/',
            f'/magazijn/bonnen/nieuw/{o.pk}/', '/magazijn/schade/', '/magazijn/schade/nieuw/',
            '/magazijn/ontbrekend/', '/magazijn/onderhoud/', '/magazijn/onderhoud/nieuw/',
            '/gebruikers/', '/gebruikers/nieuw/', '/organisaties/',
            '/planning/inhuur/', '/planning/inhuur/?status=', '/magazijn/retour/', f'/magazijn/retour/?opdracht={o.pk}',
            '/magazijn/?tab=uit', '/magazijn/?tab=buiten', '/magazijn/?tab=uit&dagen=30',
        ]

    def test_eigenaar_alle_paginas(self):
        self.login('eigenaar', self.sl)
        for url in self.pagina_urls():
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
        t = Toestel.objects.filter(organisatie=self.sl).first()
        self.assertRedirects(self.client.get(f'/scan/{t.code}/'), t.get_absolute_url())
        self.assertRedirects(self.client.get(f'/scan/?code={t.serienummer}'), t.get_absolute_url())

    def test_rollen(self):
        verwacht = {
            'magazijn': {'/offertes/': 403, '/klanten/': 403, '/magazijn/': 200, '/inventaris/': 200,
                         '/gebruikers/': 403},
            'freelancer': {'/': 302, '/planning/mijn/': 200, '/inventaris/': 403, '/offertes/': 403,
                           '/personeel/beschikbaarheid/': 200, '/magazijn/': 403},
            'medewerker': {'/offertes/': 200, '/gebruikers/': 403, '/organisaties/': 403},
            'beheerder': {'/gebruikers/': 200, '/organisaties/': 403},
        }
        for naam, urls in verwacht.items():
            self.login(naam, self.sl)
            for url, code in urls.items():
                self.assertEqual(self.client.get(url).status_code, code, f'{naam} {url}')

    def test_magazijn_ziet_geen_prijzen(self):
        self.login('magazijn', self.sl)
        a = Artikel.objects.get(organisatie=self.sl, naam__startswith='Moving head')
        r = self.client.get(f'/inventaris/{a.pk}/')
        self.assertNotContains(r, 'Aankoopprijs')
        r = self.client.get('/inventaris/nieuw/')
        self.assertNotContains(r, 'huurprijs_dag')

    def test_freelancer_ziet_enkel_eigen_opdrachten(self):
        self.login('freelancer', self.sl)
        eigen = Opdracht.objects.get(titel='Brouwerijfeesten 2026')
        ander = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')
        self.assertEqual(self.client.get(f'/planning/opdrachten/{eigen.pk}/').status_code, 200)
        self.assertEqual(self.client.get(f'/planning/opdrachten/{ander.pk}/').status_code, 404)


class ScheidingTest(Basis):
    def test_geen_toegang_tot_andere_organisatie(self):
        # 'magazijn' is enkel lid van S&L; probeert data van Ambiance Fabriek te openen
        self.login('magazijn', self.sl)
        a_af = Artikel.objects.filter(organisatie=self.af).first()
        self.assertEqual(self.client.get(f'/inventaris/{a_af.pk}/').status_code, 404)
        r = self.client.post(reverse('wissel_organisatie', args=[self.af.pk]))
        self.assertEqual(r.status_code, 404)

    def test_lijsten_gescheiden(self):
        self.login('eigenaar', self.af)
        r = self.client.get('/inventaris/')
        self.assertContains(r, 'Statafel')
        self.assertNotContains(r, 'Moving head')
        r = self.client.get('/klanten/')
        self.assertNotContains(r, 'Brouwerij De Vos')

    def test_keuzelijsten_gefilterd(self):
        self.login('eigenaar', self.af)
        r = self.client.get('/planning/opdrachten/nieuw/')
        self.assertContains(r, 'Trouwzaal Het Hof')
        self.assertNotContains(r, 'Brouwerij De Vos')

    def test_nieuwe_organisatie_krijgt_categorieen(self):
        org = Organisatie.objects.create(naam='Test BV')
        self.assertEqual(org.lidmaatschappen.count(), 0)
        from inventaris.models import Categorie
        self.assertEqual(Categorie.objects.filter(organisatie=org).count(), 7)
        self.assertTrue(Categorie.objects.filter(organisatie=org, naam='Video').exists())


class BeschikbaarheidTest(Basis):
    def setUp(self):
        self.login('eigenaar', self.sl)
        self.mh = Artikel.objects.get(organisatie=self.sl, naam__startswith='Moving head')  # 8 stuks
        self.k = Klant.objects.filter(organisatie=self.sl).first()

    def maak(self, dag, duur=1):
        start = timezone.now().replace(microsecond=0) + timedelta(days=dag)
        return Opdracht.objects.create(organisatie=self.sl, titel=f'T{dag}', klant=self.k, opbouw_start=start,
                                       afbraak_einde=start + timedelta(days=duur), status='bevestigd')

    def test_dubbele_boeking_geweigerd(self):
        a = self.maak(60)
        b = self.maak(60)
        self.client.post(f'/planning/opdrachten/{a.pk}/reservering/', {'artikel': self.mh.pk, 'aantal': 6})
        self.assertEqual(a.reserveringen.get().aantal, 6)
        r = self.client.post(f'/planning/opdrachten/{b.pk}/reservering/', {'artikel': self.mh.pk, 'aantal': 3},
                             follow=True)
        self.assertContains(r, 'uit eigen voorraad beschikbaar')
        self.assertFalse(b.reserveringen.exists())
        self.client.post(f'/planning/opdrachten/{b.pk}/reservering/', {'artikel': self.mh.pk, 'aantal': 2})
        self.assertEqual(b.reserveringen.get().aantal, 2)

    def test_opeenvolgende_opdrachten_delen_materiaal(self):
        a = self.maak(70, 1)
        b = self.maak(72, 1)
        c = self.maak(69, 5)  # overlapt met beide, maar a en b overlappen niet met elkaar
        Reservering.objects.create(opdracht=a, artikel=self.mh, aantal=5)
        Reservering.objects.create(opdracht=b, artikel=self.mh, aantal=5)
        self.assertEqual(beschikbaar(self.mh, c.opbouw_start, c.afbraak_einde), 8 - 5)

    def test_datum_wijzigen_met_overboeking_geweigerd(self):
        a = self.maak(80)
        b = self.maak(85)
        Reservering.objects.create(opdracht=a, artikel=self.mh, aantal=7)
        Reservering.objects.create(opdracht=b, artikel=self.mh, aantal=7)
        data = {'titel': b.titel, 'klant': self.k.pk, 'type': 'crew', 'status': 'bevestigd', 'facturatie': 'te_factureren',
                'opbouw_start': timezone.localtime(a.opbouw_start).strftime('%Y-%m-%dT%H:%M'),
                'afbraak_einde': timezone.localtime(a.afbraak_einde).strftime('%Y-%m-%dT%H:%M')}
        r = self.client.post(f'/planning/opdrachten/{b.pk}/wijzig/', data)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Overboeking')
        b.refresh_from_db()
        self.assertNotEqual(b.opbouw_start, a.opbouw_start)

    def test_crew_conflict(self):
        o = Opdracht.objects.get(titel='Brouwerijfeesten 2026')
        m = o.toewijzingen.first().medewerker
        a = self.maak(0, 1)
        r = self.client.post(f'/planning/opdrachten/{a.pk}/crew/nieuw/', {
            'medewerker': m.pk, 'start': timezone.localtime(o.opbouw_start).strftime('%Y-%m-%dT%H:%M'),
            'einde': timezone.localtime(o.afbraak_einde).strftime('%Y-%m-%dT%H:%M')})
        self.assertContains(r, 'al ingepland')


class OfferteTest(Basis):
    def test_totalen_en_btw(self):
        off = Offerte.objects.filter(organisatie=self.sl).first()
        t = off.totalen()
        self.assertEqual(t['excl'], t['subtotaal'] - t['korting'])
        self.assertEqual(t['incl'], t['excl'] + t['btw_totaal'])
        self.assertEqual(t['btw'][0]['pct'], Decimal('21.0'))

    def test_offerte_maken_en_omzetten(self):
        self.login('medewerker', self.sl)
        k = Klant.objects.get(organisatie=self.sl, naam__startswith='Brouwerij')
        par = Artikel.objects.get(organisatie=self.sl, naam__startswith='LED PAR')
        start = timezone.localtime() + timedelta(days=90)
        data = {
            'titel': 'Testofferte', 'klant': k.pk, 'datum': '2026-12-01', 'geldig_tot': '2026-12-31', 'type': 'crew',
            'opbouw_start': start.strftime('%Y-%m-%dT%H:%M'),
            'afbraak_einde': (start + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'), 'korting_pct': '10',
            'regels-TOTAL_FORMS': '2', 'regels-INITIAL_FORMS': '0', 'regels-MIN_NUM_FORMS': '0',
            'regels-MAX_NUM_FORMS': '1000',
            'regels-0-soort': 'materiaal', 'regels-0-artikel': par.pk, 'regels-0-omschrijving': 'PAR',
            'regels-0-aantal': '10', 'regels-0-dagen': '2', 'regels-0-eenheidsprijs': '12', 'regels-0-korting_pct': '0',
            'regels-0-btw_pct': '21.0', 'regels-0-volgorde': '0',
            'regels-1-soort': 'transport', 'regels-1-omschrijving': 'Transport', 'regels-1-aantal': '1',
            'regels-1-dagen': '1', 'regels-1-eenheidsprijs': '100', 'regels-1-korting_pct': '0',
            'regels-1-btw_pct': '21.0', 'regels-1-volgorde': '1',
        }
        r = self.client.post('/offertes/nieuw/', data)
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['formset'].errors)
        off = Offerte.objects.get(titel='Testofferte')
        t = off.totalen()
        self.assertEqual(t['subtotaal'], Decimal('340.00'))
        self.assertEqual(t['excl'], Decimal('306.00'))
        self.assertEqual(t['incl'], Decimal('370.26'))
        self.assertTrue(off.nummer.startswith('SLO-'))
        self.assertEqual(self.client.get(f'/offertes/{off.pk}/pdf/')['Content-Type'], 'application/pdf')
        self.client.post(f'/offertes/{off.pk}/omzetten/')
        off.refresh_from_db()
        self.assertEqual(off.status, 'omgezet')
        self.assertEqual(off.opdracht.reserveringen.get().aantal, 10)


class MagazijnTest(Basis):
    def setUp(self):
        self.login('magazijn', self.sl)
        self.o = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')

    def test_volledige_bonflow(self):
        r = self.client.post(f'/magazijn/bonnen/nieuw/{self.o.pk}/', {
            'omschrijving': 'Ophaling', 'vul_aan': 'on',
            'datum_uit': timezone.localtime().strftime('%Y-%m-%dT%H:%M'),
            'verwacht_retour': timezone.localtime(self.o.afbraak_einde).strftime('%Y-%m-%dT%H:%M')})
        bon = Uitleverbon.objects.get(opdracht=self.o)
        self.assertEqual(r.status_code, 302)
        # PAR (8) en XLR (4) automatisch, serie-items niet
        self.assertEqual(bon.regels.count(), 2)
        top = Artikel.objects.get(organisatie=self.sl, naam__startswith='Topspeaker')
        vrij = top.toestellen.filter(status='beschikbaar')
        t1, t2 = vrij[0], vrij[1]
        self.client.post(f'/magazijn/bonnen/{bon.pk}/scan/', {'code': t1.code})
        self.client.post(f'/magazijn/bonnen/{bon.pk}/scan/', {'code': t2.serienummer})
        self.client.post(f'/magazijn/bonnen/{bon.pk}/scan/', {'code': t2.serienummer})  # dubbel
        self.assertEqual(bon.regels.filter(toestel__isnull=False).count(), 2)
        self.client.post(f'/magazijn/bonnen/{bon.pk}/uitgeven/')
        bon.refresh_from_db()
        t1.refresh_from_db()
        self.assertEqual(bon.status, 'uitgegeven')
        self.assertEqual(t1.status, 'uitgegeven')
        self.assertEqual(bon.totaal_buiten(), 8 + 4 + 2)

        # gedeeltelijke retour: t1 ok, t2 beschadigd, PAR 6 terug waarvan 1 schade, 1 ontbreekt
        r1 = bon.regels.get(toestel=t1)
        r2 = bon.regels.get(toestel=t2)
        rp = bon.regels.get(artikel__naam__startswith='LED PAR')
        self.client.post(f'/magazijn/bonnen/{bon.pk}/retour/', {
            f'r{r1.pk}_keuze': 'ok', f'r{r2.pk}_keuze': 'schade', f'r{r2.pk}_opm': 'Rooster gedeukt',
            f'r{rp.pk}_retour': '6', f'r{rp.pk}_schade': '1', f'r{rp.pk}_ontbrekend': '1'})
        bon.refresh_from_db()
        t1.refresh_from_db()
        t2.refresh_from_db()
        self.assertEqual(bon.status, 'deels_retour')
        self.assertEqual(t1.status, 'beschikbaar')
        self.assertEqual(t2.status, 'defect')
        self.assertTrue(Schademelding.objects.filter(toestel=t2, omschrijving='Rooster gedeukt').exists())
        self.assertEqual(Ontbrekend.objects.get(bonregel=rp).aantal, 1)
        par = rp.artikel
        self.assertEqual(par.inzetbaar_aantal(), 24 - 1 - 1)
        self.assertEqual(bon.totaal_buiten(), 1 + 4)  # 1 PAR + 4 XLR

        # te veel retour wordt geweigerd
        self.client.post(f'/magazijn/bonnen/{bon.pk}/retour/', {f'r{rp.pk}_retour': '5'})
        rp.refresh_from_db()
        self.assertEqual(rp.aantal_retour, 6)

        # rest terug
        rx = bon.regels.get(artikel__naam__startswith='XLR')
        self.client.post(f'/magazijn/bonnen/{bon.pk}/retour/', {f'r{rp.pk}_retour': '1', f'r{rx.pk}_retour': '4'})
        bon.refresh_from_db()
        self.assertEqual(bon.status, 'retour')

        # ontbrekende PAR teruggevonden
        ob = Ontbrekend.objects.get(bonregel=rp)
        ob.status = 'teruggevonden'
        ob.save()
        self.assertEqual(par.inzetbaar_aantal(), 24 - 1)

        # schade hersteld -> toestel weer beschikbaar
        s = Schademelding.objects.get(toestel=t2)
        s.status = 'hersteld'
        s.save()
        t2.refresh_from_db()
        self.assertEqual(t2.status, 'beschikbaar')

        self.assertEqual(self.client.get(f'/magazijn/bonnen/{bon.pk}/pdf/')['Content-Type'], 'application/pdf')

    def test_uitgegeven_toestel_niet_op_tweede_bon(self):
        bon1 = Uitleverbon.objects.filter(status='uitgegeven').first()
        t = bon1.regels.exclude(toestel=None).first().toestel
        bon2 = Uitleverbon.objects.create(organisatie=self.sl, opdracht=self.o, nummer='X',
                                          datum_uit=timezone.now(), verwacht_retour=timezone.now())
        self.client.post(f'/magazijn/bonnen/{bon2.pk}/scan/', {'code': t.code})
        self.assertFalse(bon2.regels.exists())

    def test_handtekening(self):
        bon = Uitleverbon.objects.filter(status='uitgegeven').first()
        png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
        self.client.post(f'/magazijn/bonnen/{bon.pk}/handtekening/', {'handtekening': png, 'ontvanger_naam': 'Jan'})
        bon.refresh_from_db()
        self.assertEqual(bon.ontvanger_naam, 'Jan')
        self.assertIsNotNone(bon.getekend_op)
        self.assertEqual(self.client.get(f'/magazijn/bonnen/{bon.pk}/pdf/').status_code, 200)

    def test_verbruik_wordt_afgeboekt(self):
        gaffa = Artikel.objects.get(organisatie=self.sl, naam__startswith='Gaffa')
        voor = gaffa.voorraad
        bon = Uitleverbon.objects.create(organisatie=self.sl, opdracht=self.o, nummer='Y',
                                         datum_uit=timezone.now(), verwacht_retour=timezone.now())
        BonRegel.objects.create(bon=bon, artikel=gaffa, aantal=2)
        self.client.post(f'/magazijn/bonnen/{bon.pk}/uitgeven/')
        gaffa.refresh_from_db()
        self.assertEqual(gaffa.voorraad, voor - 2)
        r = bon.regels.get()
        self.client.post(f'/magazijn/bonnen/{bon.pk}/retour/', {f'r{r.pk}_retour': '1'})
        gaffa.refresh_from_db()
        self.assertEqual(gaffa.voorraad, voor - 1)


class InhuurTest(Basis):
    def setUp(self):
        self.login('eigenaar', self.sl)
        self.mh = Artikel.objects.get(organisatie=self.sl, naam__startswith='Moving head')  # 8 stuks
        self.k = Klant.objects.filter(organisatie=self.sl).first()
        start = timezone.now().replace(microsecond=0) + timedelta(days=100)
        self.a, self.b = [Opdracht.objects.create(
            organisatie=self.sl, titel=t, klant=self.k, opbouw_start=start, afbraak_einde=start + timedelta(days=1),
            status='bevestigd') for t in ('Inhuur A', 'Inhuur B')]
        Reservering.objects.create(opdracht=self.a, artikel=self.mh, aantal=6)

    def test_tekort_extern_inhuren(self):
        url = f'/planning/opdrachten/{self.b.pk}/reservering/'
        self.client.post(url, {'artikel': self.mh.pk, 'aantal': 5})
        self.assertFalse(self.b.reserveringen.exists())
        r = self.client.post(url, {'artikel': self.mh.pk, 'aantal': 5, 'tekort_extern': 'on'}, follow=True)
        res = self.b.reserveringen.get()
        self.assertEqual((res.aantal, res.aantal_extern, res.aantal_eigen), (5, 3, 2))
        self.assertContains(r, 'extern in te huren')
        # eigen materiaal is nu volledig bezet, het ingehuurde telt niet mee
        self.assertEqual(beschikbaar(self.mh, self.b.opbouw_start, self.b.afbraak_einde), 0)
        from planning.beschikbaarheid import controleer_opdracht
        self.assertEqual(controleer_opdracht(self.b), [])
        # samenvoegen: nog 2 erbij met tekort extern
        self.client.post(url, {'artikel': self.mh.pk, 'aantal': 2, 'tekort_extern': 'on'})
        res.refresh_from_db()
        self.assertEqual((res.aantal, res.aantal_extern), (7, 5))
        # inhuurlijst en dashboard
        self.assertContains(self.client.get('/planning/inhuur/'), 'Inhuur B')
        self.assertContains(self.client.get('/'), 'extern in te huren')
        self.client.post(f'/planning/inhuur/{res.pk}/', {
            f'i{res.pk}-inhuur_status': 'bevestigd', f'i{res.pk}-inhuur_leverancier': 'Collega Verhuur',
            f'i{res.pk}-inhuur_referentie': 'PO-12', f'i{res.pk}-inhuur_kost': '150'})
        res.refresh_from_db()
        self.assertEqual((res.inhuur_status, res.inhuur_leverancier, res.inhuur_kost), ('bevestigd', 'Collega Verhuur', 150))
        self.assertNotContains(self.client.get('/'), 'extern in te huren')

    def test_extern_deel_kan_niet_groter_dan_totaal(self):
        res = Reservering.objects.create(opdracht=self.b, artikel=self.mh, aantal=2)
        self.client.post(f'/planning/reservering/{res.pk}/', {'artikel': self.mh.pk, 'aantal': 2, 'aantal_extern': 3})
        res.refresh_from_db()
        self.assertEqual(res.aantal_extern, 0)
        self.client.post(f'/planning/reservering/{res.pk}/', {'artikel': self.mh.pk, 'aantal': 2, 'aantal_extern': 2})
        res.refresh_from_db()
        self.assertEqual(res.aantal_extern, 2)

    def test_magazijn_mag_inhuurstatus_wijzigen_freelancer_niet(self):
        res = Reservering.objects.create(opdracht=self.b, artikel=self.mh, aantal=4, aantal_extern=2)
        self.login('freelancer', self.sl)
        self.assertEqual(self.client.get('/planning/inhuur/').status_code, 403)
        self.login('magazijn', self.sl)
        r = self.client.get('/planning/inhuur/')
        self.assertContains(r, 'Inhuur B')
        self.client.post(f'/planning/inhuur/{res.pk}/', {f'i{res.pk}-inhuur_status': 'ontvangen',
                                                          f'i{res.pk}-inhuur_kost': '999'})
        res.refresh_from_db()
        self.assertEqual(res.inhuur_status, 'ontvangen')
        self.assertIsNone(res.inhuur_kost)  # magazijn ziet geen prijzen en kan ze dus ook niet zetten

    def test_extern_op_uitleverbon(self):
        Reservering.objects.create(opdracht=self.b, artikel=self.mh, aantal=5, aantal_extern=3)
        self.client.post(f'/magazijn/bonnen/nieuw/{self.b.pk}/', {
            'omschrijving': 'Levering', 'vul_aan': 'on',
            'datum_uit': timezone.localtime().strftime('%Y-%m-%dT%H:%M'),
            'verwacht_retour': timezone.localtime(self.b.afbraak_einde).strftime('%Y-%m-%dT%H:%M')})
        bon = Uitleverbon.objects.get(opdracht=self.b)
        ext = bon.regels.get()
        self.assertTrue(ext.extern)
        self.assertEqual(ext.aantal, 3)
        self.client.post(f'/magazijn/bonnen/{bon.pk}/uitgeven/')
        bon.refresh_from_db()
        self.assertEqual(bon.status, 'uitgegeven')
        self.assertEqual(bon.totaal_buiten(), 3)

    def test_offerte_omzetten_met_tekort_zet_rest_op_inhuurlijst(self):
        off = Offerte.objects.create(organisatie=self.sl, klant=self.k, titel='Groot event',
                                     opbouw_start=self.b.opbouw_start, afbraak_einde=self.b.afbraak_einde)
        off.regels.create(soort='materiaal', artikel=self.mh, omschrijving='MH', aantal=5, dagen=1,
                          eenheidsprijs=10)
        self.client.post(f'/offertes/{off.pk}/omzetten/')
        off.refresh_from_db()
        res = off.opdracht.reserveringen.get()
        self.assertEqual((res.aantal, res.aantal_extern), (5, 3))


class LadenEnRetourTest(Basis):
    def setUp(self):
        self.login('magazijn', self.sl)
        self.o = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')
        self.client.post(f'/magazijn/bonnen/nieuw/{self.o.pk}/', {
            'omschrijving': 'Ophaling', 'vul_aan': 'on',
            'datum_uit': timezone.localtime().strftime('%Y-%m-%dT%H:%M'),
            'verwacht_retour': timezone.localtime(self.o.afbraak_einde).strftime('%Y-%m-%dT%H:%M')})
        self.bon = Uitleverbon.objects.get(opdracht=self.o)
        self.par = self.bon.regels.get(artikel__naam__startswith='LED PAR')  # 8
        self.xlr = self.bon.regels.get(artikel__naam__startswith='XLR')  # 4

    def test_aanvinken_en_enkel_geladen_uitgeven(self):
        self.assertEqual(self.par.aantal_geladen, 0)
        # PAR scannen: staat al op de bon -> wordt (deels) aangevinkt, niet dubbel toegevoegd
        self.client.post(f'/magazijn/bonnen/{self.bon.pk}/scan/', {'code': self.par.artikel.code, 'aantal': 5})
        self.par.refresh_from_db()
        self.assertEqual((self.par.aantal, self.par.aantal_geladen), (8, 5))
        # XLR aanvinken via de checkbox (fetch)
        r = self.client.post(f'/magazijn/regel/{self.xlr.pk}/geladen/', {'geladen': '1'},
                             HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(r.json()['totaal_geladen'], 9)
        # toestel scannen dat nog niet op de bon stond -> toegevoegd en geladen
        top = Artikel.objects.get(organisatie=self.sl, naam__startswith='Topspeaker')
        t = top.toestellen.filter(status='beschikbaar').first()
        self.client.post(f'/magazijn/bonnen/{self.bon.pk}/scan/', {'code': t.code})
        self.assertTrue(self.bon.regels.get(toestel=t).geladen)
        detail = self.client.get(f'/magazijn/bonnen/{self.bon.pk}/')
        self.assertContains(detail, 'Geladen uitgeven')
        self.client.post(f'/magazijn/bonnen/{self.bon.pk}/uitgeven/', {'modus': 'geladen'})
        self.bon.refresh_from_db()
        self.par.refresh_from_db()
        self.assertEqual(self.bon.status, 'uitgegeven')
        self.assertEqual(self.par.aantal, 5)
        status = {x['artikel'].naam[:7]: x for x in self.o.materiaal_status()}
        self.assertEqual(status['LED PAR']['nog_te_leveren'], 3)
        self.assertEqual(status['XLR-kab']['nog_te_leveren'], 0)
        overzicht = self.client.get('/magazijn/?tab=uit&dagen=90')
        self.assertContains(overzicht, self.o.titel)

    def test_niets_aangevinkt_geladen_uitgeven_geweigerd(self):
        self.client.post(f'/magazijn/bonnen/{self.bon.pk}/uitgeven/', {'modus': 'geladen'})
        self.bon.refresh_from_db()
        self.assertEqual(self.bon.status, 'concept')

    def test_retour_scannen_en_alles_binnen(self):
        top = Artikel.objects.get(organisatie=self.sl, naam__startswith='Topspeaker')
        t = top.toestellen.filter(status='beschikbaar').first()
        self.client.post(f'/magazijn/bonnen/{self.bon.pk}/scan/', {'code': t.code})
        self.client.post(f'/magazijn/bonnen/{self.bon.pk}/uitgeven/', {'modus': 'alles'})
        t.refresh_from_db()
        self.assertEqual(t.status, 'uitgegeven')
        # toestel binnen scannen (zonder opdracht te kiezen)
        r = self.client.post('/magazijn/retour/', {'code': t.serienummer or t.code, 'toestand': 'ok'}, follow=True)
        t.refresh_from_db()
        self.assertEqual(t.status, 'beschikbaar')
        self.assertContains(r, 'terug')
        # PAR op aantal binnen scannen, 2 beschadigd
        self.client.post('/magazijn/retour/', {'code': self.par.artikel.code, 'aantal': 2, 'toestand': 'schade',
                                               'opdracht': self.o.pk})
        self.par.refresh_from_db()
        self.assertEqual((self.par.aantal_retour, self.par.aantal_beschadigd), (2, 2))
        self.assertTrue(Schademelding.objects.filter(bonregel=self.par, aantal=2).exists())
        # te veel scannen wordt geweigerd
        self.client.post('/magazijn/retour/', {'code': self.par.artikel.code, 'aantal': 50, 'opdracht': self.o.pk})
        self.par.refresh_from_db()
        self.assertEqual(self.par.aantal_retour, 2)
        # de rest in een keer binnen
        r = self.client.post(f'/magazijn/retour/opdracht/{self.o.pk}/alles/', follow=True)
        self.bon.refresh_from_db()
        self.assertEqual(self.bon.status, 'retour')
        self.assertContains(r, 'Je kan de opdracht nu afronden')
        self.assertEqual(self.o.materiaal_buiten(), [])

    def test_externe_volgende_url_genegeerd(self):
        r = self.client.post(f'/magazijn/retour/opdracht/{self.o.pk}/alles/', {'volgende': 'https://kwaad.example/'})
        self.assertEqual(r['Location'], self.o.get_absolute_url())


class KleineVerbeteringenTest(Basis):
    def test_artikelformulier_markeert_velden_per_soort(self):
        self.login('eigenaar', self.sl)
        r = self.client.get('/inventaris/nieuw/')
        self.assertContains(r, 'data-soort="aantal"')
        self.assertContains(r, 'data-soort="verbruik"')

    def test_crewkost_valt_terug_op_functie(self):
        from personeel.models import Functie
        from planning.models import CrewToewijzing
        o = Opdracht.objects.get(titel='Brouwerijfeesten 2026')
        f = Functie.objects.filter(organisatie=self.sl).first()
        f.kostprijs = Decimal('200')
        f.save()
        t = CrewToewijzing(opdracht=o, functie=f, start=o.opbouw_start, einde=o.opbouw_start + timedelta(hours=8))
        self.assertEqual(t.kost, Decimal('200'))
        t.dagprijs = Decimal('150')
        self.assertEqual(t.kost, Decimal('150'))


class InstellingenTest(Basis):
    def setUp(self):
        self.login('eigenaar', self.sl)

    def test_alle_tabbladen_laden(self):
        for tab in ('bedrijf', 'werking', 'lijsten', 'export', 'systeem'):
            r = self.client.get(f'/instellingen/?tab={tab}')
            self.assertEqual(r.status_code, 200, tab)
        self.assertContains(self.client.get('/instellingen/?tab=systeem'), 'Back-up downloaden')

    def test_toegang(self):
        self.login('beheerder', self.sl)
        self.assertEqual(self.client.get('/instellingen/').status_code, 403)
        # eigenaar zonder superadmin: geen tabblad systeem, geen back-up
        from accounts.models import Lidmaatschap, Rol
        g = Gebruiker.objects.create_user('eigenaar2', password='x')
        Lidmaatschap.objects.create(gebruiker=g, organisatie=self.sl, rol=Rol.standaard(self.sl, 'eigenaar'))
        self.login('eigenaar2', self.sl)
        r = self.client.get('/instellingen/?tab=systeem')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Back-up downloaden')
        self.assertEqual(self.client.get('/instellingen/backup/').status_code, 403)
        self.assertEqual(self.client.post(f'/instellingen/organisatie/{self.af.pk}/actief/').status_code, 403)

    def test_werking_opslaan_en_toepassen(self):
        data = {'app_naam': 'S&L Manager', 'accentkleur': '#ff8800', 'opbouw_uur': '07:30', 'afbraak_uur': '22:00',
                'dubbele_boekingen': 'blokkeren', 'offerte_geldigheid_dagen': 14, 'keuring_vervallen': 'waarschuwen',
                'bon_voorwaarden': 'Eigen tekst', 'bon_groeperen_vanaf': 30, 'keuring_waarschuwing_dagen': 45, 'overboeking_horizon_dagen': 90,
                'crew_bevestiging_dagen': 5, 'vertrek_dagen': 3, 'uitlever_dagen': 21,
                'bestanden_quotum_mb': 2048, 'bestanden_bewaren_maanden': 0}
        self.client.post('/instellingen/?tab=werking', data)
        from instellingen.models import Instellingen
        inst = Instellingen.objects.get(organisatie=self.sl)
        self.assertEqual((inst.accentkleur, inst.offerte_geldigheid_dagen), ('#ff8800', 14))
        r = self.client.get('/')
        self.assertContains(r, '--sl-groen: #ff8800')
        self.assertContains(r, 'S&amp;L Manager')
        # andere organisatie blijft standaard
        self.login('eigenaar', self.af)
        self.assertNotContains(self.client.get('/'), '#ff8800')
        self.login('eigenaar', self.sl)
        r = self.client.get('/planning/opdrachten/nieuw/?datum=2027-03-01')
        self.assertContains(r, '2027-03-01T07:30')
        r = self.client.get('/offertes/nieuw/')
        self.assertContains(r, (timezone.localdate() + timedelta(days=14)).isoformat())
        self.assertContains(self.client.get('/magazijn/'), 'komende 3 dagen')
        # ongeldige kleur geweigerd
        data['accentkleur'] = 'rood'
        r = self.client.post('/instellingen/?tab=werking', data)
        self.assertEqual(r.status_code, 200)
        inst.refresh_from_db()
        self.assertEqual(inst.accentkleur, '#ff8800')

    def test_tekort_enkel_waarschuwen(self):
        from instellingen.models import Instellingen
        inst = Instellingen.voor(self.sl)
        inst.dubbele_boekingen = 'waarschuwen'
        inst.save()
        mh = Artikel.objects.get(organisatie=self.sl, naam__startswith='Moving head')
        k = Klant.objects.filter(organisatie=self.sl).first()
        start = timezone.now() + timedelta(days=120)
        o = Opdracht.objects.create(organisatie=self.sl, titel='Te veel', klant=k, opbouw_start=start,
                                    afbraak_einde=start + timedelta(days=1), status='bevestigd')
        r = self.client.post(f'/planning/opdrachten/{o.pk}/reservering/', {'artikel': mh.pk, 'aantal': 20}, follow=True)
        self.assertEqual(o.reserveringen.get().aantal, 20)
        self.assertContains(r, 'Let op, overboeking')

    def test_vervallen_keuring_blokkeren(self):
        from instellingen.models import Instellingen
        inst = Instellingen.voor(self.sl)
        inst.keuring_vervallen = 'blokkeren'
        inst.save()
        t = Toestel.objects.filter(organisatie=self.sl, status='beschikbaar').first()
        t.volgende_keuring = timezone.localdate() - timedelta(days=1)
        t.save()
        o = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')
        bon = Uitleverbon.objects.create(organisatie=self.sl, opdracht=o, nummer='K',
                                         datum_uit=timezone.now(), verwacht_retour=timezone.now())
        self.client.post(f'/magazijn/bonnen/{bon.pk}/scan/', {'code': t.code})
        self.assertFalse(bon.regels.exists())

    def test_exports_en_backup(self):
        for soort in ('artikelen', 'toestellen', 'klanten', 'opdrachten', 'medewerkers'):
            r = self.client.get(f'/instellingen/export/{soort}.csv')
            self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8', soort)
        inhoud = self.client.get('/instellingen/export/klanten.csv').content.decode('utf-8-sig')
        self.assertIn('Brouwerij De Vos', inhoud)
        self.assertNotIn('Trouwzaal Het Hof', inhoud)  # klant van Ambiance Fabriek
        # de testdatabase zit in het geheugen: gebruik een tijdelijk databasebestand als bron
        import sqlite3
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            bron = f'{d}/bron.sqlite3'
            c = sqlite3.connect(bron)
            c.execute('create table t (x)')
            c.commit()
            c.close()
            with mock.patch('instellingen.views._bron_pad', return_value=bron):
                r = self.client.get('/instellingen/backup/')
                self.assertEqual(r.status_code, 200)
                self.assertTrue(b''.join(r.streaming_content).startswith(b'SQLite format 3'))
                r.close()

    def test_organisatie_deactiveren(self):
        self.client.post(f'/instellingen/organisatie/{self.sl.pk}/actief/')  # huidige: geweigerd
        self.sl.refresh_from_db()
        self.assertTrue(self.sl.actief)
        self.client.post(f'/instellingen/organisatie/{self.af.pk}/actief/')
        self.af.refresh_from_db()
        self.assertFalse(self.af.actief)


class NogEenTest(Basis):
    def test_artikel_opslaan_en_nog_een(self):
        self.login('eigenaar', self.sl)
        from inventaris.models import Categorie
        cat = Categorie.objects.get(organisatie=self.sl, naam='Geluid')
        r = self.client.get('/inventaris/nieuw/')
        self.assertContains(r, 'Opslaan &amp; nog een')
        r = self.client.post('/inventaris/nieuw/', {
            'naam': 'Monitor 12"', 'categorie': cat.pk, 'soort': 'aantal', 'merk': 'Merk X', 'aantal': 4,
            'voorraad': 0, 'eenheid': 'stuk', 'min_voorraad': 0, 'huurprijs_dag': 20, 'verkoopprijs': 0,
            'aankoopprijs': 0, 'actief': 'on', 'nog_een': '1'})
        self.assertTrue(Artikel.objects.filter(organisatie=self.sl, naam='Monitor 12"').exists())
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith('/inventaris/nieuw/?'))
        self.assertIn(f'categorie={cat.pk}', r['Location'])
        self.assertIn('merk=Merk+X', r['Location'])
        r = self.client.get(r['Location'])
        self.assertContains(r, f'<option value="{cat.pk}" selected>')
        self.assertContains(r, 'value="Merk X"')
        self.assertContains(r, 'href="/inventaris/"')  # annuleren gaat terug naar de inventaris
        # gewone knop: naar het artikel
        r = self.client.post('/inventaris/nieuw/', {
            'naam': 'Monitor 15"', 'categorie': cat.pk, 'soort': 'aantal', 'aantal': 2, 'voorraad': 0,
            'eenheid': 'stuk', 'min_voorraad': 0, 'huurprijs_dag': 25, 'verkoopprijs': 0, 'aankoopprijs': 0})
        a = Artikel.objects.get(organisatie=self.sl, naam='Monitor 15"')
        self.assertEqual(r['Location'], a.get_absolute_url())

    def test_nieuwe_opdracht_zonder_nog_een(self):
        self.login('eigenaar', self.sl)
        self.assertNotContains(self.client.get('/planning/opdrachten/nieuw/'), 'nog een')


class AankoopprijsTest(Basis):
    def test_aankoopprijs_optioneel(self):
        self.login('eigenaar', self.sl)
        from inventaris.models import Categorie
        cat = Categorie.objects.get(organisatie=self.sl, naam='Licht')
        self.client.post('/inventaris/nieuw/', {
            'naam': 'Zonder aankoopprijs', 'categorie': cat.pk, 'soort': 'aantal', 'aantal': 3, 'voorraad': 0,
            'eenheid': 'stuk', 'min_voorraad': 0, 'huurprijs_dag': 10, 'verkoopprijs': 0, 'aankoopprijs': ''})
        a = Artikel.objects.get(organisatie=self.sl, naam='Zonder aankoopprijs')
        self.assertEqual(a.aankoopprijs, 0)


class BonIndelingEnZoekTest(Basis):
    def test_kleine_bon_zonder_categorieen(self):
        from instellingen.models import Instellingen
        self.login('eigenaar', self.sl)
        bon = Uitleverbon.objects.filter(organisatie=self.sl).first()
        if bon is None:
            self.skipTest('geen bon in de testdata')
        from django.utils.html import escape
        cats = {escape(r.artikel.categorie.naam) for r in BonRegel.objects.filter(bon=bon)}
        inst = Instellingen.voor(self.sl)
        inst.bon_groeperen_vanaf = 30
        inst.save()
        r = self.client.get(f'/magazijn/bonnen/{bon.pk}/')
        for naam in cats:
            self.assertNotContains(r, f'</i> {naam}</td>')
        inst.bon_groeperen_vanaf = 0
        inst.save()
        r = self.client.get(f'/magazijn/bonnen/{bon.pk}/')
        for naam in cats:
            self.assertContains(r, f'</i> {naam}</td>')
        self.assertEqual(self.client.get(f'/magazijn/bonnen/{bon.pk}/pdf/').status_code, 200)

    def test_artikel_keuzelijst_doorzoekbaar(self):
        self.login('eigenaar', self.sl)
        o = Opdracht.objects.filter(organisatie=self.sl).first()
        r = self.client.get(o.get_absolute_url())
        self.assertContains(r, '<optgroup label="Licht">')
        self.assertContains(r, 'data-zoek=')


class RechtenTest(Basis):
    """Rollen per organisatie, prijzen afschermen, geen rechten weggeven die je zelf niet hebt."""

    def rol(self, code, org=None):
        from accounts.models import Rol
        return Rol.objects.get(organisatie=org or self.sl, code=code)

    def test_elke_organisatie_eigen_standaardrollen(self):
        from accounts.models import Rol
        org = Organisatie.objects.create(naam='Derde bedrijf')
        self.assertEqual(Rol.objects.filter(organisatie=org).count(), 5)
        self.assertNotEqual(self.rol('freelancer').pk, self.rol('freelancer', self.af).pk)

    def test_freelancer_ziet_andere_organisatie_niet(self):
        self.login('freelancer', self.sl)
        r = self.client.get('/', follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Ambiance Fabriek')
        self.assertEqual(self.client.post(f'/organisatie/{self.af.pk}/kies/').status_code, 404)
        o_af = Opdracht.objects.filter(organisatie=self.af).first()
        if o_af:
            self.assertEqual(self.client.get(o_af.get_absolute_url()).status_code, 404)
        # sessie vervalsen helpt niet: middleware valt terug op een toegestane organisatie
        s = self.client.session
        s['organisatie_id'] = self.af.pk
        s.save()
        self.client.get('/')
        self.assertEqual(self.client.session['organisatie_id'], self.sl.pk)

    def test_eigen_rol_aanmaken_en_toekennen(self):
        from accounts.models import Lidmaatschap, Rol
        self.login('eigenaar', self.sl)
        data = {'naam': 'Magazijn + klanten', 'beschrijving': '', 'm_dashboard': 1, 'm_inventaris': 2,
                'm_magazijn': 2, 'm_uitleverbonnen': 2, 'm_klanten': 1}
        data.update({f'm_{m}': 0 for m in ('planning', 'beschikbaarheid', 'offertes', 'personeel', 'prijzen',
                                            'gebruikers', 'instellingen', 'organisaties')})
        r = self.client.post('/gebruikers/rollen/nieuw/', data)
        self.assertEqual(r.status_code, 302)
        rol = Rol.objects.get(organisatie=self.sl, naam='Magazijn + klanten')
        self.assertEqual(rol.rechten['klanten'], 1)
        lid = Lidmaatschap.objects.get(gebruiker__username='magazijn', organisatie=self.sl)
        self.client.post(f'/gebruikers/{lid.pk}/', {'rol': rol.pk, 'actief': 'on'})
        lid.refresh_from_db()
        self.assertEqual(lid.rol, rol)
        self.login('magazijn', self.sl)
        self.assertEqual(self.client.get('/klanten/').status_code, 200)
        self.assertEqual(self.client.get('/klanten/nieuw/').status_code, 403)
        self.assertEqual(self.client.get('/planning/opdrachten/').status_code, 403)
        # rol in gebruik: niet te verwijderen
        self.login('eigenaar', self.sl)
        self.client.post(f'/gebruikers/rollen/{rol.pk}/verwijderen/')
        self.assertTrue(Rol.objects.filter(pk=rol.pk).exists())

    def test_prijzen_verborgen_zonder_recht(self):
        a = Artikel.objects.filter(organisatie=self.sl, soort='serie').first()
        self.login('magazijn', self.sl)
        r = self.client.get(a.get_absolute_url())
        self.assertNotContains(r, 'Huur per dag')
        self.assertNotContains(r, 'Aankoopwaarde')
        self.assertNotContains(self.client.get('/magazijn/schade/nieuw/'), 'herstelkosten')
        # zelfde gebruiker, rol mét prijzen
        rol = self.rol('magazijn')
        rol.rechten['prijzen'] = 1
        rol.save()
        self.assertContains(self.client.get(a.get_absolute_url()), 'Huur per dag')

    def test_crewkost_verborgen_voor_planner_zonder_prijzen(self):
        o = Opdracht.objects.get(organisatie=self.sl, titel='Brouwerijfeesten 2026')
        rol = self.rol('medewerker')
        rol.rechten['prijzen'] = 0
        rol.save()
        self.login('medewerker', self.sl)
        r = self.client.get(o.get_absolute_url())
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Totale crewkost')
        self.assertNotContains(self.client.get(f'/planning/opdrachten/{o.pk}/crew/nieuw/'), 'name="dagprijs"')

    def test_geen_rechten_weggeven_die_je_zelf_niet_hebt(self):
        from accounts.models import Lidmaatschap, Rol
        self.login('beheerder', self.sl)
        data = {'naam': 'Stiekem', 'beschrijving': ''}
        data.update({f'm_{m}': 2 for m in ('dashboard', 'planning', 'beschikbaarheid', 'inventaris', 'magazijn',
                                            'uitleverbonnen', 'klanten', 'offertes', 'personeel', 'prijzen',
                                            'gebruikers', 'instellingen', 'organisaties')})
        data['m_dashboard'] = 1
        self.client.post('/gebruikers/rollen/nieuw/', data)
        self.assertFalse(Rol.objects.filter(organisatie=self.sl, naam='Stiekem').exists())
        # eigenaarsrol niet toe te kennen, eigenaar niet aan te passen
        lid = Lidmaatschap.objects.get(gebruiker__username='magazijn', organisatie=self.sl)
        self.client.post(f'/gebruikers/{lid.pk}/', {'rol': self.rol('eigenaar').pk, 'actief': 'on'})
        lid.refresh_from_db()
        self.assertEqual(lid.rol.code, 'magazijn')
        eig = Lidmaatschap.objects.get(gebruiker__username='eigenaar', organisatie=self.sl)
        self.client.post(f'/gebruikers/{eig.pk}/verwijderen/')
        self.assertTrue(Lidmaatschap.objects.filter(pk=eig.pk).exists())
        # eigen rol niet te verhogen
        rol = self.rol('beheerder')
        data['naam'] = 'Beheerder'
        self.client.post(f'/gebruikers/rollen/{rol.pk}/', data)
        rol.refresh_from_db()
        self.assertEqual(rol.rechten['instellingen'], 0)

    def test_laatste_eigenaar_blijft(self):
        from accounts.models import Lidmaatschap
        g = Gebruiker.objects.create_user('eig2', password='x')
        Lidmaatschap.objects.create(gebruiker=g, organisatie=self.af, rol=self.rol('eigenaar', self.af))
        Lidmaatschap.objects.filter(gebruiker__username='eigenaar', organisatie=self.af).delete()
        mieke = Lidmaatschap.objects.get(gebruiker__username='medewerker', organisatie=self.af)
        mieke.rol = self.rol('eigenaar', self.af)
        mieke.save()
        self.login('eig2', self.af)
        self.client.post(f'/gebruikers/{mieke.pk}/', {'rol': self.rol('beheerder', self.af).pk, 'actief': 'on'})
        mieke.refresh_from_db()
        self.assertEqual(mieke.rol.code, 'beheerder')  # eig2 blijft eigenaar: mag
        self.login('medewerker', self.af)  # nu beheerder: mag eigenaar eig2 niet aanpassen
        lid = Lidmaatschap.objects.get(gebruiker=g, organisatie=self.af)
        self.client.post(f'/gebruikers/{lid.pk}/verwijderen/')
        self.assertTrue(Lidmaatschap.objects.filter(pk=lid.pk).exists())


class UitnodigingTest(Basis):
    def nodig_uit(self, rol_code='freelancer', org=None):
        from accounts.models import Rol, Uitnodiging
        org = org or self.sl
        self.login('beheerder' if org == self.sl else 'medewerker', org)
        rol = Rol.objects.get(organisatie=org, code=rol_code)
        r = self.client.post('/gebruikers/uitnodigen/', {'naam': 'Nieuwe', 'email': '', 'rol': rol.pk,
                                                         'geldig_dagen': 7})
        self.assertEqual(r.status_code, 302)
        u = Uitnodiging.objects.filter(organisatie=org).latest('aangemaakt')
        self.assertContains(self.client.get('/gebruikers/'), f'/uitnodiging/{u.token}/')
        self.client.logout()
        return u

    def test_nieuw_account_via_uitnodiging(self):
        from accounts.models import Lidmaatschap
        u = self.nodig_uit()
        url = f'/uitnodiging/{u.token}/'
        self.assertContains(self.client.get(url), 'S&amp;L Productions')
        r = self.client.post(url, {'username': 'nieuwe_fl', 'first_name': 'Nora', 'last_name': 'Nieuw',
                                   'email': 'nora@example.com', 'password1': 'Zeer-Veilig-42!',
                                   'password2': 'Zeer-Veilig-42!'})
        self.assertEqual(r.status_code, 302)
        lid = Lidmaatschap.objects.get(gebruiker__username='nieuwe_fl')
        self.assertEqual((lid.organisatie, lid.rol.code), (self.sl, 'freelancer'))
        # tweede keer: ongeldig
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 410)

    def test_bestaande_gebruiker_tweede_organisatie(self):
        from accounts.models import Lidmaatschap
        u = self.nodig_uit('magazijn', org=self.af)
        self.login('freelancer')
        self.assertContains(self.client.get(f'/uitnodiging/{u.token}/'), 'Uitnodiging aanvaarden')
        self.client.post(f'/uitnodiging/{u.token}/')
        lid = Lidmaatschap.objects.get(gebruiker__username='freelancer', organisatie=self.af)
        self.assertEqual(lid.rol.code, 'magazijn')
        # rol in S&L blijft freelancer, in AF magazijn
        self.assertEqual(Lidmaatschap.objects.get(gebruiker__username='freelancer', organisatie=self.sl).rol.code,
                         'freelancer')

    def test_ingetrokken_en_onbekend(self):
        u = self.nodig_uit()
        self.login('beheerder', self.sl)
        self.client.post(f'/gebruikers/uitnodigingen/{u.pk}/intrekken/')
        self.client.logout()
        self.assertEqual(self.client.get(f'/uitnodiging/{u.token}/').status_code, 410)
        self.assertEqual(self.client.get('/uitnodiging/bestaat-niet/').status_code, 404)

    def test_beheerder_kan_geen_eigenaar_uitnodigen(self):
        from accounts.models import Rol, Uitnodiging
        self.login('beheerder', self.sl)
        rol = Rol.objects.get(organisatie=self.sl, code='eigenaar')
        self.client.post('/gebruikers/uitnodigen/', {'naam': 'x', 'rol': rol.pk, 'geldig_dagen': 7})
        self.assertFalse(Uitnodiging.objects.exists())

    def test_freelancer_kan_niet_uitnodigen(self):
        self.login('freelancer', self.sl)
        self.assertEqual(self.client.get('/gebruikers/uitnodigen/').status_code, 403)


class BeveiligingTest(Basis):
    WW = 'Een-lang-testwachtwoord-1'

    def setUp(self):
        self.g = Gebruiker.objects.get(username='beheerder')
        self.g.set_password(self.WW)
        self.g.save()

    def aanmelden(self, ww=None, client=None):
        return (client or self.client).post('/inloggen/', {'username': 'beheerder', 'password': ww or self.WW})

    def zet_tweestap_aan(self):
        from accounts import beveiliging
        from accounts.models import TweeStap
        geheim = beveiliging.nieuw_geheim()
        TweeStap.objects.create(gebruiker=self.g, geheim=geheim)
        return geheim, beveiliging.nieuwe_herstelcodes(self.g)

    def test_totp_rfc6238(self):
        from accounts import beveiliging
        # testvector uit RFC 6238 (SHA1, sleutel "12345678901234567890"), laatste 6 cijfers
        geheim = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'
        self.assertEqual(beveiliging._code(geheim, 59 // 30), '287082')
        self.assertEqual(beveiliging._code(geheim, 1111111109 // 30), '081804')
        stap = beveiliging.controleer_code(geheim, '287 082', nu=59)
        self.assertEqual(stap, 1)
        self.assertIsNone(beveiliging.controleer_code(geheim, '287082', na_stap=1, nu=59))  # al gebruikt
        self.assertIsNone(beveiliging.controleer_code(geheim, '287082', nu=59 + 120))  # te oud

    def test_instellen_en_aanmelden_met_code(self):
        from accounts import beveiliging
        self.client.force_login(self.g)
        r = self.client.get('/profiel/beveiliging/tweestap/')
        self.assertContains(r, '<svg')
        geheim = self.client.session['tweestap_nieuw']
        self.client.post('/profiel/beveiliging/tweestap/', {'code': '000000' if beveiliging._code(
            geheim, beveiliging.huidige_stap()) != '000000' else '111111'})
        self.assertFalse(Gebruiker.objects.get(pk=self.g.pk).heeft_tweestap)
        r = self.client.post('/profiel/beveiliging/tweestap/',
                             {'code': beveiliging._code(geheim, beveiliging.huidige_stap())}, follow=True)
        self.assertTrue(Gebruiker.objects.get(pk=self.g.pk).heeft_tweestap)
        self.assertEqual(len(r.context['nieuwe_codes']), 10)
        self.client.logout()

        # wachtwoord alleen meldt niet aan
        r = self.aanmelden()
        self.assertRedirects(r, '/inloggen/verificatie/', fetch_redirect_response=False)
        self.assertEqual(self.client.get('/').status_code, 302)
        # dezelfde code als bij het instellen werkt niet opnieuw (replay)
        self.client.post('/inloggen/verificatie/', {'code': beveiliging._code(geheim, beveiliging.huidige_stap())})
        self.assertNotIn('_auth_user_id', self.client.session)
        # volgende code wel
        r = self.client.post('/inloggen/verificatie/',
                             {'code': beveiliging._code(geheim, beveiliging.huidige_stap() + 1)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.g.pk))

    def test_herstelcode_werkt_eenmalig(self):
        _, codes = self.zet_tweestap_aan()
        self.aanmelden()
        self.client.post('/inloggen/verificatie/', {'code': codes[0].lower()})
        self.assertIn('_auth_user_id', self.client.session)
        self.client.logout()
        self.aanmelden()
        self.client.post('/inloggen/verificatie/', {'code': codes[0]})
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_te_veel_foute_codes(self):
        self.zet_tweestap_aan()
        self.aanmelden()
        for _ in range(5):
            r = self.client.post('/inloggen/verificatie/', {'code': '12345-67890'})
        self.assertRedirects(r, '/inloggen/', fetch_redirect_response=False)
        self.assertNotIn('tweestap_wacht', self.client.session)

    def test_wachtwoord_raden_wordt_geblokkeerd(self):
        for _ in range(10):
            self.aanmelden('fout')
        r = self.aanmelden()  # zelfs het juiste wachtwoord werkt even niet meer
        self.assertContains(r, 'Te veel mislukte pogingen')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_django_admin_via_gewone_aanmelding(self):
        r = self.client.get('/django-admin/login/?next=/django-admin/')
        self.assertTrue(r['Location'].startswith('/inloggen/'))

    def test_sessies_bekijken_en_intrekken(self):
        from django.test import Client

        from accounts.models import Sessie
        andere = Client(HTTP_USER_AGENT='Mozilla/5.0 (iPhone) Safari/604.1')
        self.aanmelden(client=andere)
        self.aanmelden()
        self.assertEqual(Sessie.objects.filter(gebruiker=self.g).count(), 2)
        r = self.client.get('/profiel/beveiliging/')
        self.assertContains(r, 'dit toestel')
        self.assertContains(r, 'Safari op iPhone')
        self.client.post('/profiel/beveiliging/sessies/afmelden/')
        self.assertEqual(andere.get('/').status_code, 302)  # afgemeld
        self.assertEqual(self.client.get('/profiel/beveiliging/').status_code, 200)  # hier niet
        self.client.post('/profiel/beveiliging/sessies/afmelden/', {'ook_hier': '1'})
        self.assertEqual(self.client.get('/').status_code, 302)

    def test_beheerder_meldt_lid_overal_af(self):
        from django.test import Client

        from accounts.models import Lidmaatschap
        fl = Client()
        fl.force_login(Gebruiker.objects.get(username='freelancer'))
        self.login('eigenaar', self.sl)
        lid = Lidmaatschap.objects.get(gebruiker__username='freelancer', organisatie=self.sl)
        self.client.post(f'/gebruikers/{lid.pk}/afmelden/')
        self.assertEqual(fl.get('/').status_code, 302)
        # een freelancer kan dat niet bij anderen
        self.login('freelancer', self.sl)
        lid = Lidmaatschap.objects.get(gebruiker__username='beheerder', organisatie=self.sl)
        self.assertEqual(self.client.post(f'/gebruikers/{lid.pk}/afmelden/').status_code, 403)

    def test_organisatie_verplicht_tweestap(self):
        from instellingen.models import Instellingen
        inst = Instellingen.voor(self.sl)
        inst.tweestap_verplicht = True
        inst.save()
        self.login('beheerder', self.sl)
        r = self.client.get('/planning/')
        self.assertRedirects(r, '/profiel/beveiliging/tweestap/', fetch_redirect_response=False)
        self.zet_tweestap_aan()
        self.assertEqual(self.client.get('/planning/').status_code, 200)
        # uitschakelen mag niet zolang de organisatie het vraagt
        self.client.post('/profiel/beveiliging/tweestap/uit/', {'uit-wachtwoord': self.WW, 'uit-code': 'x'})
        self.assertTrue(Gebruiker.objects.get(pk=self.g.pk).heeft_tweestap)

    def test_uitschakelen_vraagt_wachtwoord_en_code(self):
        _, codes = self.zet_tweestap_aan()
        self.client.force_login(self.g)
        self.client.post('/profiel/beveiliging/tweestap/uit/', {'uit-wachtwoord': 'fout', 'uit-code': codes[0]})
        self.assertTrue(Gebruiker.objects.get(pk=self.g.pk).heeft_tweestap)
        self.client.post('/profiel/beveiliging/tweestap/uit/', {'uit-wachtwoord': self.WW, 'uit-code': codes[1]})
        self.assertFalse(Gebruiker.objects.get(pk=self.g.pk).heeft_tweestap)

    def test_wachtwoord_wijzigen_meldt_andere_toestellen_af(self):
        from django.test import Client
        andere = Client()
        self.aanmelden(client=andere)
        self.aanmelden()
        self.client.post('/profiel/', {'wachtwoord': '1', 'w-old_password': self.WW,
                                       'w-new_password1': 'Nog-een-ander-wachtwoord-9',
                                       'w-new_password2': 'Nog-een-ander-wachtwoord-9'})
        self.assertEqual(andere.get('/').status_code, 302)
        self.assertEqual(self.client.get('/profiel/').status_code, 200)


class KistTest(Basis):
    def setUp(self):
        from django.db.models import F

        from inventaris.models import Kist
        # het demo-materiaal dat nog buiten staat eerst terugboeken
        BonRegel.objects.filter(bon__organisatie=self.sl).update(aantal_retour=F('aantal'))
        Uitleverbon.objects.filter(organisatie=self.sl).exclude(status='concept').update(status='retour')
        Toestel.objects.filter(organisatie=self.sl, status='uitgegeven').update(status='beschikbaar')
        self.login('magazijn', self.sl)
        self.mh = Artikel.objects.get(organisatie=self.sl, naam__startswith='Moving head')
        self.top = Artikel.objects.get(organisatie=self.sl, naam__startswith='Topspeaker')
        self.xlr = Artikel.objects.get(organisatie=self.sl, naam__startswith='XLR')
        self.client.post('/inventaris/kisten/nieuw/', {'naam': 'MH-kist 1', 'actief': 'on'})
        self.k1 = Kist.objects.get(organisatie=self.sl, naam='MH-kist 1')
        self.client.post(f'/inventaris/kisten/{self.k1.pk}/', {'artikel': self.mh.pk, 'aantal': 4})

    def test_kist_vullen_en_kopie(self):
        from inventaris.models import Kist
        self.assertEqual(self.k1.inhoud_per_artikel(), {self.mh: 4})
        self.client.post(f'/inventaris/kisten/{self.k1.pk}/kopie/')
        k2 = Kist.objects.get(organisatie=self.sl, naam='MH-kist 2')
        self.assertEqual(k2.inhoud_per_artikel(), {self.mh: 4})
        # er zitten er maar 2 in: aantal aanpassen
        i = self.k1.inhoud.get()
        self.client.post(f'/inventaris/kisten/{self.k1.pk}/', {'wijzig': i.pk, 'aantal': 2})
        self.assertEqual(self.k1.inhoud_per_artikel(), {self.mh: 2})
        self.assertContains(self.client.get(f'/inventaris/kisten/blad/?k={self.k1.pk}'), '2×')
        # scannen van de kistcode opent de kist
        self.assertRedirects(self.client.get(f'/scan/{self.k1.code}/'), self.k1.get_absolute_url())

    def test_voorstel_kisten_van_vier(self):
        from inventaris.kisten import voorstel
        self.client.post(f'/inventaris/kisten/{self.k1.pk}/kopie/')
        gekozen, rest = voorstel(self.sl, {self.mh: 8})
        self.assertEqual(len(gekozen), 2)
        self.assertEqual(rest, {})
        gekozen, rest = voorstel(self.sl, {self.mh: 6})  # nooit meer meegeven dan nodig
        self.assertEqual(len(gekozen), 1)
        self.assertEqual(rest, {self.mh: 2})

    def test_kisten_op_bon_laden_en_retour(self):
        from inventaris.kisten import bezet
        from inventaris.models import Kist
        from magazijn.models import BonKist
        o = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')
        # speakerkist voor 2 topspeakers (serienummers) en een kabelkist met 4 XLR (op aantal)
        self.client.post('/inventaris/kisten/nieuw/', {'naam': 'Speakerkist', 'actief': 'on'})
        sk = Kist.objects.get(organisatie=self.sl, naam='Speakerkist')
        self.client.post(f'/inventaris/kisten/{sk.pk}/', {'artikel': self.top.pk, 'aantal': 2})
        self.client.post('/inventaris/kisten/nieuw/', {'naam': 'Kabelkist', 'actief': 'on', 'rfid_tag': 'E200-KK'})
        kk = Kist.objects.get(organisatie=self.sl, naam='Kabelkist')
        self.client.post(f'/inventaris/kisten/{kk.pk}/', {'artikel': self.xlr.pk, 'aantal': 4})

        self.client.post(f'/magazijn/bonnen/nieuw/{o.pk}/', {
            'omschrijving': 'Ophaling',
            'datum_uit': timezone.localtime().strftime('%Y-%m-%dT%H:%M'),
            'verwacht_retour': timezone.localtime(o.afbraak_einde).strftime('%Y-%m-%dT%H:%M')})
        bon = Uitleverbon.objects.get(opdracht=o)
        r = self.client.get(bon.get_absolute_url())
        voorgesteld = {v['kist'] for v in r.context['kist_voorstel']}
        self.assertEqual(voorgesteld, {sk, kk})  # MH-kist niet: geen moving heads nodig
        self.client.post(f'/magazijn/bonnen/{bon.pk}/kisten/', {'kist': [sk.pk]})
        # de speakerkist brengt geen serienummers mee: die worden gescand
        self.assertTrue(BonKist.objects.filter(bon=bon, kist=sk).exists())
        self.assertFalse(bon.regels.filter(kist=sk).exists())
        r = self.client.get(bon.get_absolute_url())
        self.assertEqual([(x['verwacht'], x['gescand']) for x in r.context['kist_verwachting']], [(2, 0)])
        self.assertNotIn(sk, {v['kist'] for v in r.context['kist_voorstel']})
        # RFID-poort: kabelkist-tag en twee willekeurige topspeakers in één keer
        t1, t2 = self.top.toestellen.filter(status='beschikbaar')[:2]
        self.client.post(f'/magazijn/bonnen/{bon.pk}/scan/', {'codes': f'E200-KK\n{t1.code}\n{t2.serienummer or t2.code}'})
        self.assertTrue(BonKist.objects.get(bon=bon, kist=kk).geladen)
        self.assertEqual(sum(r.aantal for r in bon.regels.filter(artikel=self.xlr, kist=kk)), 4)
        self.assertEqual(set(bon.regels.filter(toestel__isnull=False).values_list('toestel', flat=True)), {t1.pk, t2.pk})
        self.client.post(f'/magazijn/bonnen/{bon.pk}/scan/', {'code': sk.code})
        self.assertTrue(BonKist.objects.get(bon=bon, kist=sk).geladen)
        self.assertIn(sk.pk, bezet(self.sl))  # een kist kan niet op twee bonnen tegelijk

        self.client.post(f'/magazijn/bonnen/{bon.pk}/uitgeven/')
        bon.refresh_from_db()
        self.assertEqual(bon.status, 'uitgegeven')
        self.assertContains(self.client.get(f'/magazijn/bonnen/{bon.pk}/'), 'buiten')
        self.assertEqual(self.client.get(f'/magazijn/bonnen/{bon.pk}/pdf/').status_code, 200)
        # retour: de kabelkist en één topspeaker komen binnen; de andere ontbreekt
        self.client.post('/magazijn/retour/', {'codes': f'{kk.code}\n{t1.code}', 'opdracht': o.pk})
        self.assertFalse(any(r.buiten for r in bon.regels.filter(kist=kk)))
        self.assertIsNotNone(BonKist.objects.get(bon=bon, kist=kk).terug_op)
        t1.refresh_from_db()
        self.assertEqual(t1.status, 'beschikbaar')
        nog = self.client.get(f'/magazijn/retour/?opdracht={o.pk}').context['nog_buiten']
        self.assertEqual([r.toestel_id for r in nog], [t2.pk])
        # alles terug: ook de speakerkist staat dan als terug
        self.client.post('/magazijn/retour/', {'code': t2.code, 'opdracht': o.pk})
        bon.refresh_from_db()
        self.assertEqual(bon.status, 'retour')
        self.assertFalse(bezet(self.sl))

    def test_kistenhint_op_opdracht(self):
        from planning.models import Reservering
        self.client.post(f'/inventaris/kisten/{self.k1.pk}/kopie/')
        o = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')
        Reservering.objects.create(opdracht=o, artikel=self.mh, aantal=8)
        self.login('eigenaar', self.sl)
        r = self.client.get(o.get_absolute_url())
        x = next(x for x in r.context['materiaal'] if x['artikel'] == self.mh)
        self.assertEqual(len(x['kisten']), 2)
        self.assertContains(r, '2 kisten')


class OnlineTekenenTest(Basis):
    HANDTEKENING = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='

    def setUp(self):
        self.login('eigenaar', self.sl)
        self.o = Offerte.objects.filter(organisatie=self.sl, status__in=['concept', 'verzonden']).first()
        self.o.geldig_tot = timezone.localdate() + timedelta(days=10)
        self.o.save()
        self.client.post(f'/offertes/{self.o.pk}/link/', {'actie': 'maak'})
        self.o.refresh_from_db()
        self.url = f'/offerte/{self.o.teken_token}/'

    def teken(self, client=None, **extra):
        data = {'actie': 'tekenen', 'versie': self.o.versie(), 'naam': 'Jan Klant', 'email': 'jan@example.com',
                'akkoord': 'on', 'handtekening': self.HANDTEKENING, **extra}
        return (client or self.client).post(self.url, data)

    def test_link_en_tekenen_zonder_account(self):
        from django.test import Client
        self.assertEqual(self.o.status, 'verzonden')
        anoniem = Client()
        r = anoniem.get(self.url)
        self.assertContains(r, self.o.nummer)
        self.assertContains(r, 'Offerte ondertekenen')
        self.o.refresh_from_db()
        self.assertIsNotNone(self.o.bekeken_op)
        self.teken(anoniem)
        self.o.refresh_from_db()
        self.assertEqual(self.o.status, 'aanvaard')
        self.assertEqual(self.o.getekend_naam, 'Jan Klant')
        self.assertTrue(bytes(self.o.getekend_pdf).startswith(b'%PDF'))
        self.assertContains(anoniem.get(self.url), 'Ondertekend')
        self.assertEqual(anoniem.get(f'{self.url}pdf/')['Content-Type'], 'application/pdf')
        # medewerkers zien het en kunnen niet meer wijzigen
        self.assertContains(self.client.get(f'/offertes/{self.o.pk}/'), 'Jan Klant')
        self.assertEqual(self.client.get(f'/offertes/{self.o.pk}/getekend.pdf').status_code, 200)
        self.assertRedirects(self.client.get(f'/offertes/{self.o.pk}/wijzig/'), f'/offertes/{self.o.pk}/',
                             fetch_redirect_response=False)
        # tweede keer tekenen verandert niets
        self.teken(anoniem, naam='Iemand anders')
        self.o.refresh_from_db()
        self.assertEqual(self.o.getekend_naam, 'Jan Klant')

    def test_gewijzigde_offerte_niet_ongezien_tekenen(self):
        oude = self.o.versie()
        r = self.o.regels.first()
        r.aantal += 1
        r.save()
        self.client.post(self.url, {'actie': 'tekenen', 'versie': oude, 'naam': 'Jan', 'akkoord': 'on',
                                    'handtekening': self.HANDTEKENING})
        self.o.refresh_from_db()
        self.assertFalse(self.o.is_getekend)

    def test_vereisten_en_weigeren(self):
        self.teken(akkoord='')
        self.teken(handtekening='')
        self.o.refresh_from_db()
        self.assertFalse(self.o.is_getekend)
        self.client.post(self.url, {'actie': 'weigeren', 'versie': self.o.versie(), 'reden': 'Te duur'})
        self.o.refresh_from_db()
        self.assertEqual((self.o.status, self.o.klant_reactie), ('geweigerd', 'Te duur'))

    def test_verlopen_ingetrokken_en_onbekend(self):
        self.o.geldig_tot = timezone.localdate() - timedelta(days=1)
        self.o.save()
        self.assertContains(self.client.get(self.url), 'kan niet meer online ondertekend')
        self.teken()
        self.o.refresh_from_db()
        self.assertFalse(self.o.is_getekend)
        self.client.post(f'/offertes/{self.o.pk}/link/', {'actie': 'intrekken'})
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get('/offerte/bestaat-niet/').status_code, 404)

    def test_dupliceren_neemt_handtekening_niet_over(self):
        self.teken()
        self.client.post(f'/offertes/{self.o.pk}/dupliceer/')
        kopie = Offerte.objects.filter(organisatie=self.sl).order_by('-pk').first()
        self.assertNotEqual(kopie.pk, self.o.pk)
        self.assertIsNone(kopie.teken_token)
        self.assertFalse(kopie.is_getekend)

    def test_andere_organisatie_kan_link_niet_maken(self):
        self.login('eigenaar', self.af)
        self.assertEqual(self.client.post(f'/offertes/{self.o.pk}/link/', {'actie': 'maak'}).status_code, 404)


class KistBladEnPdfTest(Basis):
    def test_a4_blad_en_pdf_kleuren(self):
        from inventaris.models import Kist
        from instellingen.models import Instellingen
        self.login('eigenaar', self.sl)
        k = Kist.objects.create(organisatie=self.sl, naam='Kabelkist A')
        self.client.post(f'/inventaris/kisten/{k.pk}/', {
            'artikel': Artikel.objects.get(organisatie=self.sl, naam__startswith='XLR').pk, 'aantal': 20})
        r = self.client.get(f'/inventaris/kisten/blad/?k={k.pk}&richting=staand')
        self.assertContains(r, 'Kabelkist A')
        self.assertContains(r, k.code)
        self.assertContains(r, '<svg')
        self.assertContains(r, 'portrait')
        inst = Instellingen.voor(self.sl)
        inst.accentkleur = '#ff8800'
        inst.save()
        from django.template.loader import render_to_string
        o = Offerte.objects.filter(organisatie=self.sl).first()
        html = render_to_string('offertes/pdf.html', {'o': o, 'groepen': {}, 't': o.totalen(), 'org': self.sl,
                                                      'inst': inst})
        self.assertIn(inst.accent_donker, html)
        self.assertIn('S&amp;L Productions', html)
        self.assertEqual(self.client.get(f'/offertes/{o.pk}/pdf/').status_code, 200)


class SjabloonTest(Basis):
    def setUp(self):
        from personeel.models import Functie
        from planning.models import Sjabloon
        self.login('eigenaar', self.sl)
        self.xlr = Artikel.objects.get(organisatie=self.sl, naam__startswith='XLR')
        self.functie = Functie.objects.filter(organisatie=self.sl).first()
        self.client.post('/planning/sjablonen/nieuw/', {'naam': 'Klein feest', 'actief': 'on'})
        self.s = Sjabloon.objects.get(organisatie=self.sl, naam='Klein feest')
        self.client.post(f'/planning/sjablonen/{self.s.pk}/', {'artikel': self.xlr.pk, 'aantal': 4})
        self.client.post(f'/planning/sjablonen/{self.s.pk}/', {'functie': self.functie.pk, 'aantal': 2})

    def test_sjabloon_toepassen(self):
        self.assertEqual(self.s.samenvatting, f'4 × {self.xlr}, 2 × {self.functie}')
        o = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')
        voor = sum(r.aantal for r in o.reserveringen.filter(artikel=self.xlr))
        n_crew = o.toewijzingen.count()
        self.client.post(f'/planning/opdrachten/{o.pk}/sjabloon/', {'sjabloon': self.s.pk})
        self.assertEqual(sum(r.aantal for r in o.reserveringen.filter(artikel=self.xlr)), voor + 4)
        self.assertEqual(o.toewijzingen.filter(medewerker__isnull=True, functie=self.functie).count() - 0,
                         o.toewijzingen.count() - n_crew)
        self.assertEqual(o.toewijzingen.count() - n_crew, 2)

    def test_nieuwe_opdracht_met_sjabloon_en_bewaren_als_sjabloon(self):
        from planning.models import Sjabloon
        klant = Klant.objects.filter(organisatie=self.sl).first()
        start = timezone.localtime() + timedelta(days=200)
        r = self.client.post('/planning/opdrachten/nieuw/', {
            'titel': 'Feest met sjabloon', 'klant': klant.pk, 'type': 'crew', 'status': 'optie',
            'opbouw_start': start.strftime('%Y-%m-%dT%H:%M'),
            'afbraak_einde': (start + timedelta(hours=10)).strftime('%Y-%m-%dT%H:%M'),
            'facturatie': 'te_factureren', 'sjabloon': self.s.pk})
        o = Opdracht.objects.get(titel='Feest met sjabloon')
        self.assertRedirects(r, o.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(o.reserveringen.get(artikel=self.xlr).aantal, 4)
        self.assertEqual(o.toewijzingen.count(), 2)
        self.client.post(f'/planning/opdrachten/{o.pk}/als-sjabloon/', {'naam': 'Kopie'})
        kopie = Sjabloon.objects.get(organisatie=self.sl, naam='Kopie')
        self.assertEqual(kopie.samenvatting, self.s.samenvatting)
        self.assertEqual(self.client.get('/planning/sjablonen/').status_code, 200)
        self.assertEqual(self.client.get(o.get_absolute_url()).status_code, 200)


class MeldingTest(Basis):
    def setUp(self):
        from django.test import override_settings
        from personeel.models import Medewerker
        self.instelling = override_settings(EMAIL_HOST='smtp.test', DAGOVERZICHT_AUTOMATISCH=False)
        self.instelling.enable()
        self.addCleanup(self.instelling.disable)
        self.login('eigenaar', self.sl)
        self.o = Opdracht.objects.get(titel='Verhuur verjaardagsfeest')
        self.o.status = 'optie'
        self.o.save()
        self.tom = Medewerker.objects.get(organisatie=self.sl, voornaam='Tom')
        self.tom.email = 'tom@example.com'
        self.tom.save()
        self.nina = Medewerker.objects.get(organisatie=self.sl, voornaam='Nina')
        self.nina.email = 'nina@example.com'
        self.nina.save()

    def crew(self, medewerker, pk=None, **extra):
        url = f'/planning/opdrachten/{self.o.pk}/crew/{pk}/' if pk else f'/planning/opdrachten/{self.o.pk}/crew/nieuw/'
        data = {'medewerker': medewerker.pk, 'start': timezone.localtime(self.o.opbouw_start).strftime('%Y-%m-%dT%H:%M'),
                'einde': timezone.localtime(self.o.afbraak_einde).strftime('%Y-%m-%dT%H:%M'),
                'negeer_conflict': 'on', **extra}
        return self.client.post(url, data)

    def test_crew_inplannen_wisselen_en_status(self):
        from django.core import mail
        from planning.models import CrewToewijzing
        self.crew(self.tom)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Ingepland', mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ['tom@example.com'])
        self.assertIn('OPTIE', mail.outbox[0].body)
        t = CrewToewijzing.objects.get(opdracht=self.o, medewerker=self.tom)
        mail.outbox.clear()
        self.crew(self.nina, pk=t.pk)  # Tom wordt vervangen door Nina
        onderwerpen = sorted(m.subject.split(':')[0] for m in mail.outbox)
        self.assertEqual(onderwerpen, ['Ingepland', 'Niet meer ingepland'])
        mail.outbox.clear()
        self.client.post(f'/planning/opdrachten/{self.o.pk}/status/', {'status': 'bevestigd'})
        self.assertEqual([m.to for m in mail.outbox if m.subject.startswith('Bevestigd')], [['nina@example.com']])
        mail.outbox.clear()
        self.client.post(f'/planning/crew/{t.pk}/verwijder/')
        self.assertTrue(mail.outbox[0].subject.startswith('Niet meer ingepland'))

    def test_uitgeschakeld(self):
        from django.core import mail
        from instellingen.models import Instellingen
        inst = Instellingen.voor(self.sl)
        inst.mail_crew = False
        inst.save()
        self.crew(self.tom)
        self.assertEqual(len(mail.outbox), 0)

    def test_dagoverzicht(self):
        from django.core import mail
        from core.meldingen import _claim_vandaag, dagoverzicht, ontvangers_dagoverzicht
        from instellingen.models import Instellingen
        eigenaar = Gebruiker.objects.get(username='eigenaar')
        eigenaar.email = 'baas@example.com'
        eigenaar.save()
        self.assertIn('baas@example.com', ontvangers_dagoverzicht(self.sl))
        self.assertTrue(dagoverzicht(self.sl, 'https://rental.test'))
        self.assertIn('AANDACHTSPUNTEN', mail.outbox[0].body)
        self.assertIn('https://rental.test/', mail.outbox[0].body)
        inst = Instellingen.voor(self.sl)
        self.assertTrue(_claim_vandaag(inst))
        self.assertFalse(_claim_vandaag(inst))  # maar één keer per dag
        inst.dagoverzicht_aan = 'a@example.com, b@example.com'
        inst.save()
        self.assertEqual(ontvangers_dagoverzicht(self.sl, inst), ['a@example.com', 'b@example.com'])

    def test_getekende_offerte_naar_klant(self):
        from django.core import mail
        from django.test import Client
        o = Offerte.objects.filter(organisatie=self.sl, status__in=['concept', 'verzonden']).first()
        o.geldig_tot = timezone.localdate() + timedelta(days=10)
        o.save()
        self.client.post(f'/offertes/{o.pk}/link/', {'actie': 'maak'})
        o.refresh_from_db()
        mail.outbox.clear()
        Client().post(f'/offerte/{o.teken_token}/', {
            'actie': 'tekenen', 'versie': o.versie(), 'naam': 'Jan Klant', 'email': 'jan@example.com', 'akkoord': 'on',
            'handtekening': OnlineTekenenTest.HANDTEKENING})
        kopie = [m for m in mail.outbox if m.to == ['jan@example.com']]
        self.assertEqual(len(kopie), 1)
        self.assertEqual(kopie[0].attachments[0][2], 'application/pdf')


class AgendaTest(Basis):
    def test_eigen_agenda_van_freelancer(self):
        from personeel.models import Medewerker
        self.login('freelancer', self.sl)
        self.client.post('/planning/agenda-link/', {'doel': 'mijn', 'actie': 'maak'})
        m = Medewerker.objects.get(organisatie=self.sl, gebruiker__username='freelancer')
        self.assertTrue(m.agenda_token)
        r = self.client.get(f'/agenda/{m.agenda_token}.ics')
        self.assertEqual(r['Content-Type'], 'text/calendar; charset=utf-8')
        inhoud = r.content.decode()
        self.assertTrue(inhoud.startswith('BEGIN:VCALENDAR'))
        t = m.toewijzingen.exclude(opdracht__status='geannuleerd').first()
        if t:
            self.assertIn(f'UID:crew-{t.pk}@', inhoud)
        self.assertTrue(all(len(regel.encode()) <= 75 for regel in inhoud.split('\r\n')))
        # een freelancer mag geen link voor alle opdrachten van een ander maken
        andere = Medewerker.objects.filter(organisatie=self.sl).exclude(pk=m.pk).first()
        self.assertEqual(self.client.post('/planning/agenda-link/', {'doel': 'medewerker', 'pk': andere.pk}).status_code,
                         403)
        oud = m.agenda_token
        self.client.post('/planning/agenda-link/', {'doel': 'mijn', 'actie': 'intrekken'})
        self.assertEqual(self.client.get(f'/agenda/{oud}.ics').status_code, 404)

    def test_volledige_planning(self):
        from accounts.models import Lidmaatschap
        self.login('eigenaar', self.sl)
        self.client.post('/planning/agenda-link/', {'doel': 'alles', 'actie': 'maak'})
        lid = Lidmaatschap.objects.get(organisatie=self.sl, gebruiker__username='eigenaar')
        inhoud = self.client.get(f'/agenda/{lid.agenda_token}.ics').content.decode()
        o = Opdracht.objects.get(titel='Brouwerijfeesten 2026')
        self.assertIn(f'UID:opdracht-{o.pk}@', inhoud)
        self.assertContains(self.client.get('/planning/'), lid.agenda_token)
        self.assertEqual(self.client.get('/agenda/onbestaande-sleutel-123456789.ics').status_code, 404)


class FinancieelTest(Basis):
    def test_overzicht_en_rechten(self):
        from planning.financieel import overzicht
        from planning.models import CrewToewijzing, ExtraKost
        o = Opdracht.objects.get(titel='Brouwerijfeesten 2026')
        o.reserveringen.all().delete()
        o.toewijzingen.all().delete()
        a = Artikel.objects.filter(organisatie=self.sl, soort='serie').first() or \
            Artikel.objects.filter(organisatie=self.sl).exclude(soort='verbruik').first()
        a.huurprijs_dag = Decimal('10')
        a.save()
        Reservering.objects.create(opdracht=o, artikel=a, aantal=3, aantal_extern=1, inhuur_kost=Decimal('40'))
        CrewToewijzing.objects.create(opdracht=o, start=o.opbouw_start, einde=o.opbouw_start + timedelta(hours=8),
                                      dagprijs=Decimal('200'))
        ExtraKost.objects.create(opdracht=o, omschrijving='Hotel', bedrag=Decimal('90'))
        o.vraagprijs = Decimal('1000')
        o.save()
        f = overzicht(o)
        self.assertEqual(f['kosten'], Decimal('330'))
        self.assertEqual(f['marge'], Decimal('670'))
        self.assertEqual(f['marge_pct'], 67)
        self.assertEqual(f['prijslijst'], Decimal('10') * 3 * o.dagen + Decimal('90'))
        self.assertEqual(f['open_posities'], 1)

        self.login('eigenaar', self.sl)
        r = self.client.get(reverse('planning:opdracht_detail', args=[o.pk]))
        self.assertContains(r, 'Vraagprijs &amp; kosten')
        self.client.post(reverse('planning:vraagprijs', args=[o.pk]), {'vraagprijs': '1.250,50'})
        o.refresh_from_db()
        self.assertEqual(o.vraagprijs, Decimal('1250.50'))
        # freelancer ziet geen bedragen en kan ze niet aanpassen
        self.login('freelancer', self.sl)
        r = self.client.get(reverse('planning:opdracht_detail', args=[o.pk]))
        if r.status_code == 200:
            self.assertNotContains(r, 'Vraagprijs &amp; kosten')
        self.assertIn(self.client.post(reverse('planning:extra_kost_nieuw', args=[o.pk]),
                                       {'omschrijving': 'x', 'bedrag': '1'}).status_code, (403, 404))


class BestandTest(Basis):
    def setUp(self):
        import tempfile
        from django.test import override_settings
        self.tmp = tempfile.TemporaryDirectory()
        self.instelling = override_settings(DATA_DIR=__import__('pathlib').Path(self.tmp.name))
        self.instelling.enable()

    def tearDown(self):
        self.instelling.disable()
        self.tmp.cleanup()

    def test_uploaden_openen_en_crewzicht(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from planning.models import Bestand
        from personeel.models import Medewerker
        fien = Medewerker.objects.get(organisatie=self.sl, gebruiker__username='freelancer')
        o = Opdracht.objects.filter(organisatie=self.sl, toewijzingen__medewerker=fien).first()
        self.login('eigenaar', self.sl)
        self.client.post(reverse('planning:bestand_nieuw', args=[o.pk]), {
            'bestand': SimpleUploadedFile('parkeerkaart.pdf', b'%PDF-1.4 test', 'application/pdf'),
            'soort': 'parkeerkaart', 'omschrijving': 'Laadkade', 'voor_crew': 'on'})
        self.client.post(reverse('planning:bestand_nieuw', args=[o.pk]), {
            'bestand': SimpleUploadedFile('show.esf3d', b'geheim', 'application/octet-stream'),
            'soort': 'show_licht'})
        kaart = Bestand.objects.get(naam='parkeerkaart.pdf')
        show = Bestand.objects.get(naam='show.esf3d')
        self.assertTrue(kaart.voor_crew)
        self.assertFalse(show.voor_crew)
        r = self.client.get(reverse('planning:bestand_open', args=[kaart.pk]))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertEqual(b''.join(r.streaming_content), b'%PDF-1.4 test')
        r = self.client.get(reverse('planning:bestand_open', args=[show.pk]))
        self.assertIn('attachment', r['Content-Disposition'])
        r.close()
        # buiten MEDIA_ROOT, dus niet publiek bereikbaar
        self.assertNotIn('media', kaart.bestand.path)

        self.login('freelancer', self.sl)
        r = self.client.get(reverse('planning:bestand_open', args=[kaart.pk]))
        self.assertEqual(r.status_code, 200)
        r.close()
        self.assertEqual(self.client.get(reverse('planning:bestand_open', args=[show.pk])).status_code, 404)
        detail = self.client.get(reverse('planning:opdracht_detail', args=[o.pk]))
        self.assertContains(detail, 'Laadkade')
        self.assertNotContains(detail, 'show.esf3d')

        # andere organisatie kan er niet aan
        self.login('eigenaar', self.af)
        self.assertEqual(self.client.get(reverse('planning:bestand_open', args=[kaart.pk])).status_code, 404)

        self.login('eigenaar', self.sl)
        pad = kaart.bestand.path
        self.client.post(reverse('planning:bestand_verwijder', args=[kaart.pk]))
        self.assertFalse(Bestand.objects.filter(pk=kaart.pk).exists())
        self.assertFalse(__import__('os').path.exists(pad))


@override_settings(OPKUIS_AUTOMATISCH=False)
class OpslagTest(BestandTest):
    def _upload(self, o, naam, inhoud):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return self.client.post(reverse('planning:bestand_nieuw', args=[o.pk]), {
            'bestand': SimpleUploadedFile(naam, inhoud), 'soort': 'info', 'voor_crew': 'on'})

    def test_uploaden_openen_en_crewzicht(self):
        pass  # al getest in BestandTest

    def test_quotum_en_opkuisen(self):
        import os
        from instellingen.models import Instellingen
        from planning.models import Bestand
        from planning.opslag import automatisch_opkuisen
        self.login('eigenaar', self.sl)
        inst = Instellingen.voor(self.sl)
        inst.bestanden_quotum_mb = 1
        inst.save()
        actief = Opdracht.objects.filter(organisatie=self.sl).first()
        self._upload(actief, 'groot.bin', b'x' * 900_000)
        self._upload(actief, 'te_veel.bin', b'x' * 200_000)
        self.assertTrue(Bestand.objects.filter(naam='groot.bin').exists())
        self.assertFalse(Bestand.objects.filter(naam='te_veel.bin').exists())

        oud = Opdracht.objects.filter(organisatie=self.sl).exclude(pk=actief.pk).first()
        oud.status = 'afgerond'
        oud.opbouw_start = timezone.now() - timedelta(days=500)
        oud.afbraak_einde = timezone.now() - timedelta(days=499)
        oud.save()
        inst.bestanden_quotum_mb = 0
        inst.save()
        self._upload(oud, 'oud.pdf', b'oud')
        r = self.client.get('/instellingen/?tab=opslag&maanden=12')
        self.assertContains(r, oud.nummer)
        self.assertNotContains(r, f'value="{actief.pk}" checked')

        # automatisch: lopende opdrachten blijven ongemoeid
        inst.bestanden_bewaren_maanden = 12
        inst.save()
        pad = Bestand.objects.get(naam='oud.pdf').bestand.path
        self.assertEqual(automatisch_opkuisen(self.sl)[0], 1)
        self.assertFalse(os.path.exists(pad))
        self.assertTrue(Bestand.objects.filter(naam='groot.bin').exists())

        # manueel via de opslagpagina, maar een actieve opdracht kan zo niet leeggemaakt worden
        self.client.post(reverse('instellingen:opslag_opkuisen'), {'maanden': '0', 'opdrachten': [actief.pk]})
        self.assertTrue(Bestand.objects.filter(naam='groot.bin').exists())
        b = Bestand.objects.get(naam='groot.bin')
        self.client.post(reverse('instellingen:opslag_opkuisen'), {'bestanden': [b.pk]})
        self.assertFalse(Bestand.objects.filter(pk=b.pk).exists())
