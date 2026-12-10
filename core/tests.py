from datetime import timedelta
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase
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
        self.assertEqual(Categorie.objects.filter(organisatie=org).count(), 6)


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
        from accounts.models import Lidmaatschap
        g = Gebruiker.objects.create_user('eigenaar2', password='x')
        Lidmaatschap.objects.create(gebruiker=g, organisatie=self.sl, rol='eigenaar')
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
                'crew_bevestiging_dagen': 5, 'vertrek_dagen': 3, 'uitlever_dagen': 21}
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
