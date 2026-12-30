"""Budowa faktury FA(3) i walidacja względem schematu XSD."""
from __future__ import annotations

import datetime as dt
import os
from decimal import ROUND_HALF_UP, Decimal
from xml.sax.saxutils import escape

from lxml import etree

NS_FA3 = "http://crd.gov.pl/wzor/2025/06/25/13775/"
_XSD = os.path.join(os.path.dirname(__file__), "schemy", "schemat_FA3_v1-0E.xsd")
_schema = None


def _k(v) -> str:
    return str(Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def zbuduj_fa3(sprzedawca: dict, nabywca: dict, pozycje: list[dict], numer: str,
               data_wystawienia: dt.date | None = None, miejsce="Warszawa") -> bytes:
    """Prosta faktura VAT (stawka 23%/8%/5%) w strukturze FA(3).

    sprzedawca/nabywca: {"nip","nazwa","adres1","adres2"}
    pozycje: [{"nazwa","jm","ilosc","cena_netto","vat"}]  (vat: 23, 8 lub 5)
    """
    data_wystawienia = data_wystawienia or dt.date.today()
    stawki = {23: ("P_13_1", "P_14_1"), 8: ("P_13_2", "P_14_2"), 5: ("P_13_3", "P_14_3")}
    sumy: dict[int, list[Decimal]] = {}
    wiersze = []
    for i, p in enumerate(pozycje, 1):
        netto = (Decimal(str(p["ilosc"])) * Decimal(str(p["cena_netto"]))).quantize(Decimal("0.01"), ROUND_HALF_UP)
        vat = int(p.get("vat", 23))
        s = sumy.setdefault(vat, [Decimal(0), Decimal(0)])
        s[0] += netto
        wiersze.append(
            f"<FaWiersz><NrWierszaFa>{i}</NrWierszaFa><P_7>{escape(p['nazwa'])}</P_7>"
            f"<P_8A>{escape(p.get('jm', 'szt.'))}</P_8A><P_8B>{p['ilosc']}</P_8B>"
            f"<P_9A>{_k(p['cena_netto'])}</P_9A><P_11>{_k(netto)}</P_11><P_12>{vat}</P_12></FaWiersz>")
    pola, brutto = [], Decimal(0)
    for vat in sorted(sumy, reverse=True):
        netto = sumy[vat][0]
        podatek = (netto * vat / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
        pola.append(f"<{stawki[vat][0]}>{_k(netto)}</{stawki[vat][0]}><{stawki[vat][1]}>{_k(podatek)}</{stawki[vat][1]}>")
        brutto += netto + podatek
    teraz = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    def podmiot(tag, d):
        return (f"<{tag}><DaneIdentyfikacyjne><NIP>{d['nip']}</NIP><Nazwa>{escape(d['nazwa'])}</Nazwa>"
                f"</DaneIdentyfikacyjne><Adres><KodKraju>PL</KodKraju><AdresL1>{escape(d.get('adres1') or 'ul. Testowa 1')}</AdresL1>"
                + (f"<AdresL2>{escape(d.get('adres2') or '00-001 Warszawa')}</AdresL2>") + "</Adres>"
                + ("<JST>2</JST><GV>2</GV>" if tag == "Podmiot2" else "") + f"</{tag}>")

    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Faktura xmlns="{NS_FA3}" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f'xmlns:etd="http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2022/01/05/eD/DefinicjeTypy/">'
        f'<Naglowek><KodFormularza kodSystemowy="FA (3)" wersjaSchemy="1-0E">FA</KodFormularza>'
        f'<WariantFormularza>3</WariantFormularza><DataWytworzeniaFa>{teraz}</DataWytworzeniaFa>'
        f'<SystemInfo>ksef-app</SystemInfo></Naglowek>'
        + podmiot("Podmiot1", sprzedawca) + podmiot("Podmiot2", nabywca) +
        f'<Fa><KodWaluty>PLN</KodWaluty><P_1>{data_wystawienia.isoformat()}</P_1><P_1M>{escape(miejsce)}</P_1M>'
        f'<P_2>{escape(numer)}</P_2>' + "".join(pola) + f'<P_15>{_k(brutto)}</P_15>'
        f'<Adnotacje><P_16>2</P_16><P_17>2</P_17><P_18>2</P_18><P_18A>2</P_18A>'
        f'<Zwolnienie><P_19N>1</P_19N></Zwolnienie><NoweSrodkiTransportu><P_22N>1</P_22N></NoweSrodkiTransportu>'
        f'<P_23>2</P_23><PMarzy><P_PMarzyN>1</P_PMarzyN></PMarzy></Adnotacje>'
        f'<RodzajFaktury>VAT</RodzajFaktury>' + "".join(wiersze) +
        f'<Platnosc><TerminPlatnosci><Termin>{(data_wystawienia + dt.timedelta(days=14)).isoformat()}</Termin>'
        f'</TerminPlatnosci><FormaPlatnosci>6</FormaPlatnosci></Platnosc></Fa></Faktura>'
    )
    return xml.encode("utf-8")


def waliduj(xml: bytes) -> list[str]:
    """Walidacja FA(3) względem lokalnej kopii XSD. Zwraca listę błędów (pusta = OK)."""
    global _schema
    if _schema is None:
        _schema = etree.XMLSchema(etree.parse(_XSD, etree.XMLParser(no_network=True)))
    doc = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
    if _schema.validate(doc):
        return []
    return [f"linia {e.line}: {e.message}" for e in _schema.error_log]


def podsumowanie(xml: bytes) -> dict:
    """Wyciąga podstawowe dane z faktury FA (do wyświetlenia)."""
    doc = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
    ns = {"f": doc.nsmap.get(None, NS_FA3)}

    def t(xp):
        r = doc.xpath(xp, namespaces=ns)
        return r[0].text if r else None
    return {
        "numer": t("//f:Fa/f:P_2"), "data": t("//f:Fa/f:P_1"),
        "sprzedawca": f"{t('//f:Podmiot1//f:Nazwa')} (NIP {t('//f:Podmiot1//f:NIP')})",
        "nabywca": f"{t('//f:Podmiot2//f:Nazwa')} (NIP {t('//f:Podmiot2//f:NIP')})",
        "brutto": t("//f:Fa/f:P_15"), "waluta": t("//f:Fa/f:KodWaluty"),
    }
