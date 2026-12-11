// S&L Rental Manager – algemene scripts

// Doorzoekbare keuzelijsten (Tom Select): elke lange lijst wordt een veld waarin je typt om te filteren.
// Zoekt in de naam en in extra zoektekst per optie (code, merk, model, categorie: zie core/widgets.py).
window.SLZoek = {
  drempel: 10,
  init(root = document) {
    if (!window.TomSelect) return;  // geen internet: gewone keuzelijst blijft werken
    root.querySelectorAll('select:not([multiple])').forEach(sel => {
      if (sel.tomselect || sel.dataset.zoek === 'nee' || sel.closest('template')) return;
      if (sel.dataset.zoek !== 'ja' && sel.options.length <= this.drempel) return;
      new TomSelect(sel, {
        maxOptions: 500,
        allowEmptyOption: false,
        placeholder: 'Typ om te zoeken…',
        searchField: ['text', 'zoek'],
        lockOptgroupOrder: true,
        dropdownParent: 'body',
        selectOnTab: true,
        plugins: sel.required ? [] : ['clear_button'],
        render: {no_results: () => '<div class="no-results">Niets gevonden</div>'},
      });
    });
  },
  ververs(sel) { if (sel && sel.tomselect) sel.tomselect.sync(); },
  toon(sel, zichtbaar) { if (sel) (sel.tomselect ? sel.tomselect.wrapper : sel).classList.toggle('d-none', !zichtbaar); },
  focus(sel) { if (sel) (sel.tomselect ? sel.tomselect : sel).focus(); },
};

(function () {
  // mobiele zijbalk
  const sb = document.querySelector('.sl-sidebar');
  const ov = document.querySelector('.sl-overlay');
  document.querySelectorAll('[data-sl-menu]').forEach(b => b.addEventListener('click', () => {
    sb.classList.toggle('open'); ov.classList.toggle('open');
  }));
  if (ov) ov.addEventListener('click', () => { sb.classList.remove('open'); ov.classList.remove('open'); });

  // klikbare tabelrijen
  document.querySelectorAll('tr[data-href]').forEach(tr => {
    tr.classList.add('table-rij-link');
    tr.addEventListener('click', e => {
      if (e.target.closest('a, button, input, select, form, label')) return;
      window.location = tr.dataset.href;
    });
  });

  // bevestiging voor gevaarlijke acties
  document.querySelectorAll('[data-bevestig]').forEach(el => {
    el.addEventListener(el.tagName === 'FORM' ? 'submit' : 'click',
      e => { if (!confirm(el.dataset.bevestig)) e.preventDefault(); });
  });

  // artikelformulier: velden tonen/verbergen volgens de soort (serie / aantal / verbruik)
  const soort = document.getElementById('id_soort');
  if (soort) {
    const velden = [...document.querySelectorAll('[data-soort]')];
    const toon = () => velden.forEach(v => {
      const kolom = v.closest('[class*="col-"]');
      if (kolom) kolom.classList.toggle('d-none', !v.dataset.soort.split(' ').includes(soort.value));
    });
    soort.addEventListener('change', toon);
    toon();
  }

  // crew: toon de standaard dagprijs (fiche medewerker of functie) als placeholder
  const dagprijs = document.querySelector('#id_dagprijs[data-standaard]');
  if (dagprijs) {
    const std = JSON.parse(dagprijs.dataset.standaard);
    const med = document.getElementById('id_medewerker'), fun = document.getElementById('id_functie');
    const euro = v => '€ ' + Number(v).toLocaleString('nl-BE', {minimumFractionDigits: 2});
    const zet = () => {
      const m = med && std.m[med.value], f = fun && std.f[fun.value];
      dagprijs.placeholder = m ? `Standaard ${euro(m)} (fiche medewerker)` : f ? `Standaard ${euro(f)} (kostprijs functie)` : 'Geen standaardprijs gekend';
    };
    [med, fun].forEach(el => el && el.addEventListener('change', zet));
    zet();
  }

  // contactpersonen herladen wanneer klant wijzigt (opdracht/offerte)
  const klant = document.getElementById('id_klant');
  const cp = document.getElementById('id_contactpersoon');
  if (klant && cp) {
    klant.addEventListener('change', async () => {
      cp.innerHTML = '<option value="">---------</option>';
      if (!klant.value) { SLZoek.ververs(cp); return; }
      const r = await fetch(`/klanten/${klant.value}/info.json`);
      if (!r.ok) return;
      const d = await r.json();
      d.contactpersonen.forEach(c => cp.add(new Option(c.naam, c.id)));
      if (d.contactpersonen.length === 1) cp.value = d.contactpersonen[0].id;
      SLZoek.ververs(cp);
      const k = document.getElementById('id_korting_pct');
      if (k && (!k.value || parseFloat(k.value) === 0)) k.value = d.korting;
      document.dispatchEvent(new CustomEvent('sl:klant', {detail: d}));
    });
  }
})();

// Camera-scanner (QR/barcode) – gebruikt BarcodeDetector indien beschikbaar, anders html5-qrcode
window.SLScanner = {
  async start(doelInput, container, opGevonden) {
    container.innerHTML = '';
    container.classList.remove('d-none');
    const klaar = code => { this.stop(); doelInput.value = code.split('/scan/').pop().replace(/\/$/, ''); opGevonden && opGevonden(); };
    if (window.Html5Qrcode) {
      const id = 'sl-qr-' + Date.now();
      container.innerHTML = `<div id="${id}"></div>`;
      this._h = new Html5Qrcode(id);
      try {
        await this._h.start({facingMode: 'environment'}, {fps: 10, qrbox: 220}, txt => klaar(txt));
      } catch (e) { container.innerHTML = '<div class="text-danger small">Camera niet beschikbaar: ' + e + '</div>'; }
    } else {
      container.innerHTML = '<div class="text-warning small">Camerascanner niet geladen (geen internet?). Gebruik een handscanner of typ de code.</div>';
    }
  },
  async stop() { if (this._h) { try { await this._h.stop(); } catch (e) {} this._h = null; } }
};

SLZoek.init();
