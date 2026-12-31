/* Okno KSeF w Cockpicie. Każda czynność to jedno wywołanie `konf_ksef api` (JSON na stdin, JSON na stdout).
   Tokeny i hasła idą wyłącznie przez stdin; w argumentach poleceń nie ma żadnych danych. */
"use strict";
/* global cockpit */

const PROGRAM = "/usr/local/bin/konf_ksef";
const NAZWY_SRODOWISK = { test: "Testowe", demo: "Demo (przedprodukcyjne)", prod: "Produkcja" };
const KARTY = [["start", "Start"], ["firmy", "Firma i token"], ["godziny", "Godziny i środowisko"], ["faktury", "Faktury i raport"], ["antyscam", "Anty-scam"], ["email", "E-mail"],
    ["pliki", "CSV i PDF"], ["kopia", "Kopia i import"], ["backup", "Backup"], ["usluga", "Usługa"]];

let S = null;               // ostatni stan z serwera
let karta = "start";
let hasloSudo = null;       // tylko dla konta bez dostępu administracyjnego w Cockpicie; w pamięci strony
let zajete = false;
let ostatniLog = "";
const KOMUNIKATY = document.getElementById("komunikaty");   // przenoszony do otwartego okna modalnego, więc trzymany tutaj
const admin = cockpit.permission({ admin: true });

/* ---------- drobne narzędzia ---------- */
function el(znacznik, cechy, ...dzieci) {
    const e = document.createElement(znacznik);
    for (const [k, v] of Object.entries(cechy || {})) {
        if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
        else if (k === "class") e.className = v;
        else if (k in e && k !== "list") e[k] = v;
        else if (v !== false && v != null) e.setAttribute(k, v);
    }
    e.append(...dzieci.flat(Infinity).filter(d => d != null && d !== false));
    return e;
}
const $ = id => document.getElementById(id);
const przycisk = (tekst, onclick, klasa = "") => el("button", { type: "button", class: klasa, onclick }, tekst);
const znak = (tekst, klasa = "") => el("span", { class: "znak " + klasa }, tekst);
const kartaEl = (tytul, ...reszta) => el("section", { class: "karta" }, tytul && el("h2", {}, tytul), ...reszta);
const pole = (nazwa, kontrolka, opis) => el("label", { class: "pole" }, nazwa, kontrolka, opis && el("small", {}, opis));
function wybor(typ, nazwa, grupa, zaznaczony, tekst, opis) {
    return el("label", { class: "wybor" }, el("input", { type: typ, name: grupa, value: nazwa, checked: !!zaznaczony }),
        el("span", {}, tekst, opis && el("small", {}, opis)));
}
const kwota = (v, w) => v == null ? "" : v.toLocaleString("pl-PL", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + (w ? " " + w : "");
/* Wybór okresu (raport i lista faktur mają osobne). okres(): RRRR, RRRR-MM, RRRR-MM-DD..RRRR-MM-DD albo null = wszystko */
function wyborOkresu(opis, zmiana = () => {}, dodatkowe = [], start = "mies") {
    const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const dzien = przesun => { const d = new Date(); d.setDate(d.getDate() + przesun); return iso(d); };
    const rodzaj = el("select", { class: "krotkie", "aria-label": opis, onchange: () => { pokaz(); zmiana(); } },
        [["mies", "Miesiąc"], ["dzis", "Dziś"], ["7", "Ostatnie 7 dni"], ["dni", "Od dnia do dnia"], ["rok", "Rok"], ["", "Wszystko"], ...dodatkowe].map(([v, t]) => el("option", { value: v }, t)));
    const mies = el("input", { type: "month", value: S.miesiac, required: true, pattern: "\\d{4}-\\d{2}", placeholder: "RRRR-MM", class: "krotkie", "aria-label": "Miesiąc", onchange: () => zmiana() });
    const rok = el("input", { type: "number", value: S.miesiac.slice(0, 4), min: 2000, max: 2099, step: 1, required: true, class: "krotkie", "aria-label": "Rok", onchange: () => zmiana() });
    const data = (v, nazwa) => el("input", { type: "date", value: v, required: true, pattern: "\\d{4}-\\d{2}-\\d{2}", placeholder: "RRRR-MM-DD", class: "krotkie", "aria-label": nazwa, onchange: () => zmiana() });
    const od = data(dzien(0).slice(0, 8) + "01", "Od dnia"), dod = data(dzien(0), "Do dnia");
    const dni = el("span", { class: "rzad" }, "od", od, "do", dod);
    const pokaz = () => { mies.hidden = rodzaj.value !== "mies"; rok.hidden = rodzaj.value !== "rok"; dni.hidden = rodzaj.value !== "dni"; };
    if ([...rodzaj.options].some(o => o.value === start)) rodzaj.value = start;
    pokaz();
    return {
        rodzaj: () => rodzaj.value,
        pola: [rodzaj, mies, rok, dni],
        poprawny() {
            dod.setCustomValidity(od.value && dod.value && od.value > dod.value ? "Data końcowa jest wcześniejsza niż początkowa." : "");
            return { mies: () => mies.reportValidity(), rok: () => rok.reportValidity(), dni: () => od.reportValidity() && dod.reportValidity() }[rodzaj.value]?.() ?? true;
        },
        okres: () => ({ mies: () => mies.value, dzis: () => `${dzien(0)}..${dzien(0)}`, 7: () => `${dzien(-6)}..${dzien(0)}`, dni: () => `${od.value}..${dod.value}`, rok: () => rok.value })[rodzaj.value]?.() ?? null
    };
}
const odmiana = (n, jeden, kilka, wiele) => `${n} ${n === 1 ? jeden : (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14)) ? kilka : wiele}`;

function komunikat(tekst, rodzaj = "dobrze") {
    if (!tekst) return;
    const p = el("div", { class: "pas " + rodzaj }, el("span", { class: "lamany" }, tekst), przycisk("Zamknij", () => p.remove()));
    KOMUNIKATY.replaceChildren(p);
    if (rodzaj === "dobrze") setTimeout(() => p.remove(), 9000);
}

function pobierz(plik) {
    const bajty = Uint8Array.from(atob(plik.b64), c => c.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bajty], { type: "application/octet-stream" }));
    const a = el("a", { href: url, download: plik.nazwa });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
}

/* ---------- połączenie z programem ---------- */
async function wywolaj(zadanie) {
    const json = JSON.stringify(zadanie);
    let proces;
    if (admin.allowed) {
        proces = cockpit.spawn([PROGRAM, "api"], { superuser: "require", err: "message" });
        proces.input(json);
    } else {
        if (hasloSudo === null) throw new Error("brak-uprawnien");
        /* grupa ksef-admin: sudo tylko na konf_ksef, własnym hasłem (-k: hasło czytane zawsze, nigdy nie pomylone z JSON) */
        proces = cockpit.spawn(["sudo", "-k", "-S", "-p", "", PROGRAM, "api"], { err: "message" });
        proces.input(hasloSudo + "\n" + json + "\n");
    }
    let tekst;
    try { tekst = await proces; }
    catch (e) {
        const b = new Error(e.problem === "not-found" ? "Na serwerze nie ma programu konf_ksef." : (e.message || String(e.problem)));
        b.uprawnienia = !admin.allowed || ["access-denied", "authentication-failed"].includes(e.problem);
        throw b;
    }
    return JSON.parse(tekst);
}

/* Wykonuje czynność: blokuje przyciski, pokazuje wynik, odświeża widok. Zwraca odpowiedź albo null przy błędzie. */
async function zrob(zadanie, { przy, cicho, bezRysowania } = {}) {
    if (zajete) return null;
    zajete = true;
    const zablokowane = [...document.querySelectorAll("button:not(:disabled)")];
    zablokowane.forEach(b => { b.disabled = true; });
    przy?.classList.add("czeka");
    try {
        const o = await wywolaj(zadanie);
        if (o.stan) S = o.stan;
        if (o.log != null) ostatniLog = o.log;
        if (!o.ok) { komunikat(o.blad, "zle"); return null; }
        if (!cicho) komunikat(o.ostrzezenie || o.info, o.ostrzezenie ? "uwaga" : "dobrze");
        if (o.plik) pobierz(o.plik);
        if (!bezRysowania) setTimeout(rysuj);
        return o;
    } catch (e) {
        komunikat("Nie udało się: " + e.message, "zle");
        return null;
    } finally {
        zajete = false;
        zablokowane.forEach(b => { b.disabled = false; });
        przy?.classList.remove("czeka");
    }
}
const klik = zadanie => e => zrob(typeof zadanie === "function" ? zadanie() : zadanie, { przy: e.currentTarget });

/* ---------- okna dialogowe ---------- */
/* zapisz(form) zwraca prawdę, gdy okno ma się zamknąć */
function okno(tytul, tresc, { zapis = "Zapisz", klasa = "glowny", zapisz, anuluj = "Anuluj" }) {
    return new Promise(gotowe => {
        let wynik = false;
        const wyslij = el("button", { type: "submit", class: klasa }, zapis);
        const d = el("dialog", { "aria-label": tytul, onclose: () => { (document.querySelector("dialog[open]") || document.body).append(KOMUNIKATY); d.remove(); gotowe(wynik); } },
            el("form", {
                onsubmit: async e => {
                    e.preventDefault();
                    wynik = await zapisz(e.target, wyslij);
                    if (wynik) d.close();
                }
            }, el("h2", {}, tytul), tresc, el("div", { class: "rzad" }, wyslij, anuluj && przycisk(anuluj, () => d.close()))));
        document.body.append(d);
        d.addEventListener("cancel", e => { if (zajete) e.preventDefault(); });
        /* komunikaty o błędach muszą być widoczne nad oknem modalnym */
        KOMUNIKATY.querySelector(".dobrze")?.remove();       /* stare potwierdzenie zasłaniałoby przyciski okna */
        d.append(KOMUNIKATY);
        d.showModal();
    });
}
const zapytaj = (tytul, tekst, zapis, klasa) => okno(tytul, el("p", {}, tekst), { zapis, klasa, zapisz: () => true });

/* Wersja raportu Excel: każda ma własny zestaw zakładek */
const listaWersji = (wybrana, zmiana = () => {}) => el("select", { "aria-label": "Wersja raportu", class: "krotkie", onchange: () => zmiana() },
    Object.keys(S.raport.zestawy).map(n => el("option", { value: n, selected: n === wybrana }, n)));

/* Co idzie e-mailem: raport, raport i faktury albo same faktury (PDF, XML, CSV); wspólne dla odbiorców i przycisku Wyślij e-mailem */
function wyborZawartosci(start, zmiana = () => {}) {
    const co = el("select", { onchange: () => { pokaz(); zmiana(); } }, Object.entries(S.poczta.co).map(([v, t]) => el("option", { value: v, selected: v === start.co }, t)));
    const w = { pdf: wybor("checkbox", "pdf", "pdf", start.pdf !== false, "PDF", "Do czytania i wydruku."), xml: wybor("checkbox", "xml", "xml", start.xml !== false, "XML", "Oryginał z KSeF, dla programu księgowego."),
        csv: wybor("checkbox", "csv", "csv", !!start.csv, "CSV", "Pozycje faktury w tabeli, do Excela.") };
    const pliki = el("fieldset", {}, el("legend", {}, "Faktury jako"), Object.values(w));
    const excel = listaWersji(start.excel, () => { pokaz(); zmiana(); }), zakladki = el("small", {}), wersja = el("label", { class: "pole" }, "Wersja raportu Excel", excel, zakladki);
    const pokaz = () => { pliki.hidden = co.value === "raport"; wersja.hidden = co.value === "faktury"; zakladki.textContent = `Zakładki: ${S.raport.zestawy[excel.value].join(", ")}.`; };
    pokaz();
    return { pola: [pole("Co wysłać", co), wersja, pliki], wartosc: () => ({ co: co.value, excel: excel.value, ...Object.fromEntries(Object.entries(w).map(([k, x]) => [k, x.querySelector("input").checked])) }) };
}

async function oknoFirmy(f) {
    const nowa = !f; f = f || { nip: "", nazwa: "", adres1: "", adres2: "" };
    const test = S.srodowisko === "test";
    const ok = await okno(nowa ? "Dodaj firmę" : "Dane firmy", [
        pole("NIP", el("input", { name: "nip", value: f.nip, required: true, readOnly: !nowa, inputMode: "numeric", autocomplete: "off" })),
        pole("Nazwa", el("input", { name: "nazwa", value: f.nazwa, required: true, autocomplete: "off" })),
        pole("Ulica i numer", el("input", { name: "adres1", value: f.adres1, autocomplete: "off" })),
        pole("Kod i miejscowość", el("input", { name: "adres2", value: f.adres2, autocomplete: "off" })),
        test && (nowa || f.certyfikat === "brak") && wybor("checkbox", "cert", "cert", nowa, "Utwórz certyfikat testowy",
            "Pozwala pobrać token z testowego KSeF jednym przyciskiem.")],
    {
        zapis: nowa ? "Dodaj firmę" : "Zapisz",
        zapisz: (form, przy) => {
            const d = form.elements;
            return zrob({ akcja: "firma_zapisz", nowa, nip: d.nip.value, nazwa: d.nazwa.value, adres1: d.adres1.value, adres2: d.adres2.value, cert_testowy: !!d.cert?.checked }, { przy });
        }
    });
    if (ok && nowa && !S.firma?.logowanie) test ? oknoTokena(S.firma) : idz("firmy");
}

function oknoTokena(f) {
    const pt = el("input", { name: "token", type: "password", required: true, autocomplete: "off", spellcheck: false });
    const gen = f.certyfikat === "tak" && S.srodowisko === "test";
    let d;
    const p = okno(`Token KSeF: ${f.nazwa || f.nip}`, [
        gen && el("div", { class: "pas dobrze" }, el("span", {}, "Ta firma ma certyfikat testowy, więc KSeF może wydać token od razu."),
            przycisk("Pobierz token z KSeF", async e => { if (await zrob({ akcja: "token_generuj", nip: f.nip }, { przy: e.currentTarget })) d.close(); })),
        pole(gen ? "Albo wklej token" : "Wklej token", pt,
            `Środowisko: ${NAZWY_SRODOWISK[S.srodowisko]}. Token tworzysz w Aplikacji Podatnika KSeF, z samym prawem do przeglądania faktur. Prawo do wystawiania nie jest potrzebne.`),
        wybor("checkbox", "pokaz", "pokaz", false, "Pokaż token"),
        wybor("checkbox", "sprawdz", "sprawdz", true, "Po zapisaniu sprawdź logowanie do KSeF")],
    { zapis: "Zapisz token", zapisz: (form, przy) => zrob({ akcja: "token_ustaw", nip: f.nip, token: pt.value, sprawdz: form.elements.sprawdz.checked }, { przy }) });
    d = document.querySelector("dialog[open]");
    d.querySelector("[name=pokaz]").addEventListener("change", e => { pt.type = e.target.checked ? "text" : "password"; });
    pt.focus();
    return p;
}

const b64Pliku = f => new Promise((ok, zle) => { const r = new FileReader(); r.onload = () => ok(r.result.slice(r.result.indexOf(",") + 1)); r.onerror = () => zle(r.error); r.readAsDataURL(f); });

/* Pliki i hasło idą wyłącznie przez stdin, tak jak token. Klucz nie wraca do przeglądarki. */
function oknoCertyfikatu(f) {
    const plik = (name, accept) => el("input", { type: "file", name, accept, required: true });
    const crt = plik("crt", ".crt,.cer,.pem"), key = plik("key", ".key,.pem");
    const haslo = el("input", { type: "password", name: "haslo", autocomplete: "off" });
    return okno(`Certyfikat KSeF: ${f.nazwa || f.nip}`, [
        el("p", {}, `Środowisko: ${NAZWY_SRODOWISK[S.srodowisko]}. Certyfikat pobierzesz w Aplikacji Podatnika KSeF, w dziale Certyfikaty. Wybierz przeznaczenie „Uwierzytelnienie w systemie KSeF”.`),
        pole("Certyfikat (plik .crt)", crt), pole("Klucz (plik .key)", key, "Zapisał się na Twoim komputerze podczas składania wniosku o certyfikat."),
        pole("Hasło do klucza", haslo, "Ustawione we wniosku o certyfikat. Program użyje go raz i nie zapisze. Zostaw puste, jeśli klucz nie ma hasła."),
        el("p", { class: "cichy maly" }, "Program najpierw spróbuje się zalogować. Gdy się uda, zapisze certyfikat i zacznie go używać, a token zostanie jako zapas. Gdy się nie uda, nic się nie zmieni.")],
    { zapis: "Zapisz certyfikat", zapisz: async (form, przy) => {
        if ([crt, key].some(x => x.files[0].size > 100 * 1024)) return komunikat("Plik jest za duży jak na certyfikat albo klucz.", "zle");
        const pliki = await Promise.all([crt, key].map(x => b64Pliku(x.files[0]))).catch(() => null);
        if (!pliki) return komunikat("Nie udało się odczytać plików z komputera.", "zle");
        return zrob({ akcja: "certyfikat_ustaw", nip: f.nip, crt_b64: pliki[0], key_b64: pliki[1], haslo: haslo.value }, { przy });
    } });
}

/* Token i certyfikat mogą być zapisane oba; program używa tego, który wybrano */
function kartaLogowania(f) {
    const c = f.certyfikat_ksef, token = f.token === "tak";
    const opcja = (v, tekst, jest, opis, stan) => {
        const w = wybor("radio", v, "sposob", f.logowanie === v, tekst, opis);
        w.querySelector("input").disabled = !jest;
        w.querySelector("small").before(" ", stan);
        return w;
    };
    return kartaEl("Logowanie do KSeF", el("form", { class: "pola", onsubmit: e => {
        e.preventDefault();
        const sposob = new FormData(e.target).get("sposob");
        if (!sposob) return komunikat("Najpierw dodaj token albo certyfikat.", "uwaga");
        zrob({ akcja: "logowanie_wybierz", nip: f.nip, sposob }, { przy: e.submitter });
    } },
    el("p", { class: "cichy" }, `Środowisko: ${NAZWY_SRODOWISK[S.srodowisko]}`),
    el("fieldset", {}, el("legend", {}, "Czym program loguje się do KSeF"),
        opcja("token", "Token", token, token ? "Wklejony z Aplikacji Podatnika." : "Najpierw dodaj token.", token ? znak("zapisany", "dobrze") : znak("brak")),
        opcja("certyfikat", "Certyfikat", !!c, c ? [c.nazwa, c.wazny_od && `ważny od ${c.wazny_od}`].filter(Boolean).join(", ") : "Najpierw dodaj certyfikat.",
            !c ? znak("brak") : c.wygasl ? znak(`stracił ważność ${c.wazny_do}`, "zle") : znak(`ważny do ${c.wazny_do}`, c.konczy_sie ? "uwaga" : "dobrze"))),
    el("div", { class: "rzad" }, token && c && el("button", { type: "submit", class: "glowny" }, "Zapisz wybór"),
        f.logowanie && przycisk("Sprawdź logowanie", klik({ akcja: "token_sprawdz", nip: f.nip }))),
    el("div", { class: "rzad" }, przycisk(token ? "Zmień token" : "Dodaj token", () => oknoTokena(f), f.logowanie ? "" : "glowny"),
        przycisk(c ? "Zmień certyfikat" : "Dodaj certyfikat", () => oknoCertyfikatu(f), f.logowanie ? "" : "glowny"),
        c && przycisk("Usuń certyfikat", async e => {
            const b = e.currentTarget;
            if (await zapytaj("Usunąć certyfikat?", token ? "Program będzie logował się tokenem. W KSeF certyfikat pozostanie ważny." : "W programie nie ma tokenu, więc odbiór faktur się zatrzyma, dopóki nie dodasz tokenu albo nowego certyfikatu.", "Usuń certyfikat", "grozny"))
                zrob({ akcja: "certyfikat_usun", nip: f.nip }, { przy: b });
        }, "grozny"))));
}

/* ---------- zakładki raportu Excel: trzy wersje, w każdej osobne ptaszki ---------- */
let zakladkiOtwarte = false;
function czescZakladek() {
    const R = S.raport, wersje = Object.keys(R.zestawy);
    const ptaszki = Object.fromEntries(wersje.map(n => [n, Object.keys(R.zakladki).map(z => el("input", { type: "checkbox", value: z, checked: R.zestawy[n].includes(z), "aria-label": `${n}: ${z}` }))]));
    const liczba = (v, min, max, opis) => el("input", { type: "number", min, max, step: 1, required: true, value: v, class: "krotkie", "aria-label": opis });
    const dni = liczba(R.dni, 7, 730, "Liczba dni w alertach"), spadek = liczba(R.spadek, 1, 100, "Spadek zakupów w procentach");
    const wartosc = () => ({ zestawy: Object.fromEntries(wersje.map(n => [n, ptaszki[n].filter(x => x.checked).map(x => x.value)])), dni: Number(dni.value), spadek: Number(spadek.value) });
    const zmienione = () => { const { zestawy, dni: d, spadek: s } = S.raport, w = wartosc(); return JSON.stringify(w) !== JSON.stringify({ zestawy, dni: d, spadek: s }); };
    const uwaga = el("span", { class: "cichy" }, "Masz niezapisane zmiany."), opis = el("span", { class: "cichy" });
    const alerty = el("div", { class: "rzad" }, "Zakładka Alerty: ostrzegaj po", dni, "dniach bez faktury albo gdy zakupy spadną o", spadek, "% lub więcej");
    const pokaz = () => {
        uwaga.hidden = !zmienione();
        alerty.hidden = !Object.values(wartosc().zestawy).some(l => l.includes("Alerty"));
        opis.textContent = wersje.map(n => `${n}: ${S.raport.zestawy[n].length}`).join(", ");
    };
    const zapisz = async (przy, cicho) => {
        for (const p of [dni, spadek]) if (!p.reportValidity()) return false;
        const o = await zrob({ akcja: "raport_zestawy", raport: wartosc() }, { przy, cicho, bezRysowania: true });
        if (!o) { karta.open = true; return false; }
        pokaz();
        return true;
    };
    const karta = el("details", { class: "karta wysylka", open: zakladkiOtwarte, ontoggle: () => { zakladkiOtwarte = karta.open; } },
        el("summary", {}, el("strong", {}, "Zakładki w raporcie Excel"), " ", opis),
        el("form", { class: "pola", oninput: () => pokaz(), onsubmit: e => { e.preventDefault(); zapisz(e.submitter); } },
            el("p", {}, "Są trzy wersje raportu. W każdej zaznacz zakładki, które mają być w pliku. Potem każdemu odbiorcy e-maila wybierasz jego wersję."),
            el("div", { class: "przewijane" }, el("table", { class: "zakladki" }, el("thead", {}, el("tr", {}, el("th", {}, "Zakładka"), wersje.map(n => el("th", {}, n)))),
                el("tbody", {}, Object.entries(R.zakladki).map(([z, o], i) => el("tr", {}, el("td", {}, el("strong", {}, z), el("div", { class: "cichy maly" }, o)),
                    wersje.map(n => el("td", {}, el("label", {}, ptaszki[n][i]))))))) ),
            alerty, el("div", { class: "rzad" }, el("button", { type: "submit", class: "glowny" }, "Zapisz zakładki"), uwaga)));
    pokaz();
    return { karta, zapiszZmiany: przy => zmienione() ? zapisz(przy, true) : true };
}

/* ---------- raporty na serwerze (dział Faktury i raport): harmonogram i najnowsze pliki z folderu RAPORTY ---------- */
const DNI_TYGODNIA = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"];
const opisOkresu = o => {
    if (!o || o === "wszystko") return "wszystkie faktury";
    if (/^\d{4}$/.test(o)) return `rok ${o}`;
    if (/^\d{4}-\d{2}$/.test(o)) return new Date(`${o}-15T12:00:00`).toLocaleDateString("pl-PL", { month: "long", year: "numeric" });
    const [a, b] = o.split("..");
    return a === b ? `jeden dzień, ${a}` : `${a} do ${b}`;
};
let raportyOtwarte = true;
function czescRaportow() {
    const PORCJA = 10;
    let ile = PORCJA;
    const calosc = el("div", {});
    const zrobTu = async (zadanie, opcje) => {
        const o = await zrob(zadanie, { ...opcje, bezRysowania: true });
        if (o) odswiez();
        return o;
    };
    const kiedy = h => ({ codziennie: `codziennie o ${h.godzina}`, co_tydzien: `co tydzień, ${DNI_TYGODNIA[h.dzien_tygodnia - 1]} ${h.godzina}`, co_miesiac: `co miesiąc, dzień ${h.dzien_miesiaca}, ${h.godzina}` })[h.kiedy];
    function oknoHarmonogramu(stary) {
        const R = S.raporty, h = stary || R.domyslne;
        const opcje = (l, w) => l.map(([v, t]) => el("option", { value: v, selected: String(v) === String(w) }, t));
        const zakladki = el("small", {}), excel = listaWersji(h.excel, () => pokaz()), odbior = S.ustawienia.harmonogram?.odbior || [];
        const kd = el("select", { onchange: () => { if (!wybrany) ok.value = kd.value === "co_miesiac" ? "poprzedni" : "biezacy"; pokaz(); } }, opcje(Object.entries(R.kiedy), h.kiedy));
        let wybrany = !!stary;                      /* okres podpowiadany do częstotliwości, dopóki ktoś go nie wybierze */
        /* wprost, w kolejności listy: obiekt z kluczem "7" miałby go na początku */
        const ok = el("select", { onchange: () => { wybrany = true; pokaz(); } }, opcje(["biezacy", "poprzedni", "dzis", "wczoraj", "7", "rok", "wszystko"].map(x => [x, R.okresy[x]]), h.okres));
        const g = el("input", { type: "time", required: true, value: h.godzina }), t = el("select", {}, opcje(DNI_TYGODNIA.map((d, i) => [i + 1, d]), h.dzien_tygodnia));
        const m = el("input", { type: "number", min: 1, max: 28, required: true, value: h.dzien_miesiaca });
        const fT = pole("Dzień tygodnia", t), fM = pole("Dzień miesiąca (1–28)", m), opis = el("p", { class: "cichy maly" });
        const pokaz = () => {
            zakladki.textContent = `Zakładki: ${S.raport.zestawy[excel.value].join(", ")}.`;
            fT.hidden = kd.value !== "co_tydzien"; fM.hidden = kd.value !== "co_miesiac";
            opis.textContent = { biezacy: "Od pierwszego dnia miesiąca do chwili zapisania raportu. Pierwszego dnia miesiąca raport obejmuje cały poprzedni miesiąc.",
                poprzedni: "Cały poprzedni miesiąc.", dzis: "Tylko faktury z dnia, w którym powstaje raport, do tej godziny.", wczoraj: "Tylko faktury z dnia przed raportem.",
                7: "Siedem pełnych dni przed dniem raportu, bez dnia raportu.", rok: "Od 1 stycznia do chwili zapisania raportu. 1 stycznia raport obejmuje cały poprzedni rok.", wszystko: "Wszystkie faktury, które są w programie." }[ok.value]
                + (ok.value === "wszystko" ? "" : " Faktury, które przyjdą po raporcie, a należą do jego okresu, dostaną dodatkowy raport.")
                + (odbior.length ? " Tuż przed raportem program odbiera nowe faktury z KSeF." : " Automatyczny odbiór jest wyłączony, więc raport obejmie tylko faktury już odebrane.");
        };
        pokaz();
        return okno(stary ? "Zmień harmonogram" : "Nowy harmonogram", [el("label", { class: "pole" }, "Wersja raportu Excel", excel, zakladki), pole("Jak często", kd), fT, fM, pole("Godzina", g), pole("Okres raportu", ok), opis],
            { zapis: stary ? "Zapisz" : "Dodaj", zapisz: (form, przy) => zrobTu({ akcja: "raporty_zapisz", harmonogram: { id: stary?.id, excel: excel.value, okres: ok.value, kiedy: kd.value,
                godzina: g.value, dzien_tygodnia: t.value, dzien_miesiaca: m.value } }, { przy }) });
    }
    const harmonogram = R => [el("div", { class: "rzad miedzy" }, el("h3", {}, "Harmonogram"), przycisk("Dodaj harmonogram", () => oknoHarmonogramu(), R.pozycje.length ? "" : "glowny")),
        R.pozycje.length ? el("div", { class: "przewijane" }, el("table", {}, el("thead", {}, el("tr", {}, ["Wersja", "Okres raportu", "Kiedy", ""].map(x => el("th", {}, x)))),
            el("tbody", {}, R.pozycje.map(h => el("tr", {},
                el("td", {}, el("strong", {}, h.excel), h.blad && el("div", { class: "pas uwaga lamany" }, `Nie powstał. ${h.blad}`)),
                el("td", {}, R.okresy[h.okres]),
                el("td", {}, kiedy(h), el("div", { class: "cichy maly" }, S.usluga !== "działa" ? "usługa nie działa" : S.odbior.pierwszy ? "zacznie po pierwszym odbiorze faktur" : `następny ${h.nastepny}, ${opisOkresu(h.nastepny_okres)}`),
                    h.zapisano && el("div", { class: "cichy maly" }, `ostatnio ${h.zapisano}`)),
                el("td", {}, el("div", { class: "rzad" }, przycisk("Zmień", () => oknoHarmonogramu(h)), przycisk("Usuń", async e => {
                    const b = e.currentTarget;
                    if (await zapytaj("Usunąć harmonogram?", `Raport ${h.excel} (${kiedy(h)}) nie będzie już powstawał sam. Zapisane raporty zostaną.`, "Usuń", "grozny")) zrobTu({ akcja: "raporty_usun", id: h.id }, { przy: b });
                }, "grozny"))))))))
            : el("p", { class: "cichy" }, "Program sam zapisze raport Excel na serwerze, w folderze RAPORTY. Bez e-maila.")];
    const FOLDER_RAPORTOW = `\\\\${location.hostname}\\ksef_odebrane\\RAPORTY`;
    const najnowsze = R => [el("h3", {}, "Najnowsze raporty"),
        el("p", {}, "Ścieżka do katalogu: ", el("strong", { class: "lamany sciezka" }, FOLDER_RAPORTOW)),
        R.pliki.length ? el("div", { class: "przewijane" }, el("table", {}, el("thead", {}, el("tr", {}, ["Nazwa pliku", "Okres raportu", "Utworzony"].map(x => el("th", {}, x)))),
            el("tbody", {}, R.pliki.slice(0, ile).map(p => el("tr", {}, el("td", { class: "lamany" }, p.nazwa), el("td", {}, p.okres ? opisOkresu(p.okres) : ""), el("td", { class: "data" }, p.czas)))))) : el("p", { class: "cichy" }, S.dysk ? "W folderze RAPORTY nie ma jeszcze raportów." : "Dysk z fakturami jest odłączony."),
        R.pliki.length > PORCJA && el("div", { class: "rzad" }, R.pliki.length > ile && przycisk("Pokaż kolejne", () => { ile += PORCJA; odswiez(); }), el("span", { class: "cichy" }, `Widać ${Math.min(ile, R.pliki.length)} z ${R.pliki.length}`))];
    function odswiez() {
        const R = S.raporty, n = R.pozycje.length;
        const karta = el("details", { class: "karta wysylka", open: raportyOtwarte || R.pozycje.some(h => h.blad), ontoggle: () => { raportyOtwarte = karta.open; } },
            el("summary", {}, el("strong", {}, "Raporty zapisywane na serwerze"), " ", el("span", { class: "cichy" }, (n ? `harmonogram: ${n}` : "bez harmonogramu") + (R.pliki.length ? `, ostatni raport ${R.pliki[0].czas}` : ""))),
            el("div", { class: "pola" }, harmonogram(R), najnowsze(R)));
        calosc.replaceChildren(karta);
    }
    odswiez();
    return { karta: calosc, odswiez };
}

/* ---------- wysyłanie e-mailem (dział Faktury i raport); w dziale E-mail jest tylko skrzynka ---------- */
let wysylkaOtwarta = false;
function czescWysylania() {
    const P = S.poczta, R = P.rozsylka;
    const DNI = DNI_TYGODNIA;
    const opcje = (l, w) => l.map(([v, t]) => el("option", { value: v, selected: String(v) === String(w) }, t));
    /* odświeża tylko tę część: okres raportu i lista faktur zostają, jak były */
    const zrobTu = async (zadanie, opcje) => {
        const o = await zrob(zadanie, { ...opcje, bezRysowania: true });
        if (o) calosc.replaceWith(czescWysylania());
        return o;
    };
    const pliki = o => [["pdf", "PDF"], ["xml", "XML"], ["csv", "CSV"]].filter(([k]) => o[k]).map(x => x[1]).join(", ");
    const co = o => P.co[o.co] + (o.co === "faktury" ? "" : ` (${o.excel})`) + (o.co === "raport" ? "" : `: ${pliki(o)}`);
    const termin = o => ({ od_razu: "od razu po odebraniu", codziennie: `codziennie o ${o.godzina}`, co_tydzien: `co tydzień, ${DNI[o.dzien_tygodnia - 1]} ${o.godzina}`,
        co_miesiac: `co miesiąc, dzień ${o.dzien_miesiaca}, ${o.godzina}`, nie: "tylko ręcznie" })[o.kiedy];
    function oknoOdbiorcy(stary) {
        const o = stary || R.domyslne;
        const mail = el("input", { type: "email", required: true, autocomplete: "off", value: o.adres });
        const Z = wyborZawartosci(o, () => pokaz());
        const kd = el("select", { onchange: () => pokaz() }, opcje(Object.entries(R.kiedy), o.kiedy)), odRazu = kd.querySelector("[value=od_razu]");
        const g = el("input", { type: "time", required: true, value: o.godzina }), t = el("select", {}, opcje(DNI.map((d, i) => [i + 1, d]), o.dzien_tygodnia));
        const m = el("input", { type: "number", min: 1, max: 28, required: true, value: o.dzien_miesiaca });
        /* ten sam wybór co u góry, ale okresy liczą się od dnia raportu, bo raport wychodzi co dzień, tydzień albo miesiąc */
        let wybrany = !!stary && o.co !== "faktury";            /* okres podpowiadany do częstotliwości, dopóki ktoś go nie wybierze */
        const ok = el("select", { onchange: () => { wybrany = true; pokaz(); } }, opcje(["biezacy", "poprzedni", "dzis", "wczoraj", "7", "dni", "rok", "wszystko"].map(x => [x, R.okresy[x]]), o.okres || "biezacy"));
        const data = (v, nazwa) => el("input", { type: "date", value: v, required: true, pattern: "\\d{4}-\\d{2}-\\d{2}", placeholder: "RRRR-MM-DD", class: "krotkie", "aria-label": nazwa });
        const od = data(o.okres_od || `${S.miesiac}-01`, "Okres od dnia"), dod = data(o.okres_do || S.nastepne.czas_serwera.slice(0, 10), "Okres do dnia"), dni = el("span", { class: "rzad" }, "od", od, "do", dod);
        const fO = pole("Okres raportu", ok);
        const poprawny = () => {
            const uzyte = !fO.hidden && ok.value === "dni";
            dod.setCustomValidity(uzyte && od.value && dod.value && od.value > dod.value ? "Data końcowa jest wcześniejsza niż początkowa." : "");
            return !uzyte || od.reportValidity() && dod.reportValidity();
        };
        dod.addEventListener("input", () => dod.setCustomValidity("")); od.addEventListener("input", () => dod.setCustomValidity(""));
        const fT = pole("Dzień tygodnia", t), fM = pole("Dzień miesiąca (1–28)", m), fG = pole("Godzina", g), opis = el("p", { class: "cichy maly" });
        const pokaz = () => {
            const c = Z.wartosc().co, faktury = c === "faktury";
            odRazu.disabled = odRazu.hidden = !faktury;             /* raport ma okres, więc potrzebuje terminu */
            if (!faktury && kd.value === "od_razu") kd.value = "codziennie";
            const k = kd.value;
            fT.hidden = k !== "co_tydzien"; fM.hidden = k !== "co_miesiac"; fG.hidden = k === "nie" || k === "od_razu";
            if (!wybrany) ok.value = k === "co_miesiac" ? "poprzedni" : "biezacy";
            const zakres = ok.value;
            fO.hidden = faktury; dni.hidden = faktury || zakres !== "dni"; od.disabled = dod.disabled = dni.hidden;
            opis.textContent = faktury && k === "nie" ? "Nic nie wychodzi samo. Wyślesz przyciskiem Wyślij teraz."
                : k === "od_razu" ? "E-mail wychodzi do kilku minut po tym, jak program pobierze fakturę z KSeF."
                : faktury ? "W jednym e-mailu przyjdą wszystkie faktury, które przybyły od poprzedniego. Gdy nic nie przybyło, e-mail nie wychodzi."
                : { biezacy: "Raport obejmuje bieżący miesiąc, a pierwszego dnia miesiąca cały poprzedni.", poprzedni: "Raport obejmuje cały poprzedni miesiąc.",
                    dzis: "Raport obejmuje tylko dzień wysłania, do tej godziny.", wczoraj: "Raport obejmuje tylko dzień przed wysłaniem.", 7: "Raport obejmuje siedem pełnych dni przed dniem wysłania.",
                    dni: "Raport obejmuje zawsze te same dni.", rok: "Raport obejmuje bieżący rok, a 1 stycznia cały poprzedni.", wszystko: "Raport obejmuje wszystkie faktury, które są w programie." }[zakres]
                    + (k === "nie" ? " Nic nie wychodzi samo. Wyślesz przyciskiem Wyślij teraz."
                        : (zakres === "wszystko" || zakres === "dni" ? "" : " Faktury, które przyjdą po raporcie, a należą do jego okresu, dostaną dodatkowy raport.")
                            + (c === "raport_faktury" ? " Każda faktura z okresu przychodzi tylko raz, z pierwszym raportem po jej odebraniu." : ""));
        };
        pokaz();
        return okno(stary ? "Zmień odbiorcę" : "Nowy odbiorca", [pole("Adres e-mail odbiorcy", mail), Z.pola, pole("Kiedy wysyłać", kd), fT, fM, fG, fO, dni, opis],
        { zapis: stary ? "Zapisz" : "Dodaj", zapisz: (form, przy) => poprawny() && zrobTu({ akcja: "rozsylka_zapisz", odbiorca: { id: stary?.id, adres: mail.value, odebrane: true, kiedy: kd.value,
            okres: ok.value, okres_od: ok.value === "dni" ? od.value : "", okres_do: ok.value === "dni" ? dod.value : "",
            godzina: g.value, dzien_tygodnia: t.value, dzien_miesiaca: m.value, ...Z.wartosc() } }, { przy }) });
    }
    function oknoWyslij(o) {
        const faktury = o.co === "faktury", Z = wyborOkresu("Okres", undefined, faktury ? [] : [["odb", `Jak u odbiorcy (${opisOkresu(o.okres_teraz)})`]], faktury ? "mies" : "odb"), zOkresu = pole("Okres", el("div", { class: "rzad" }, Z.pola));
        const tryb = el("select", { onchange: () => pokaz() }, opcje([["nowe", `Jeszcze niewysłane (${o.czeka})`], ["okres", "Wszystkie z okresu"]], o.czeka ? "nowe" : "okres"));
        const nowe = () => faktury && tryb.value === "nowe", pokaz = () => { zOkresu.hidden = nowe(); };
        pokaz();
        return okno("Wyślij teraz", [el("p", { class: "lamany" }, `Do: ${o.adres}. ${co(o)}.`), faktury && pole("Które faktury", tryb), zOkresu],
            { zapis: "Wyślij", zapisz: (form, przy) => (nowe() || Z.poprawny()) && zrobTu({ akcja: "rozsylka_teraz", id: o.id, nowe: nowe(), okres: nowe() ? null : Z.okres(), okres_odbiorcy: Z.rodzaj() === "odb" }, { przy }) });
    }
    const lista = [el("div", { class: "rzad miedzy" }, el("h3", {}, "Odbiorcy"), P.ustawienia && przycisk("Dodaj odbiorcę", () => oknoOdbiorcy(), R.odbiorcy.length ? "" : "glowny")),
        el("p", {}, "Każdemu odbiorcy ustawiasz osobno, co dostaje (raport, faktury albo jedno i drugie), którą wersję raportu i za jaki okres, w jakich plikach i kiedy."),
        R.odbiorcy.length > 0 && el("div", { class: "przewijane" }, el("table", {}, el("thead", {}, el("tr", {}, ["Odbiorca", "Co dostaje", "Kiedy", ""].map(x => el("th", {}, x)))),
            el("tbody", {}, R.odbiorcy.map(o => el("tr", {},
                el("td", {}, el("strong", { class: "lamany" }, o.adres), o.blad && el("div", { class: "pas uwaga lamany" }, `Nie wyszło. ${o.blad}`)),
                el("td", {}, co(o), o.co !== "faktury" && el("div", { class: "cichy maly" }, `okres: ${o.okres === "dni" ? `${o.okres_od} do ${o.okres_do}` : R.okresy[o.okres].toLowerCase()}`)),
                el("td", {}, termin(o), o.nastepny && el("div", { class: "cichy maly" }, S.usluga !== "działa" ? "usługa nie działa" : S.odbior.pierwszy ? "zacznie po pierwszym odbiorze faktur" : `następny ${o.nastepny}${o.co === "faktury" ? "" : `, ${opisOkresu(o.nastepny_okres)}`}`),
                    o.wyslano && el("div", { class: "cichy maly" }, `ostatnio ${o.wyslano}${o.ile ? ", " + odmiana(o.ile, "faktura", "faktury", "faktur") : ""}`), o.czeka > 0 && el("div", { class: "cichy maly" }, `czeka: ${odmiana(o.czeka, "faktura", "faktury", "faktur")}`)),
                el("td", {}, el("div", { class: "rzad" }, P.ustawienia && przycisk("Wyślij teraz", () => oknoWyslij(o)), P.ustawienia && przycisk("Zmień", () => oknoOdbiorcy(o)),
                    przycisk("Usuń", async e => {
                        const b = e.currentTarget;
                        if (await zapytaj("Usunąć odbiorcę?", `${o.adres} nie dostanie już niczego z tej pozycji listy.`, "Usuń", "grozny")) zrobTu({ akcja: "rozsylka_usun", id: o.id }, { przy: b });
                    }, "grozny"))))))))];
    const n = R.odbiorcy.length;
    const calosc = el("details", { class: "karta wysylka", open: wysylkaOtwarta || R.odbiorcy.some(o => o.blad), ontoggle: () => { wysylkaOtwarta = calosc.open; } },
        el("summary", {}, el("strong", {}, "Wysyłanie e-mailem"), " ", el("span", { class: "cichy" }, !P.ustawienia ? "skrzynka nieustawiona" : n ? odmiana(n, "odbiorca", "odbiorców", "odbiorców") : "brak odbiorców")),
        !P.ustawienia && el("div", { class: "rzad" }, el("span", {}, "Najpierw ustaw skrzynkę, z której program ma wysyłać."), przycisk("Przejdź do E-mail", () => idz("email"))),
        (P.ustawienia || n > 0) && el("div", { class: "pola" }, lista));
    return calosc;
}

/* ---------- pomoc: opis przycisków każdego działu ---------- */
/* Klucze jak w KARTY. Nazwy muszą być takie same jak na przyciskach i ptaszkach; pilnuje tego tests/test_okno.py */
const POMOC = {};
POMOC.faktury = [
    ["Przyciski u góry", [
        ["Okres raportu", "Miesiąc, dziś, ostatnie 7 dni, od dnia do dnia, rok albo wszystko. Liczy się data przyjęcia faktury w KSeF. Dotyczy raportu Excel, wykazu CSV i e-maila. Lista faktur na dole ma osobny wybór okresu."],
        ["Pliki, których program nie umie odczytać", "Puste albo uszkodzone pliki oraz faktury w innym układzie niż FA, np. PEF z zamówień publicznych. Plik XML zostaje w folderze faktur, ale nie ma go na liście, w raporcie, w wykazie ani w e-mailach, więc trzeba go sprawdzić osobno."],
        ["Pobierz raport Excel", "Tworzy plik Excel za wybrany okres, z zakładkami wersji wybranej obok, i pobiera go na Twój komputer. Kopia zostaje na serwerze w folderze RAPORTY."],
        ["Wersja raportu", "Excel_1, Excel_2 albo Excel_3. Każda ma własny zestaw zakładek, który ustawiasz niżej, w części Zakładki w raporcie Excel. Nazwa wersji jest w nazwie pliku."],
        ["Pobierz wykaz CSV", "Pobiera wykaz odebranych faktur dla księgowości, po jednym wierszu na fakturę. Separator i kodowanie ustawiasz w dziale CSV i PDF. Kolumny są opisane niżej."],
        ["Wyślij e-mailem", "Otwiera okno, w którym wybierasz, co wysłać za okres raportu: sam raport Excel, raport i faktury albo same faktury, w PDF, XML i CSV. Przy raporcie wybierasz jego wersję. W polu Do kogo są podpowiedziane osoby, które mają tę wersję na liście odbiorców, i możesz je zmienić. Nic nie wychodzi, dopóki nie naciśniesz Wyślij."]]],
    ["Kolumny w wykazie CSV", [
        ["Skąd są dane", "Wszystko pochodzi z faktury. Gdy wystawca czegoś nie podał, pole jest puste. Kwoty są w walucie faktury."],
        ["Typ_Dokumentu", "FV zwykła faktura, KOR korekta, ZAL zaliczkowa, ROZ rozliczeniowa, UPR uproszczona, KOR_ZAL i KOR_ROZ korekta zaliczkowej i rozliczeniowej. Przy korekcie są też numer i numer KSeF faktury korygowanej."],
        ["Data_Sprzedazy", "Pusta, gdy wystawca nie podał innej niż data wystawienia. Gdy faktura podaje okres, są obie daty."],
        ["Netto i VAT według stawek", "Zawsze są 23, 8, 5, 0, ZW (zwolnione) i NP (poza krajem). Dalsze pojawiają się tylko, gdy są na którejś fakturze: OO odwrotne obciążenie, MARZA, 0_WDT, 0_EKSPORT, NP_UE usługi dla firm z UE, TAXI, OSS. Suma stawek równa się Brutto. Gdy na fakturze tak nie jest, np. na uproszczonej bez rozbicia, program podaje jej numer po pobraniu wykazu."],
        ["Kurs_Waluty", "Kurs wpisany na fakturze. Program nie pobiera kursów z NBP."],
        ["Kody_GTU i Procedury_JPK", "Oznaczenia, które wpisał wystawca, np. GTU_06, MPP, TP. Na fakturach zakupu często ich nie ma."],
        ["Opis", "Nazwy towarów i usług z faktury, rozdzielone kreską. Długa lista jest skrócona."],
        ["Forma_i_Status_Platnosci", "Np. „Przelew / Do zapłaty”. Status wynika z faktury tak samo jak na liście. Program nie widzi przelewów."]]],
    ["Zakładki w raporcie Excel", [
        ["Zakładki w raporcie Excel", "Kliknięcie tego napisu rozwija tabelę z ptaszkami. Każda kolumna to jedna wersja raportu. W każdej musi być zaznaczona co najmniej jedna zakładka."],
        ["Zapisz zakładki", "Zapisuje ptaszki we wszystkich trzech wersjach. Od tej chwili dotyczą też raportów wysyłanych e-mailem. Pobierz raport Excel i Wyślij e-mailem same zapisują zmiany."],
        ["Zestawienie", "Jeden wiersz na fakturę, z dostawcą, kategorią kosztu, kwotami, terminem i statusem. Pod spodem sumy według kategorii i statusu."],
        ["Anty-scam", "Faktury, które znalazł filtr Anty-scam, z powodem przy każdej. Bez tych, które wystawca oznaczył jako opłacone, i bez sprawdzonych. Tylko faktury z wybranego okresu raportu. Z wcześniejszymi program je porównuje, ale ich tu nie pokazuje."],
        ["Biała lista VAT", "Program pyta Wykaz podatników VAT Ministerstwa Finansów o sprzedawców z faktur z okresu raportu. Widać, czy firma jest dziś czynnym podatnikiem VAT i czy rachunek z faktury jest w wykazie przy tej firmie. UWAGA: wyjaśnij to przed przelewem. NIE SPRAWDZONO: serwis nie odpowiedział, pobierz raport później. Rachunków zagranicznych i rachunków faktora program nie ocenia. Wysyła tylko NIP sprzedawcy, a czasem też jego rachunek z faktury. Odpowiedzi pamięta do końca dnia."],
        ["Podsumowanie", "Liczba faktur, sumy w PLN i według walut, kwoty po terminie i na najbliższe 7 dni."],
        ["Odebrane", "Pełny wykaz: daty, kwoty według stawek VAT, przeliczenie na PLN, forma płatności i rachunek. Pod spodem sumy."],
        ["Stawki VAT", "Netto i VAT według stawek, razem i w każdym miesiącu. To suma z faktur, a nie kwota do odliczenia."],
        ["Dostawcy", "Obrót, udział w zakupach, średnia i ostatnia faktura każdego dostawcy."],
        ["Alerty", "Dostawcy, od których dawno nic nie przyszło albo kupujesz u nich dużo mniej. Liczone z całego archiwum. Liczbę dni i procent zmieniasz pod tabelą, wspólnie dla wszystkich wersji."],
        ["Terminy płatności", "Kwoty do zapłaty według dni do terminu i miesięcy oraz lista faktur. Program nie widzi przelewów, więc opłacone są tylko faktury, które tak oznaczył wystawca."],
        ["Przelewy", "Dane do przelewów z faktur z wybranego okresu, od najbliższego terminu: odbiorca, rachunek, kwota i tytuł. Tytułem jest numer KSeF, bo od 1 stycznia 2027 podaje go czynny podatnik VAT, gdy płaci innemu czynnemu podatnikowi VAT. Przy fakturze z ostrzeżeniem Anty-scam jest powód. Program nie widzi przelewów z banku, więc sprawdź, czy faktura nie jest już opłacona. Niżej, w części Do wyjaśnienia, nie do przelewu, są nadpłaty, kwoty na minus, faktury zaliczkowe bez kwoty do zapłaty i faktury z inną formą płatności."],
        ["Metody płatności", "Przelew, gotówka, karta i inne, tak jak wpisano na fakturze."],
        ["Korekty", "Lista korekt z przyczyną oraz numerami KSeF korekty i faktury korygowanej."]]],
    ["Raporty zapisywane na serwerze", [
        ["Raporty zapisywane na serwerze", "Kliknięcie tego napisu rozwija albo zwija harmonogram i listę najnowszych raportów. Pliki są w folderze RAPORTY, który widać też w udziale sieciowym."],
        ["Dodaj harmonogram", "Program sam zapisze raport Excel w folderze RAPORTY, bez wysyłania e-mailem. Wybierasz wersję raportu, jak często, godzinę i okres. Harmonogramów może być kilka, np. dzienny i miesięczny. Tuż przed raportem program odbiera nowe faktury z KSeF. Usługa musi działać, a w nowej firmie raporty zaczynają się po pierwszym odbiorze faktur."],
        ["Bieżący miesiąc", "Od pierwszego dnia miesiąca do chwili zapisania raportu. Pierwszego dnia miesiąca raport obejmuje cały poprzedni miesiąc."],
        ["Dzień raportu, Poprzedni dzień, Ostatnie 7 dni", "Raport tylko z tych dni. Liczy się data przyjęcia faktury w KSeF, tak jak w okresie u góry. Ostatnie 7 dni to pełne dni przed dniem raportu."],
        ["Dodatkowy raport", "Gdy faktura przyszła po raporcie, a należy do okresu, który już się skończył, program sam zapisuje raport za tamten okres jeszcze raz, z tą fakturą. Tak samo jest z końcówką miesiąca i z dniami, w których serwer był wyłączony. Każda faktura odebrana po dodaniu harmonogramu trafia więc do któregoś raportu, a przy okresie, który jeszcze trwa, do następnego."],
        ["Następny i ostatnio", "Kiedy powstanie następny raport i za jaki okres oraz kiedy zapisano poprzedni. Gdy serwer był wyłączony, raport z ostatniego terminu powstaje po włączeniu."],
        ["Nie powstał", "Przyczyna, dla której raportu nie zapisano. Program ponawia co 15 minut, a po 5 próbach co 6 godzin."],
        ["Najnowsze raporty", "Pliki z folderu RAPORTY od najnowszego: nazwa, okres, data i godzina utworzenia. Są tu raporty z harmonogramu, pobrane w oknie i wysłane e-mailem oraz wykazy CSV."],
        ["Ścieżka do katalogu", "Adres folderu z raportami w sieci. Wpisany w pasku adresu Eksploratora Windows otwiera ten folder. Kliknięcie zaznacza całą ścieżkę. Windows może zapytać o nazwę i hasło do udziału."]]],
    ["Wysyłanie e-mailem", [
        ["Wysyłanie e-mailem", "Kliknięcie tego napisu rozwija albo zwija listę odbiorców. Skrzynkę, z której wszystko wychodzi, ustawiasz w dziale E-mail."],
        ["Przejdź do E-mail", "Widoczny, gdy skrzynka nie jest jeszcze ustawiona."],
        ["Dodaj odbiorcę", "Otwiera okno, w którym wpisujesz adres, wybierasz, co wysłać, zaznaczasz pliki i termin. Każdy odbiorca ma własne ustawienia i dostaje osobny e-mail. Ten sam adres może być na liście kilka razy, np. z raportem co miesiąc i z fakturami od razu."],
        ["Co wysłać", "Sam raport Excel, raport i faktury albo same faktury."],
        ["Wersja raportu Excel", "Którą wersję dostaje ten odbiorca: Excel_1, Excel_2 albo Excel_3. Pod wyborem widać jej zakładki. Dzięki temu np. księgowość i szef dostają różne raporty."],
        ["PDF", "Faktura do czytania i wydruku, z kodem QR."],
        ["XML", "Oryginalny plik faktury z KSeF, np. do wczytania w programie księgowym."],
        ["CSV", "Pozycje faktury w tabeli, do Excela. Separator i kodowanie ustawiasz w dziale CSV i PDF."],
        ["Kiedy wysyłać", "Codziennie, co tydzień, co miesiąc albo tylko ręcznie. Same faktury mogą też wychodzić od razu po odebraniu (do kilku minut). Usługa musi działać."],
        ["Okres raportu", "Z jakich dni ten odbiorca dostaje raport, niezależnie od okresu u góry i od innych odbiorców. Bieżący miesiąc pierwszego dnia miesiąca obejmuje cały poprzedni, a bieżący rok 1 stycznia cały poprzedni rok. Liczy się data przyjęcia faktury w KSeF."],
        ["Od dnia do dnia", "Stały okres, np. cały kwartał. Raport obejmuje te same dni za każdym razem, dopóki ich nie zmienisz."],
        ["Dodatkowy raport", "Gdy faktura przyszła po raporcie, a należy do jego okresu, który już się skończył, przychodzi też raport za tamte dni albo miesiąc. Nie dotyczy to stałego okresu i wszystkich faktur, bo tam obejmie ją następny raport."],
        ["Które faktury", "Każda faktura wychodzi do odbiorcy sama tylko raz. Gdy ktoś dostaje same faktury, a nic nowego nie przybyło, e-mail nie wychodzi. Raport wychodzi zawsze."],
        ["Wyślij teraz", "Wysyła od razu. Przy raporcie podpowiedziany jest okres ustawiony u odbiorcy, możesz wybrać inny. Przy samych fakturach wybierasz te, których odbiorca jeszcze nie dostał, albo wszystkie z okresu, także sprzed dodania odbiorcy."],
        ["Zmień", "Zmienia adres, zawartość, okres raportu, pliki albo termin. Gdy wybierzesz dłuższy okres, starsze faktury nie wyjdą same, są tylko w raporcie. Wyślesz je przyciskiem Wyślij teraz."],
        ["Usuń", "Usuwa odbiorcę z listy. Faktury i e-maile już wysłane zostają."],
        ["Więcej niż 10 faktur", "W jednym e-mailu przychodzą jako jeden plik ZIP. Bardzo duże wysyłki program dzieli na kilka e-maili."],
        ["Gdy poczta nie działa", "Program ponawia co 15 minut, a po 5 próbach co 6 godzin. Wysyła wtedy tylko to, co jeszcze nie wyszło. Przyczynę widać przy odbiorcy."]]],
    ["Lista faktur na dole", [
        ["Pokaż faktury", "Wybór okresu samej listy, taki sam jak u góry. Nie zmienia raportu. Liczy się data przyjęcia faktury w KSeF."],
        ["Brak (nie pokazuj)", "Wyłącza listę faktur. Faktury nadal są w raporcie. Program zapamięta ten wybór w Twojej przeglądarce."],
        ["Pokaż kolejne", "Lista pokazuje 20 najnowszych faktur. Przycisk dokłada następne 20."],
        ["Kategoria kosztu", "Wybierasz ją z listy. Program zapamięta ją dla dostawcy i wpisze też przy jego następnych fakturach. Gdy zmieniasz kategorię, zapyta, czy dla całego dostawcy, czy tylko dla tej faktury. W raporcie Excel jest w zakładce Zestawienie."],
        ["Kategorie kosztów", "Lista kategorii do wyboru. Możesz dopisać własne, zmienić albo usunąć."],
        ["Zapisz listę", "Zapisuje kategorie wpisane w oknie, każda w osobnej linii."],
        ["Wszystkie faktury tego dostawcy", "Nowa kategoria obejmie wszystkie jego faktury, także przyszłe."],
        ["Tylko ta faktura", "Nowa kategoria dotyczy jednej faktury, a przy pozostałych nic się nie zmienia."],
        ["Status", "Wynika z faktury i nie można go zmienić. Opłacona: wystawca zaznaczył na fakturze, że jest zapłacona, albo wpisał nadpłatę. Do zapłaty: faktura ma termin płatności, a nie ma takiego oznaczenia. Puste pole: faktura nie podaje ani terminu, ani zapłaty, albo jej kwota to 0. Program nie widzi Twoich przelewów."],
        ["Termin płatności", "Data z faktury. Przy fakturze do zapłaty widać, ile dni zostało albo ile minęło po terminie."],
        ["Nowa firma, Zmiana NIP, Zmiana konta, Możliwy duplikat, Kwota lub opis", "Fakturę znalazł filtr Anty-scam, a „Pokaż powód” mówi dlaczego. Sprawdź ją, zanim zapłacisz: zadzwoń na numer, który już znasz, nie na numer z faktury."],
        ["Pokaż powód", "Otwiera okno z powodem ostrzeżenia i przyciskiem Sprawdzone."],
        ["Sprawdzone", "Kliknij, gdy wiesz, że faktura jest w porządku. Zniknie z ostrzeżeń i z arkusza Anty-scam, a jej NIP, konto i rodzaj opisu program uzna za właściwe dla tej firmy."],
        ["Cofnij sprawdzenie", "Przywraca ostrzeżenia, gdy kliknięto Sprawdzone przez pomyłkę."],
        ["NIEZGODNA", "Plik na serwerze różni się od faktury w KSeF, mógł zostać zmieniony."],
        ["bez skrótu KSeF", "Brakuje danych z KSeF do porównania, więc zgodności nie sprawdzono."]]]
];
POMOC.antyscam = [
    ["Jak to działa", [
        ["Filtr Anty-scam", "Tu ustawiasz, czego program ma szukać. Porównuje niezapłacone faktury z wcześniejszymi. Ostrzeżenie nie znaczy, że faktura jest fałszywa, tylko że warto ją sprawdzić przed przelewem."],
        ["Gdzie jest wynik", "W raporcie Excel z działu Faktury i raport, w zakładce Anty-scam, gdy jest zaznaczona w danej wersji raportu: znalezione faktury z okresu raportu, każda z powodem. W zakładkach Zestawienie i Przelewy takie pozycje są jasnopomarańczowe. Ostrzeżenia, także przy fakturach z innych miesięcy, widać na liście w dziale Faktury i raport: „Pokaż powód”, a potem „Sprawdzone”."],
        ["znaleziono", "Ile niezapłaconych faktur spełnia dany warunek. Jedna faktura może spełniać kilka."]]],
    ["Czego szuka", [
        ["Nowe firmy", "Między pierwszą a ostatnią fakturą tej firmy w programie jest mniej niż 30 dni i nie kliknięto przy niej „Sprawdzone”."],
        ["Zmiana NIP istniejącej firmy", "Firma o tej samej nazwie albo z tym samym kontem miała wcześniej inny NIP. Dopisek „sp. z o.o.” i wielkość liter nie mają znaczenia."],
        ["Podmiana konta bankowego istniejącej firmy", "Rachunek na fakturze jest inny niż na pierwszej fakturze tej firmy i nie był jeszcze sprawdzony. Ostrzeżenie zostaje także przy następnych fakturach, dopóki nie klikniesz „Sprawdzone”."],
        ["Możliwy duplikat", "Dwie faktury tego samego sprzedawcy mają ten sam numer i kwotę, ale inne numery KSeF. Zdarza się to rzadko, bo KSeF sam odrzuca fakturę z identycznym numerem. Przepuszcza ją, gdy numer jest zapisany trochę inaczej, np. 21/2026/12 i 21-2026-12. Ostrzeżenie jest przy późniejszej. Obie zostają w raporcie i wykazie CSV, dlatego poproś sprzedawcę o korektę jednej z nich."],
        ["Podejrzane kwoty i opisy", "Kwota dużo większa niż zwykle u tej firmy (gdy są co najmniej 3 wcześniejsze faktury), wysoka kwota po raz pierwszy, ten sam numer z inną kwotą, ta sama kwota i data po raz drugi, brak opisu, opis w rodzaju „usługa”, adres strony albo podejrzany zwrot. Bez korekt."],
        ["Podejrzany zwrot w opisie", "Powód mówi też, gdy na fakturze nie ma numeru umowy, zamówienia ani okresu, i gdy ta firma nie miała wcześniej takich pozycji. Ogólnikowe usługi z numerem umowy albo zamówienia nie są zgłaszane. Po kliknięciu „Sprawdzone” ta sama grupa u tej firmy już nie ostrzega."],
        ["Literówki i branża", "Dziwny język program rozpoznaje tylko po zwrotach z listy. Branży firmy nie ma na fakturze, więc porównuje opis z jej wcześniejszymi fakturami."],
        ["Czego program nie sprawdza", "Filtr nie pyta żadnych baz. Status VAT i rachunek w wykazie Ministerstwa Finansów sprawdza osobna zakładka raportu Excel, Biała lista VAT. Zmianę NIP i konta widzi tylko wtedy, gdy ma wcześniejszą fakturę tej firmy."]]],
    ["Ustawienia i przyciski", [
        ["Sprawdzaj faktury z okresu", "Przy tysiącach faktur filtr i raport liczą się długo. Krótszy okres to skraca. Nowe firmy program nadal rozpoznaje po całym archiwum, a NIP i konto porównuje też z najstarszą fakturą każdej firmy (konto z najstarszą, na której było). Starsze faktury, także niezapłacone, nie mają ostrzeżeń. Powtórzenia faktury sprzed okresu program może nie zauważyć, a zwykłą kwotę firmy liczy wtedy z faktur z okresu."],
        ["razy większa niż zwykle", "Zwykła kwota to środkowa z wcześniejszych faktur tej firmy w tej samej walucie."],
        ["pierwszej fakturze firmy na kwotę od", "Ostrzega, gdy firma pierwszy raz wystawia fakturę na taką kwotę brutto albo większą. 0 wyłącza to sprawdzanie."],
        ["Podejrzane opisy", "Zwroty w grupach: rejestry i urzędy, usługi IT i domeny, ogólnikowe usługi, presja czasu, dziwny język i inne. Kliknij grupę, aby dopisać własne albo usunąć te, które u Ciebie są normalne. Raport pokazuje, która grupa zadziałała."],
        ["Zapisz filtr", "Zapisuje ustawienia i liczy wynik od nowa. Działają też w raportach wysyłanych e-mailem."],
        ["Znam dotychczasowe firmy", "Widoczny, gdy program działa krócej niż 30 dni i wszyscy są dla niego nowi. Uznaje firmy, od których masz już faktury, za znane. Nie dotyczy firm ze zmienionym NIP."]]]
];
POMOC.start = [
    ["Odbiór z KSeF", [
        ["Odbierz teraz", "Pobiera z KSeF nowe faktury zakupu, bez czekania na ustaloną godzinę. Faktura pojawia się kilka minut po przyjęciu przez KSeF. Ten program niczego do KSeF nie wysyła."],
        ["Ostatni odbiór", "Kiedy program ostatnio odebrał faktury bez błędu, sam albo po naciśnięciu przycisku."],
        ["Następny odbiór", "Gdy serwer był o tej godzinie wyłączony, program nadrabia odbiór zaraz po włączeniu."],
        ["Odbiór faktur się nie udał", "Czerwony pasek u góry z przyczyną. Przy awarii internetu albo KSeF program ponawia po 15, 30, 60 i 120 minutach, a potem o zwykłej godzinie. Pasek znika po udanym odbiorze."],
        ["Faktury, które trzeba pobrać jeszcze raz", "KSeF nie wydał tych faktur, wydał uszkodzone albo plik na serwerze się zepsuł. Pozostałe faktury są odbierane normalnie, a te program pobiera ponownie przy każdym odbiorze."],
        ["Dokończenie odbioru", "Widoczne, gdy faktur jest dużo. KSeF pozwala pobrać około 60 na godzinę, więc resztę usługa pobierze sama o podanej godzinie."],
        ["Przebieg ostatniego odbioru", "Pojawia się po odbiorze i pokazuje pobrane faktury."]]],
    ["Ten miesiąc", [
        ["Zobacz faktury", "Przechodzi do działu Faktury i raport."],
        ["Wolne miejsce", "Ile miejsca zostało na dysku z fakturami. „Mało” oznacza mniej niż 1 GB."]]],
    ["Przyciski w ostrzeżeniach u góry", [
        ["Dodaj firmę", "Widoczny, gdy w programie nie ma jeszcze firmy."],
        ["Przejdź do firm", "Widoczny, gdy na serwerze są firmy z pełnej wersji, ale żadna nie jest wybrana."],
        ["Przejdź do logowania", "Widoczny, gdy firma nie ma tokenu ani certyfikatu KSeF albo certyfikat traci ważność w ciągu 30 dni."],
        ["Uruchom usługę", "Widoczny, gdy usługa nie działa. Bez niej faktury nie są pobierane same o ustalonych godzinach."],
        ["Sprawdź wysyłanie", "Widoczny, gdy raport albo faktury do któregoś odbiorcy nie wyszły e-mailem."],
        ["Przejdź do Backup", "Widoczny, gdy ostatnia synchronizacja się nie udała albo żadna nie jest ustawiona po starszej wersji."]]]
];
POMOC.firmy = [
    ["Firma", [
        ["Dodaj firmę", "Otwiera formularz: NIP, nazwa i adres. Ta wersja programu obsługuje jedną firmę."],
        ["Import", "Przechodzi do działu Kopia i import, gdzie wczytasz firmę z tokenem z zapisanej kopii."],
        ["Edytuj", "Zmienia nazwę i adres. Aby zmienić NIP, usuń firmę i dodaj nową."],
        ["Usuń", "Usuwa z programu firmę, jej token i certyfikat. Faktury zostają w folderze."]]],
    ["Logowanie do KSeF", [
        ["Token i Certyfikat", "Możesz zapisać oba. Program loguje się tym, który jest zaznaczony, a drugi czeka jako zapas. Sam się nie przełącza: gdy wybrany przestanie działać, zaznacz drugi."],
        ["Zapisz wybór", "Widoczny, gdy są zapisane token i certyfikat. Zmienia sposób logowania i od razu go sprawdza."],
        ["Sprawdź logowanie", "Próbuje zalogować się do KSeF zapisanym wyborem. Nie pobiera faktur."],
        ["Dodaj token", "Otwiera okno do wklejenia tokenu KSeF. Wystarczy token z prawem do przeglądania faktur."],
        ["Zmień token", "Zastępuje zapisany token nowym, np. gdy stary wygasł."],
        ["Dodaj certyfikat", "Otwiera okno do wczytania plików .crt i .key z Aplikacji Podatnika KSeF. Program zapisze certyfikat i zacznie go używać dopiero po udanym logowaniu."],
        ["Zmień certyfikat", "Zastępuje zapisany certyfikat nowym. Certyfikat KSeF jest ważny najwyżej 2 lata, a 30 dni przed końcem program przypomni o tym w dziale Start."],
        ["Usuń certyfikat", "Usuwa certyfikat i klucz z programu. W KSeF certyfikat pozostaje ważny, unieważnisz go w Aplikacji Podatnika."]]],
    ["W oknie certyfikatu", [
        ["Certyfikat (plik .crt)", "Do pobrania w Aplikacji Podatnika KSeF, w dziale Certyfikaty. Musi mieć przeznaczenie „Uwierzytelnienie w systemie KSeF”. Certyfikat do trybu offline nie służy do logowania i program go nie przyjmie."],
        ["Klucz (plik .key)", "Zapisuje się na komputerze podczas składania wniosku. Nie da się go pobrać drugi raz: gdy zginie, złóż nowy wniosek."],
        ["Hasło do klucza", "Ustawione we wniosku o certyfikat. Program go nie zapisuje. Klucz zostaje na serwerze, w pliku, do którego ma dostęp tylko program."],
        ["Czyj może być certyfikat", "Firmy albo osoby. Osoba musi mieć w KSeF uprawnienie do przeglądania faktur tej firmy, inaczej KSeF odmówi logowania."]]],
    ["Pozostałe firmy na serwerze", [
        ["Odbieraj dla tej firmy", "Widoczne, gdy wcześniej działała tu pełna wersja programu z kilkoma firmami. Program zaczyna odbierać faktury wybranej firmy, a poprzednia zostaje na liście, z danymi i tokenem."]]],
    ["W oknie firmy i tokenu", [
        ["Utwórz certyfikat testowy", "Tylko w środowisku testowym. To co innego niż certyfikat KSeF: służy tylko do tego, żeby pobrać testowy token jednym przyciskiem."],
        ["Pobierz token z KSeF", "Tylko w środowisku testowym, gdy firma ma certyfikat testowy. KSeF wydaje token, a program go zapisuje."],
        ["Pokaż token", "Odsłania wpisywany token, żeby sprawdzić, czy jest cały."],
        ["Po zapisaniu sprawdź logowanie do KSeF", "Program od razu sprawdzi, czy nowy token działa."]]]
];
POMOC.godziny = [
    ["Godziny", [
        ["Odbiór faktur", "O tych godzinach program sam pobiera nowe faktury zakupu."],
        ["Dodaj godzinę", "Dopisuje kolejną godzinę. Możesz ustawić ich kilka."],
        ["×", "Usuwa godzinę z listy. Gdy nie ma żadnej, program sam niczego nie pobiera."],
        ["Pierwszy odbiór: ile dni wstecz", "Z ilu ostatnich dni pobrać faktury za pierwszym razem. Potem program pobiera tylko nowe."],
        ["Zapisz godziny", "Zapisuje zmiany. Bez tego nowe godziny nie zadziałają."]]],
    ["Środowisko KSeF", [
        ["Testowe", "Do prób. Faktury nie są prawdziwe."],
        ["Demo (przedprodukcyjne)", "Próby w warunkach jak na produkcji, także bez prawdziwych faktur."],
        ["Produkcja", "Prawdziwe faktury Twojej firmy."],
        ["Zmień środowisko", "Zapisuje wybór. Każde środowisko ma osobne faktury, token, certyfikat i postęp odbioru, więc próby nie mieszają się z prawdziwymi danymi. Po powrocie do poprzedniego środowiska wszystko jest jak przedtem."]]]
];
POMOC.email = [
    ["Skrzynka do wysyłania", [
        ["Adres skrzynki", "Twój adres e-mail. Program sam rozpozna popularne poczty."],
        ["Poczta", "Dostawca skrzynki. Przy „Inna skrzynka” wpisujesz też serwer i login."],
        ["Port", "Zwykle 465. Jeśli sieć go blokuje, wpisz 587."],
        ["Hasło do skrzynki", "Często potrzebne jest osobne hasło dla programów pocztowych, podpowiedź jest pod polem Poczta. W Gmailu zawsze: hasło do aplikacji, 16 liter."],
        ["Zapisz i wyślij próbną", "Zapisuje skrzynkę i wysyła wiadomość próbną na jej własny adres."],
        ["Tylko zapisz", "Zapisuje bez wysyłania czegokolwiek."],
        ["Usuń skrzynkę", "Usuwa z programu adres, serwer i hasło. Sama skrzynka, faktury i lista odbiorców zostają, ale bez skrzynki nic nie wychodzi."]]]
];
POMOC.pliki = [
    ["Pliki CSV i PDF", [
        ["Separator i kwoty", "Średnik wybierz dla polskiego Excela, przecinek dla programów, które importują standardowy CSV."],
        ["Kodowanie", "UTF-8 pasuje do większości programów. Windows-1250 wybierz, gdy starszy program źle pokazuje polskie znaki."],
        ["Znacznik BOM", "Dzięki niemu Excel poprawnie pokazuje polskie znaki w plikach UTF-8."],
        ["Dodatkowe kolumny w plikach pojedynczych faktur", "Dopisuje sumy, dane o płatności i rachunek bankowy."],
        ["Twórz PDF faktur", "Obok plików XML powstają czytelne pliki PDF."],
        ["Przelicz też istniejące pliki CSV", "Po zapisaniu program utworzy od nowa także starsze pliki CSV, według nowych ustawień."],
        ["Zapisz", "Zapisuje te ustawienia."]]]
];
POMOC.kopia = [
    ["Import", [
        ["Import", "Przycisk nad listą otwiera wybór pliku z komputera, a przycisk przy pliku wczytuje plik z folderu. Najpierw zobaczysz, co jest w środku. Zmiany nastąpią dopiero po naciśnięciu „Importuj”."],
        ["Usuń", "Kasuje plik z folderu. Tego nie można cofnąć."]]],
    ["W oknie importu", [
        ["Nadpisz firmę, jeśli już jest w programie", "Zaznaczone: dane, token i certyfikat z pliku zastąpią obecne. Odznaczone: firma w programie zostanie bez zmian."],
        ["Wczytaj też ustawienia", "Przy kopii .konf wczytuje także godziny, ustawienia CSV i środowisko."]]],
    ["Kopia zapasowa", [
        ["Zapisz kopię", "Zapisuje firmę, token, certyfikat i ustawienia w pliku .konf zaszyfrowanym hasłem. Bez hasła kopii nie da się odczytać. Faktur w niej nie ma."]]]
];
POMOC.backup = [
    ["Synchronizacja", [
        ["Synchronizacja z NAS", "Utrzymuje na NAS taki sam folder ksef_odebrane jak na serwerze, z całą zawartością. Kopiuje tylko pliki nowe i zmienione, każdy sprawdza po zapisie."],
        ["Synchronizacja z dyskiem USB", "To samo na dysku USB. Obie synchronizacje są niezależne i mogą działać razem."],
        ["W którą stronę", "Tylko z serwera na NAS albo dysk. Pliki usunięte na serwerze zostają w kopii. Plik zmieniony w kopii wróci do wersji z serwera."],
        ["Jak często synchronizować", "Tylko ręcznie, co godzinę albo codziennie. Gdy NAS nie odpowiada albo dysku nie ma, program próbuje ponownie i pokazuje błąd."],
        ["Synchronizuj teraz", "Zapisuje zmiany w formularzu i od razu kopiuje to, czego brakuje."],
        ["Zapisz i sprawdź", "Zapisuje ustawienia i od razu próbuje zapisać mały plik w wybranym miejscu."],
        ["Przerwij", "Zatrzymuje trwającą synchronizację. Skopiowane już pliki zostają."],
        ["Odśwież dyski", "Szuka jeszcze raz podłączonych dysków USB."],
        ["Wyłącz synchronizację", "Usuwa jej ustawienia z programu. Skopiowane pliki zostają."]]],
    ["Odzyskiwanie", [
        ["Przywróć faktury", "Dogrywa na serwer faktury i raporty, które są na NAS albo dysku, a na serwerze ich brakuje. Naprawia też faktury, które na serwerze są puste albo uszkodzone, a w kopii dobre. Innych istniejących plików nie zmienia."],
        ["Uszkodzone pliki na serwerze", "Gdy faktura na serwerze jest uszkodzona, a w kopii dobra, synchronizacja zostawia dobrą kopię i pokazuje ostrzeżenie. Naciśnij wtedy Przywróć faktury."],
        ["Stare kopie ZIP", "Otwórz plik ZIP w Windows i skopiuj z niego foldery ODEBRANE_ZAKUP i RAPORTY do folderu ksef_odebrane na NAS albo dysku. Potem naciśnij Przywróć faktury."],
        ["Firma, token, certyfikat i ustawienia", "Zapisujesz je i wczytujesz w dziale Kopia i import."]]]
];
POMOC.usluga = [
    ["Usługa w tle", [
        ["Uruchom ponownie", "Zatrzymuje i od razu włącza usługę. Przydatne, gdy coś się zawiesiło."],
        ["Uruchom", "Włącza usługę, gdy nie działa."],
        ["Zatrzymaj", "Wyłącza usługę. Faktury nie będą same odbierane i nic samo nie wyjdzie e-mailem. Przyciski w dziale Start nadal działają."]]],
    ["Miejsce na faktury", [
        ["Przenieś folder", "Przenosi folder ksef_odebrane na wybrany dysk. Program kopiuje pliki, sprawdza każdy na nowym dysku i dopiero wtedy się przełącza. Na ten czas usługa staje. Dysk nie jest formatowany, a adres folderu w sieci się nie zmienia."],
        ["Odśwież dyski", "Sprawdza jeszcze raz, jakie dyski są podłączone do serwera."],
        ["Przerwij", "Przerywa przenoszenie. Faktury zostają tam, gdzie były."],
        ["Usuń stary folder", "Zwalnia miejsce na dysku systemowym po przeniesieniu. Program sprawdza najpierw, czy wszystkie faktury ze starego folderu są w obecnym."]]],
    ["Dziennik", [
        ["Odśwież", "Wczytuje najnowsze wpisy. Widać ostatnie 200 wierszy, najnowsze są na dole."]]]
];
const oknoPomocy = () => okno("Pomoc: " + KARTY.find(([id]) => id === karta)[1], el("div", { class: "pomoc", tabIndex: 0, role: "region", "aria-label": "Opis przycisków" },
    POMOC[karta].map(([tytul, l]) => el("section", {}, el("h3", {}, tytul), el("dl", {}, l.map(([n, o]) => [el("dt", {}, n), el("dd", {}, o)]))))),
{ zapis: "Zamknij", anuluj: null, zapisz: () => true });

/* ---------- widoki ---------- */
const stanUslugi = () => znak("Usługa " + S.usluga, S.usluga === "działa" ? "dobrze" : S.usluga === "BŁĄD" ? "zle" : "uwaga");

function gora() {
    $("gora").replaceChildren(el("h1", {}, S ? S.wersja : "Free"),
        ...(S ? [znak("Środowisko: " + NAZWY_SRODOWISK[S.srodowisko], S.srodowisko === "prod" ? "zle" : ""), stanUslugi(), przycisk("Pomoc", oknoPomocy, "pomocnik")] : []));
    $("karty").replaceChildren(...(S ? KARTY.map(([id, nazwa]) =>
        el("button", { type: "button", "aria-current": karta === id ? "page" : null, onclick: () => idz(id) }, nazwa)) : []));
}
let szkiceMiejsc = {};      // niezapisane zmiany w dziale Backup, żeby odświeżenie okna ich nie cofnęło
function idz(id) { karta = id; cockpit.location.go([id]); rysuj(); }

function rysuj() {
    if (karta !== "backup") szkiceMiejsc = {};
    gora();
    pilnujFolderu();
    pilnujKopii();
    if (S) $("tresc").replaceChildren(...[WIDOKI[karta]()].flat().filter(Boolean));
}

/* ---------- Backup: synchronizacja z NAS i z dyskiem USB ---------- */
const UZUPELNIJ = "Najpierw uzupełnij zaznaczone pole. Synchronizacja jeszcze nie ruszyła.";
const PRACE = { "synchronizacja z NAS": B => B.sync.nas, "synchronizacja z USB": B => B.sync.usb, "migracja folderu": () => S.nosnik };
const kartaPracy = co => co === "migracja folderu" ? "usluga" : "backup";
const opcjeListy = (l, w) => l.map(([v, t]) => el("option", { value: v, selected: String(v) === String(w) }, t));
function polaUsb(zapisany, opis) {
    const lista = S.backup.dyski.map(d => [d.uuid, d.opis]);
    if (zapisany && !lista.some(([v]) => v === zapisany.uuid)) lista.unshift([zapisany.uuid, `${zapisany.opis} (niepodłączony)`]);
    const usb = el("select", {}, opcjeListy(lista, zapisany?.uuid));
    return { usb, lista, pole: el("div", { class: "pola" }, lista.length ? pole("Dysk", usb, opis)
        : el("div", { class: "pas uwaga" }, "Nie widać dysku USB. Podłącz go do serwera i naciśnij Odśwież dyski. Dysk musi być sformatowany, najlepiej w Windows jako exFAT."),
    el("div", { class: "rzad" }, przycisk("Odśwież dyski", klik({ akcja: "stan" })))) };
}
/* zapisany: NAS tej synchronizacji albo podpowiedź z kopii ustawionej w starszej wersji; hasło do tego samego adresu i loginu serwer już zna */
function polaNas(zapisany) {
    const folder = el("input", { value: zapisany?.folder || "", placeholder: "\\\\192.168.1.20\\kopie", autocomplete: "off", spellcheck: false });
    const login = el("input", { value: zapisany?.login || "", autocomplete: "off", spellcheck: false }), haslo = el("input", { type: "password", autocomplete: "new-password" });
    return { folder, login, haslo, znany: !!zapisany, pole: el("div", { class: "pola" }, pole("Folder na NAS", folder, "Adres taki jak w Eksploratorze Windows. Folder musi być już udostępniony na NAS."), pole("Login do NAS", login),
        pole("Hasło do NAS", haslo, zapisany ? "Hasło jest zapisane. Zostaw puste, jeśli się nie zmieniło." : "Zapisane tylko na serwerze, czyta je tylko administrator.")) };
}
function postepKopii(co) {
    const T = S.backup.trwa, blad = PRACE[co](S.backup).blad;
    if (T && T.co === co) return el("div", { class: "pas dobrze" }, el("span", { class: "czeka", id: "postep-kopii" }, opisPostepu(T)), przycisk("Przerwij", klik({ akcja: "backup_przerwij" })));
    return [blad && el("div", { class: "pas uwaga lamany" }, `Ostatnia próba się nie udała. ${blad}`), T && el("p", { class: "cichy" }, `Teraz trwa ${T.co}. Następną uruchomisz, gdy się skończy.`)];
}
/* karta z jednym miejscem kopii: formularz, stan i przycisk uruchomienia. pola: {nazwa: kontrolka}, zadanie(): wspólne dane akcji */
function kartaMiejsca({ co, tytul, opis, pola, uklad, dane, zapisz, teraz, napis, wylacz, napisWylacz, pytanie, wiersze, dodatki }) {
    const X = PRACE[co](S.backup), u = X.ustawienia, szkic = szkiceMiejsc[co], bylo = JSON.stringify(dane());
    if (szkic) for (const [n, w] of Object.entries(szkic)) if (n !== "usb" || [...pola.usb.options].some(o => o.value === w)) pola[n].value = w;
    const zapis = async przy => {
        const o = await zrob({ ...zapisz, ...dane() }, { przy });
        if (o) delete szkiceMiejsc[co];
        return o;
    };
    const uruchom = async e => {
        const b = e.currentTarget;
        if (!u || JSON.stringify(dane()) !== bylo) {
            if (pola.usb && !pola.usb.value) return komunikat("Najpierw podłącz dysk USB i wybierz go z listy.", "uwaga");
            if (!f.reportValidity()) return komunikat(UZUPELNIJ, "uwaga");
            const o = await zapis(b);
            if (!o || o.ostrzezenie) return;
        }
        zrob(teraz, { przy: b });
    };
    const f = el("form", { class: "karta", onsubmit: e => { e.preventDefault(); zapis(e.submitter); } }, el("h2", {}, tytul), el("p", { class: "cichy" }, opis), postepKopii(co), uklad,
        u && el("dl", {}, wiersze(X)),
        el("div", { class: "rzad" }, !S.backup.trwa && przycisk(napis, uruchom, "glowny"), el("button", { type: "submit" }, "Zapisz i sprawdź"), !S.backup.trwa && u && dodatki,
            u && przycisk(napisWylacz, async e => {
                const b = e.currentTarget;
                if (await zapytaj(...pytanie, "Wyłącz", "grozny") && await zrob(wylacz, { przy: b })) delete szkiceMiejsc[co];
            }, "grozny")));
    f.addEventListener("input", () => { szkiceMiejsc[co] = Object.fromEntries(Object.entries(pola).map(([n, p]) => [n, p.value])); });
    return f;
}
function kartaSync(cel) {
    const nas = cel === "nas", co = nas ? "synchronizacja z NAS" : "synchronizacja z USB", X = S.backup.sync[cel], u = X.ustawienia;
    const M = nas ? polaNas(u?.nas || S.backup.dawny_nas) : polaUsb(u?.usb, "Pliki trafiają do folderu ksef_odebrane na dysku. Inne pliki na dysku zostają.");
    if (nas) { M.folder.required = M.login.required = true; M.haslo.required = !M.znany; }
    const kiedy = el("select", {}, opcjeListy(Object.entries(S.backup.sync_kiedy), u?.kiedy || "co_godzine")), godz = el("input", { type: "time", required: true, value: u?.godzina || "20:00" });
    const pG = pole("Godzina", godz), ustaw = () => { pG.hidden = kiedy.value !== "codziennie"; };
    const karta = kartaMiejsca({ co, tytul: nas ? "Synchronizacja z NAS" : "Synchronizacja z dyskiem USB",
        opis: `Cały folder ksef_odebrane, z serwera na ${nas ? "NAS" : "dysk"}. Kopiowane są nowe i zmienione pliki, usunięte na serwerze zostają w kopii.`,
        pola: nas ? { folder: M.folder, login: M.login, haslo: M.haslo, kiedy, godz } : { usb: M.usb, kiedy, godz }, uklad: [M.pole, pole("Jak często synchronizować", kiedy), pG],
        dane: () => ({ ...(nas ? { nas: { folder: M.folder.value, login: M.login.value, haslo: M.haslo.value } } : { usb: M.usb.value }), kiedy: kiedy.value, godzina: godz.value }),
        zapisz: { akcja: "sync_zapisz", cel }, teraz: { akcja: "sync_teraz", cel }, napis: "Synchronizuj teraz", wylacz: { akcja: "sync_usun", cel }, napisWylacz: "Wyłącz synchronizację",
        pytanie: ["Wyłączyć synchronizację?", "Program przestanie kopiować folder i zapomni ustawienia. Skopiowane pliki zostaną."],
        wiersze: ({ nastepna, ostatnia: O }) => [el("dt", {}, "Dokąd"), el("dd", { class: "lamany" }, u.gdzie), el("dt", {}, "Następna"), el("dd", {}, nastepna || "tylko ręcznie"),
            el("dt", {}, "Ostatnia udana"), el("dd", {}, O ? `${O.czas}: nowe ${O.nowe}, zmienione ${O.zmienione}, razem ${odmiana(O.pliki, "plik", "pliki", "plików")}` : "jeszcze nie było")],
        dodatki: [przycisk("Przywróć faktury", async e => {
            const b = e.currentTarget;
            if (await zapytaj("Przywrócić faktury?", `Program dogra na serwer faktury i raporty, których na nim brakuje. Źródło: ${u.gdzie}. Plików, które już są na serwerze, nie zmieni.`, "Przywróć", "glowny")) zrob({ akcja: "sync_przywroc", cel }, { przy: b });
        })] });
    kiedy.addEventListener("change", ustaw); ustaw();
    return karta;
}
/* ---------- Usługa: na którym dysku leży ksef_odebrane ---------- */
const ODLACZONY = "Dysk z fakturami jest odłączony od serwera. Podłącz go. Do tego czasu program nie odbiera faktur i niczego nie zapisuje.";
function kartaNosnika() {
    const N = S.nosnik, T = S.backup.trwa, O = N.ostatnia, dobre = N.dyski.filter(d => !d.powod), format = N.dyski.filter(d => d.powod === "format"), kopie = N.dyski.filter(d => d.powod === "kopia");
    const lista = [...(N.osobny ? [["system", "Dysk systemowy"]] : []), ...dobre.map(d => [d.uuid, d.opis])];
    const dysk = el("select", {}, opcjeListy(lista));
    const przenies = async e => {
        const b = e.currentTarget, nazwa = dysk.selectedOptions[0].textContent;
        if (await zapytaj("Przenieść folder z fakturami?", `Nowe miejsce: ${nazwa}. Na czas kopiowania odbiór faktur się zatrzyma. Nie odłączaj wtedy dysku i nie wyłączaj serwera. Dotychczasowe pliki zostaną na swoim miejscu, dopóki ich nie usuniesz.`, "Przenieś", "glowny"))
            zrob({ akcja: "nosnik_przenies", dokad: dysk.value }, { przy: b });
    };
    return kartaEl("Miejsce na faktury",
        !N.podlaczony && el("div", { class: "pas zle" }, el("span", {}, ODLACZONY)), postepKopii("migracja folderu"),
        el("dl", {}, el("dt", {}, "Folder"), el("dd", {}, S.katalog_odebrane), el("dt", {}, "Teraz na"), el("dd", {}, N.podlaczony ? N.gdzie : "odłączonym dysku"),
            S.dysk && [el("dt", {}, "Wolne miejsce"), el("dd", {}, (S.dysk.wolne_mb / 1024).toFixed(1).replace(".", ",") + " GB")],
            O && [el("dt", {}, "Ostatnio przeniesiony"), el("dd", {}, `${O.czas}: ${O.gdzie}, ${odmiana(O.pliki, "plik", "pliki", "plików")}, ${O.rozmiar}`)]),
        !T && N.podlaczony && [lista.length ? pole("Przenieś na", dysk, "Dysk nie będzie formatowany, inne pliki na nim zostaną.")
            : el("p", { class: "cichy" }, format.length || kopie.length ? "Żaden podłączony dysk nie jest jeszcze gotowy na faktury." : "Nie widać innego dysku. Podłącz go do serwera i naciśnij Odśwież dyski."),
        el("div", { class: "rzad" }, lista.length > 0 && przycisk("Przenieś folder", przenies, "glowny"), przycisk("Odśwież dyski", klik({ akcja: "stan" }))),
        kopie.map(d => el("p", { class: "cichy" }, `${d.opis}: służy do synchronizacji. Faktury i ich kopia na jednym dysku zginęłyby razem.`)),
        format.map(d => el("div", { class: "pas uwaga" }, el("div", { class: "lamany" }, el("p", {}, `${d.opis}: ten dysk trzeba najpierw przygotować. Folder faktur wymaga formatu ext4, bo inne nie pamiętają uprawnień do plików.`),
            el("p", {}, "Formatowanie kasuje wszystko z tego dysku. Jeśli nie ma na nim nic potrzebnego, wpisz w terminalu na serwerze:"),
            el("pre", {}, `su -\nmkfs.ext4 -L FAKTURY ${d.urzadzenie}`), el("p", {}, "Potem naciśnij Odśwież dyski."))))],
        !T && N.podlaczony && N.stare.map(n => el("div", { class: "rzad miedzy" }, el("span", { class: "lamany" }, `Stary folder na dysku systemowym: ${n}`), przycisk("Usuń stary folder", async e => {
            const b = e.currentTarget;
            if (await zapytaj("Usunąć stary folder?", `Folder ${n} zniknie z dysku systemowego na stałe. Obecny folder z fakturami zostaje bez zmian.`, "Usuń", "grozny")) zrob({ akcja: "nosnik_usun_stary", nazwa: n }, { przy: b });
        }, "grozny"))));
}

const BEZ_NASTEPCY = "Kopie z datą i godziną, ustawione w starszej wersji, już się nie wykonują. Ustaw synchronizację z NAS albo z dyskiem USB.";

const WIDOKI = {
    start() {
        const f = S.firma, doWysylki = () => { wysylkaOtwarta = true; idz("faktury"); };
        let pas = null;
        const odlaczony = !S.nosnik.podlaczony && el("div", { class: "pas zle" }, el("span", {}, ODLACZONY));
        if (!f && S.inne_firmy.length) pas = ["uwaga", "Wybierz firmę, dla której program ma odbierać faktury.", przycisk("Przejdź do firm", () => idz("firmy"), "glowny")];
        else if (!f) pas = ["uwaga", "Zacznij od dodania firmy oraz jej tokenu albo certyfikatu KSeF.", przycisk("Dodaj firmę", () => oknoFirmy(), "glowny")];
        else if (!f.logowanie) pas = ["uwaga", "Brakuje tokenu albo certyfikatu KSeF. Bez jednego z nich program nie odbierze faktur.", przycisk("Przejdź do logowania", () => idz("firmy"), "glowny")];
        else if (f.logowanie === "certyfikat" && f.certyfikat_ksef.konczy_sie) pas = [f.certyfikat_ksef.wygasl ? "zle" : "uwaga", f.certyfikat_ksef.wygasl ? `Certyfikat KSeF stracił ważność ${f.certyfikat_ksef.wazny_do}. Program nie odbiera faktur. Dodaj nowy albo wybierz token.`
            : `Certyfikat KSeF traci ważność ${f.certyfikat_ksef.wazny_do}. Dodaj nowy, zanim odbiór faktur się zatrzyma.`, przycisk("Przejdź do logowania", () => idz("firmy"), "glowny")];
        else if (S.usluga !== "działa") pas = ["uwaga", `Usługa: ${S.usluga}. Faktury nie są odbierane o ustalonych godzinach.`,
            przycisk("Uruchom usługę", klik({ akcja: "usluga", polecenie: "restart" }), "glowny")];
        const malo = S.dysk && S.dysk.wolne_mb < 1024, O = S.odbior, Z = O.zalegle;
        return [odlaczony,
            O.blad && S.nosnik.podlaczony && el("div", { class: "pas zle" }, el("span", { class: "lamany" }, `Odbiór faktur się nie udał (${O.blad_czas}). ${O.blad} Program spróbuje sam o następnej godzinie odbioru, a przy awarii sieci albo KSeF wcześniej.`)),
            Z.length > 0 && el("div", { class: "pas uwaga" }, el("span", { class: "lamany" }, `Faktury, które trzeba pobrać jeszcze raz: ${Z.length}. ${Z.slice(0, 3).map(x => `${x.numer}: ${x.opis}`).join(" ")}${Z.length > 3 ? " I inne." : ""} Program ponawia to przy każdym odbiorze.`)),
            S.poczta.rozsylka.odbiorcy.filter(o => o.blad).map(o => el("div", { class: "pas uwaga" }, el("span", { class: "lamany" }, `E-mail do ${o.adres} nie wyszedł. ${o.blad}`), przycisk("Sprawdź wysyłanie", doWysylki))),
            !S.backup.trwa && [["Synchronizacja z NAS się nie udała.", S.backup.sync.nas], ["Synchronizacja z USB się nie udała.", S.backup.sync.usb]]
                .filter(([, x]) => x.ustawienia && x.blad).map(([t, x]) => el("div", { class: "pas uwaga" }, el("span", { class: "lamany" }, `${t} ${x.blad}`), przycisk("Przejdź do Backup", () => idz("backup")))),
            S.backup.bez_nastepcy && el("div", { class: "pas uwaga" }, el("span", {}, BEZ_NASTEPCY), przycisk("Przejdź do Backup", () => idz("backup"))),
            pas && el("div", { class: "pas " + pas[0] }, el("span", {}, pas[1]), pas[2]),
            el("div", { class: "dwie" },
                kartaEl("Odbiór z KSeF",
                    el("dl", {}, f && [el("dt", {}, "Firma"), el("dd", {}, `${f.nazwa}, NIP ${f.nip}`)],
                        el("dt", {}, "Ostatni odbiór"), el("dd", {}, S.odbior.ostatni || "jeszcze nie było"),
                        S.odbior.wznowienie && [el("dt", {}, "Dokończenie odbioru"), el("dd", {}, `po ${S.odbior.wznowienie}, limit KSeF`)],
                        el("dt", {}, "Następny odbiór"), el("dd", {}, S.nastepne.odbior || "nie ustawiono")),
                    f && el("div", { class: "rzad" }, przycisk("Odbierz teraz", klik({ akcja: "teraz" }), "glowny"))),
                kartaEl("Ten miesiąc",
                    el("dl", {}, el("dt", {}, "Odebrane faktury"), el("dd", {}, S.ile),
                        el("dt", {}, "Folder faktur"), el("dd", {}, S.katalog_odebrane),
                        S.dysk && el("dt", {}, "Wolne miejsce"), S.dysk && el("dd", {}, (S.dysk.wolne_mb / 1024).toFixed(1).replace(".", ",") + " GB ", malo && znak("mało", "zle"))),
                    el("div", { class: "rzad" }, przycisk("Zobacz faktury", () => idz("faktury"))))),
            ostatniLog && kartaEl("Przebieg ostatniego odbioru", el("pre", {}, ostatniLog))];
    },

    firmy() {
        const f = S.firma, adres = f && [f.adres1, f.adres2].filter(Boolean).join(", ");
        const moja = !f ? kartaEl("Firma i token",
            el("p", { class: "pusto" }, "Nie ma jeszcze firmy. Dodaj ją albo wczytaj z zapisanej kopii."),
            el("div", { class: "rzad" }, przycisk("Dodaj firmę", () => oknoFirmy(), "glowny"), przycisk("Import", () => idz("kopia"))))
            : [kartaEl("Firma",
                el("dl", {}, el("dt", {}, "Nazwa"), el("dd", {}, f.nazwa), el("dt", {}, "NIP"), el("dd", {}, f.nip), adres && [el("dt", {}, "Adres"), el("dd", {}, adres)]),
                el("div", { class: "rzad" }, przycisk("Edytuj", () => oknoFirmy(f)), przycisk("Usuń", async e => {
                    const b = e.currentTarget;
                    if (await zapytaj("Usunąć firmę?", `Z programu znikną dane firmy ${f.nazwa}, jej token i certyfikat. Odebrane faktury zostaną w folderze.`, "Usuń firmę", "grozny"))
                        zrob({ akcja: "firma_usun", nip: f.nip }, { przy: b });
                }, "grozny"))),
            kartaLogowania(f)];
        return [f ? el("div", { class: "dwie" }, moja) : moja,
            S.inne_firmy.length > 0 && kartaEl("Pozostałe firmy na serwerze",
                el("p", {}, "Zostały po pełnej wersji programu. Ta wersja odbiera faktury tylko dla jednej firmy."),
                el("div", { class: "przewijane" }, el("table", {}, el("tbody", {}, S.inne_firmy.map(x => el("tr", {},
                    el("td", {}, el("strong", {}, x.nazwa), el("div", { class: "cichy maly" }, `NIP ${x.nip}`)),
                    el("td", {}, el("div", { class: "rzad" }, przycisk("Odbieraj dla tej firmy", klik({ akcja: "firma_wybierz", nip: x.nip })))))))))) ];
    },

    godziny() {
        const u = S.ustawienia, g = [...u.harmonogram.odbior];
        const lista = el("div", { class: "rzad" });
        const rys = () => lista.replaceChildren(...g.map((h, i) => el("span", { class: "godzina" },
            el("input", { type: "time", value: h, required: true, "aria-label": "Godzina", onchange: e => { g[i] = e.target.value; } }),
            el("button", { type: "button", title: "Usuń godzinę", "aria-label": `Usuń godzinę ${h}`, onclick: () => { g.splice(i, 1); rys(); } }, "×"))),
        g.length ? "" : el("span", { class: "cichy" }, "Brak godzin, program sam niczego nie pobierze."),
        przycisk("Dodaj godzinę", () => { g.push("12:00"); rys(); lista.querySelectorAll("input")[g.length - 1].focus(); }));
        rys();
        const dni = el("input", { type: "number", min: 1, max: 90, required: true, value: u.odbior_dni_wstecz });
        const srod = el("form", { class: "karta", onsubmit: e => {
            e.preventDefault();
            const przy = e.submitter, srodowisko = new FormData(e.target).get("srod");
            if (srodowisko === S.srodowisko) return komunikat("To środowisko już działa.");
            zapytaj("Zmienić środowisko?", `Program przejdzie na: ${NAZWY_SRODOWISK[srodowisko]}. Obecne faktury trafią do folderu ${S.folder}_${S.srodowisko.toUpperCase()} i wrócą, gdy przełączysz program z powrotem. Token i certyfikat są osobne dla każdego środowiska.`, "Zmień", "glowny")
                .then(tak => tak ? zrob({ akcja: "ustawienia", zmiany: { srodowisko } }, { przy }) : null).then(o => { if (!o) rysuj(); });
        } }, el("h2", {}, "Środowisko KSeF"),
        el("fieldset", {}, el("legend", {}, "Z którym KSeF łączy się program"),
            S.srodowiska.map(s => wybor("radio", s, "srod", s === S.srodowisko, NAZWY_SRODOWISK[s] || s,
                { test: "Do prób. Faktury nie są prawdziwe.", demo: "Próby w warunkach jak na produkcji.", prod: "Prawdziwe faktury Twojej firmy." }[s]))),
        el("p", { class: "cichy maly" }, "Każde środowisko ma własny token, certyfikat i faktury. Po pierwszej zmianie dodaj właściwy token albo certyfikat w dziale Firma i token."),
        el("div", { class: "rzad" }, el("button", { type: "submit" }, "Zmień środowisko")));
        return el("div", { class: "dwie" },
            el("form", { class: "karta", onsubmit: e => {
                e.preventDefault();
                zrob({ akcja: "ustawienia", zmiany: { harmonogram: { odbior: g }, odbior_dni_wstecz: Number(dni.value) } }, { przy: e.submitter });
            } }, el("h2", {}, "Godziny"),
            el("fieldset", {}, el("legend", {}, "Odbiór faktur"), lista),
            pole("Pierwszy odbiór: ile dni wstecz", dni, "Liczy się tylko za pierwszym razem (1–90). Potem program pobiera same nowe faktury."),
            el("p", { class: "cichy maly" }, `Czas na serwerze: ${S.nastepne.czas_serwera}`),
            el("div", { class: "rzad" }, el("button", { type: "submit", class: "glowny" }, "Zapisz godziny"))),
            srod);
    },

    faktury() {
        /* raport i lista mają osobne okresy: przeglądanie listy nie zmienia tego, co trafi do raportu */
        const { pola: poleOkresu, poprawny, okres } = wyborOkresu("Okres raportu");
        const zakladki = czescZakladek(), raporty = czescRaportow(), wersja = listaWersji(localStorage.getItem("ksef-excel"), () => localStorage.setItem("ksef-excel", wersja.value));
        /* lista faktur: najnowsze na górze, po 20 */
        const PORCJA = 20;
        const wynik = el("div", { class: "pola" }, el("p", { class: "pusto" }, "Wczytywanie…"));
        const pamiec = JSON.parse(localStorage.getItem("ksef-lista") || "{}");       /* wybór listy zostaje w tej przeglądarce */
        const zapamietaj = () => localStorage.setItem("ksef-lista", JSON.stringify({ okres: L.rodzaj() }));
        const L = wyborOkresu("Okres listy", () => { zapamietaj(); wczytaj(); }, [["brak", "Brak (nie pokazuj)"]], pamiec.okres);
        /* wynik filtra Anty-scam: dochodzi po liście, bo wymaga przeczytania faktur z całego okresu filtra */
        let alerty = { kryteria: {}, faktury: {} };
        function nalozAlerty(o) {
            if (!o) return;
            alerty = o.dane;
            d?.odebrane.forEach(x => x.pokazAlerty?.());
        }
        async function sprawdzona(f, tak, przy) {
            const o = await zrob({ akcja: "antyscam_oznacz", numer_ksef: f.numer_ksef, tak }, { przy, cicho: true, bezRysowania: true });
            nalozAlerty(o);
            return !!o;
        }
        /* kategoria: zapis od razu po wybraniu; przy błędzie wraca poprzednia */
        const BEZ = "bez kategorii";
        async function zmienKategorie(f, kategoria) {
            let zakres = "dostawca";
            const inne = d.odebrane.some(x => x !== f && x.klucz === f.klucz);
            if (f.kategoria && inne) {          /* pierwsza kategoria dostawcy zapamiętuje się bez pytania */
                const w = el("fieldset", {},
                    wybor("radio", "dostawca", "zakres", !f.wlasna_kategoria, "Wszystkie faktury tego dostawcy", "Także następne, które przyjdą z KSeF."),
                    wybor("radio", "faktura", "zakres", f.wlasna_kategoria, "Tylko ta faktura", "Pozostałe zostają bez zmian."));
                const tak = await okno(`Kategoria: ${kategoria || BEZ}`, [el("p", {}, `${f.sprzedawca}, faktura ${f.numer}. Czego ma dotyczyć zmiana?`), w],
                    { zapis: "Zmień kategorię", zapisz: () => { zakres = w.querySelector("input:checked").value; return true; } });
                if (!tak) return f.pokazKategorie();
            }
            if (await zrob({ akcja: "kategoria_ustaw", numer_ksef: f.numer_ksef, kategoria, zakres }, { cicho: true, bezRysowania: true })) {
                for (const x of zakres === "faktura" ? [f] : d.odebrane.filter(x => x.klucz === f.klucz)) {
                    x.kategoria = kategoria; x.wlasna_kategoria = zakres === "faktura";
                    x.pokazKategorie?.();
                }
            } else f.pokazKategorie();
        }
        async function oknoKategorii() {
            const t = el("textarea", { rows: 9, required: true, spellcheck: false });
            t.value = d.kategorie.join("\n");
            if (await okno("Kategorie kosztów", [pole("Każda kategoria w osobnej linii", t, "Usunięcie kategorii z listy nie zmienia faktur, które już ją mają.")], { zapis: "Zapisz listę",
                zapisz: (f, przy) => zrob({ akcja: "kategorie_zapisz", kategorie: t.value.split("\n") }, { przy, bezRysowania: true }) })) wczytaj();
        }
        const pokazPowod = (f, a) => okno("Sprawdź przed przelewem", [el("p", { class: "lamany" }, `${f.sprzedawca}, faktura ${f.numer}, ${kwota(f.brutto, f.waluta)}`),
            Object.entries(a.alerty).map(([k, powod]) => el("div", { class: "lamany" }, znak(alerty.kryteria[k], "uwaga"), " ", powod)),
            el("p", { class: "cichy maly" }, "Kliknij Sprawdzone, gdy faktura jest w porządku. Zniknie z ostrzeżeń, a jej NIP, konto i rodzaj opisu program uzna za właściwe dla tej firmy.")],
            { zapis: "Sprawdzone", anuluj: "Zamknij", zapisz: (form, przy) => sprawdzona(f, true, przy) });
        function wiersz(f) {
            f.ostrzezenia = el("div", { class: "pola ostrzezenia" });
            f.pokazAlerty = () => {
                const a = alerty.faktury[f.numer_ksef];
                const poza = !a && alerty.od && f.status !== "Opłacona" && (f.przyjeta || f.data) < alerty.od;
                f.ostrzezenia.hidden = !a && !poza;
                f.ostrzezenia.replaceChildren(...(poza ? [el("div", { class: "cichy maly" }, "Anty-scam: starsza niż okres filtra, niesprawdzona")] : !a ? [] : a.sprawdzona ? [el("div", { class: "rzad" }, znak("sprawdzona", "dobrze"), przycisk("Cofnij sprawdzenie", e => sprawdzona(f, false, e.currentTarget), "maly"))]
                    : [...Object.keys(a.alerty).map(k => znak(alerty.kryteria[k], "uwaga")), przycisk("Pokaż powód", () => pokazPowod(f, a), "maly")]));
            };
            f.pokazAlerty();
            const kat = el("select", { "aria-label": `Kategoria kosztu, faktura ${f.numer}`, onchange: () => zmienKategorie(f, kat.value) });
            f.pokazKategorie = () => {
                kat.replaceChildren(...["", ...new Set([...d.kategorie, ...(f.kategoria ? [f.kategoria] : [])])].map(x => el("option", { value: x }, x || BEZ)));
                kat.value = f.kategoria;
            };
            f.pokazKategorie();
            return el("tr", {},
                el("td", {}, el("strong", {}, f.numer), el("div", { class: "cichy maly lamany" }, f.numer_ksef),
                    f.sha_zgodny !== "tak" && (f.sha_zgodny === "NIE" ? znak("NIEZGODNA", "zle") : znak("bez skrótu KSeF", "uwaga"))),
                el("td", { class: "data" }, f.przyjeta || f.data),
                el("td", {}, f.sprzedawca, el("div", { class: "cichy maly" }, f.nip && `NIP ${f.nip}`), f.ostrzezenia),
                el("td", {}, kat),
                el("td", { class: "kwota" }, el("strong", {}, kwota(f.brutto, f.waluta)), el("div", { class: "cichy maly" }, `netto ${kwota(f.netto)}`), el("div", { class: "cichy maly" }, `VAT ${kwota(f.vat)}`)),
                el("td", {}, el("div", { class: "termin" }, f.status && el("strong", {}, f.status), f.termin && el("span", {}, f.termin), f.do_terminu && znak(f.do_terminu, f.po_terminie ? "zle" : ""))));
        }
        function tabela(faktury) {
            const naglowek = el("div", { class: "rzad miedzy" }, el("h2", {}, `Odebrane (${faktury.length})`), przycisk("Kategorie kosztów", oknoKategorii)), N = d.nieczytelne || [];
            const zle = N.length > 0 && el("div", { class: "pas uwaga" }, el("span", { class: "lamany" }, `Pliki, których program nie umie odczytać: ${N.length}. Nie ma ich na liście, w raporcie, w wykazie ani w filtrze Anty-scam: ${N.slice(0, 5).map(x => `${x.plik} (${x.powod})`).join(", ")}${N.length > 5 ? " i inne" : ""}.`));
            if (!faktury.length) return [naglowek, zle, el("p", { class: "cichy" }, "Brak faktur w tym okresie.")];
            const lista = [...faktury].sort((a, b) => (b.przyjeta || b.data || "").localeCompare(a.przyjeta || a.data || ""));
            const cialo = el("tbody", {}), ile = el("span", { class: "cichy" });
            const dalej = przycisk("Pokaż kolejne", () => dodaj()), stopka = el("div", { class: "rzad" }, dalej, ile);
            const dodaj = () => {
                const n = cialo.children.length;
                cialo.append(...lista.slice(n, n + PORCJA).map(wiersz));
                ile.textContent = `Widać ${cialo.children.length} z ${lista.length}`;
                dalej.hidden = cialo.children.length === lista.length;
                stopka.hidden = lista.length <= PORCJA;
            };
            dodaj();
            return [naglowek, zle, el("div", { class: "przewijane" }, el("table", { class: "faktury" },
                el("thead", {}, el("tr", {}, el("th", {}, "Numer faktury i KSeF"), el("th", {}, "Wpływ do KSeF"), el("th", {}, "Dostawca"), el("th", {}, "Kategoria kosztu"), el("th", { class: "kwota" }, "Kwota brutto"), el("th", {}, "Status i termin płatności"))),
                cialo)), stopka];
        }
        let ponow, d = null;
        function rysujListe() {
            if (!d) return;
            wynik.replaceChildren(...(L.rodzaj() === "brak"
                ? [el("p", { class: "cichy" }, "Lista jest wyłączona. Raport Excel, wykaz CSV i e-mail nadal obejmują wszystkie faktury z okresu raportu.")] : tabela(d.odebrane).filter(Boolean)));
        }
        async function wczytaj() {
            if (L.rodzaj() === "brak") { d = { odebrane: [] }; return rysujListe(); }
            if (!L.poprawny()) return;
            if (zajete) {                /* zmiana okresu w trakcie wczytywania: ponów po zakończeniu, nie gub jej */
                clearTimeout(ponow);
                ponow = setTimeout(() => wynik.isConnected && wczytaj(), 200);
                return;
            }
            const o = await zrob({ akcja: "faktury", okres: L.okres() }, { cicho: true, bezRysowania: true });
            d = o ? o.dane : null;
            if (o?.dane.odebrane.length) wywolaj({ akcja: "antyscam_stan" }).then(a => a.ok && nalozAlerty(a)).catch(() => {});      /* w tle, bez blokowania okna */
            if (!o) return void wynik.replaceChildren(el("p", { class: "pusto" }, "Nie udało się wczytać faktur."), przycisk("Spróbuj ponownie", wczytaj));
            rysujListe();
        }
        setTimeout(wczytaj);
        return [el("div", { class: "karta" }, el("div", { class: "rzad miedzy" }, el("div", { class: "rzad" }, el("strong", {}, "Okres raportu"), poleOkresu),
            el("div", { class: "rzad" }, wersja, przycisk("Pobierz raport Excel", async e => {
                const przy = e.currentTarget;
                if (poprawny() && await zakladki.zapiszZmiany(przy) && await zrob({ akcja: "raport_excel", okres: okres(), excel: wersja.value }, { przy, bezRysowania: true })) raporty.odswiez();
            }, "glowny"),
            przycisk("Pobierz wykaz CSV", async e => { if (poprawny() && await zrob({ akcja: "wykaz_csv", okres: okres() }, { przy: e.currentTarget, bezRysowania: true })) raporty.odswiez(); }),
            przycisk("Wyślij e-mailem", async e => {
                const b = e.currentTarget, u = S.poczta.ustawienia;
                if (!poprawny()) return;
                if (!u) {
                    if (await zapytaj("Najpierw ustaw skrzynkę", "Program nie wie jeszcze, z jakiej skrzynki wysyłać.", "Przejdź do E-mail", "glowny")) idz("email");
                    return;
                }
                if (!await zakladki.zapiszZmiany(b)) return;
                /* podpowiada tych, którzy mają na liście wybraną wersję; adresów wpisanych ręcznie nie rusza */
                const podpowiedz = n => { const a = [...new Set(S.poczta.rozsylka.odbiorcy.filter(o => o.co !== "faktury" && o.excel === n).map(o => o.adres))]; return (a.length ? a.slice(0, 10) : [u.adres]).join(", "); };
                let podane = podpowiedz(wersja.value);
                const doKogo = el("input", { required: true, autocomplete: "off", value: podane });
                const Z = wyborZawartosci({ ...JSON.parse(localStorage.getItem("ksef-email") || "{}"), excel: wersja.value }, () => {       /* ostatni wybór zostaje w tej przeglądarce */
                    const nowe = podpowiedz(Z.wartosc().excel);
                    if (doKogo.value === podane) doKogo.value = nowe;
                    podane = nowe;
                });
                await okno("Wyślij e-mailem", [el("p", { class: "lamany" }, `Okres: ${(okres() || "wszystko").replace("..", " do ")}.`), pole("Do kogo", doKogo, "Kilka adresów oddziel przecinkiem."), Z.pola,
                    el("p", { class: "cichy maly" }, "Powyżej 10 faktur przychodzi jeden plik ZIP. Bardzo dużo faktur program dzieli na kilka wiadomości.")],
                { zapis: "Wyślij", zapisz: async (f, przy) => {
                    const o = await zrob({ akcja: "raport_email", okres: okres(), odbiorcy: doKogo.value, ...Z.wartosc() }, { przy, bezRysowania: true });
                    if (o) raporty.odswiez();
                    if (o) localStorage.setItem("ksef-email", JSON.stringify(Z.wartosc()));
                    return !!o;
                } });
            })))),
            zakladki.karta, raporty.karta, czescWysylania(),
            el("div", { class: "karta" }, el("div", { class: "rzad" }, el("strong", {}, "Pokaż faktury"), L.pola), wynik)];
    },

    /* sam filtr: znalezione faktury są w raporcie Excel, a sprawdzone oznacza się na liście w dziale Faktury i raport */
    antyscam() {
        const tresc = el("div", { class: "pola" }, el("p", { class: "pusto" }, "Wczytywanie…"));
        function rysuj(d) {
            const F = d.filtr;
            const kryt = (k, tekst, opis) => {
                const w = wybor("checkbox", k, k, F[k], tekst, opis);
                w.querySelector("small").before(" ", F[k] ? znak(`znaleziono: ${d.liczby[k]}`, d.liczby[k] ? "uwaga" : "dobrze") : znak("wyłączone"));
                return w;
            };
            const K = { nowe: kryt("nowe", "Nowe firmy", "Pierwsze faktury od firmy, której program jeszcze nie zna."),
                nip: kryt("nip", "Zmiana NIP istniejącej firmy", "Ta sama nazwa albo to samo konto, ale inny NIP niż wcześniej."),
                konto: kryt("konto", "Podmiana konta bankowego istniejącej firmy", "Inny rachunek bankowy niż na wcześniejszych fakturach z tym samym NIP."),
                duplikat: kryt("duplikat", "Możliwy duplikat", "Ten sam sprzedawca, numer faktury i kwota, ale inny numer KSeF. Chroni przed zapłaceniem dwa razy."),
                kwoty: kryt("kwoty", "Podejrzane kwoty i opisy", "Kwota dużo większa niż zwykle, ten sam numer z inną kwotą, brak opisu albo podejrzany zwrot, np. „wpis do rejestru”.") };
            const zazn = k => K[k].querySelector("input").checked;
            const okres = el("select", { name: "okres" }, opcjeListy([[3, "Ostatnie 3 miesiące"], [6, "Ostatnie 6 miesięcy"], [12, "Ostatni rok"], [0, "Całe archiwum"]], F.okres));
            const razy = el("input", { type: "number", min: 2, max: 100, step: 1, required: true, value: F.krotnosc, class: "krotkie", "aria-label": "Ile razy większa kwota" });
            const od = el("input", { type: "number", min: 0, max: 1000000000, step: 1, required: true, value: F.kwota_od, class: "krotkie", "aria-label": "Wysoka kwota w PLN" });
            /* każda grupa zwrotów osobno, zwinięta: razem to kilkadziesiąt linii */
            const slowa = Object.fromEntries(Object.keys(d.grupy).map(k => { const t = el("textarea", { rows: 8, spellcheck: false, "aria-label": d.grupy[k] }); t.value = F.slowa[k].join("\n"); return [k, t]; }));
            const szczegoly = el("div", { class: "pola wciete" }, el("div", { class: "rzad" }, "Ostrzegaj, gdy kwota jest", razy, "razy większa niż zwykle u tej firmy"),
                el("div", { class: "rzad" }, "Ostrzegaj przy pierwszej fakturze firmy na kwotę od", od, "PLN brutto (0 wyłącza)"),
                el("div", {}, el("strong", {}, "Podejrzane opisy"), el("div", { class: "cichy maly" }, "Kliknij grupę, aby zobaczyć albo zmienić zwroty. Każdy w osobnej linii. Program znajdzie też inne odmiany. Pusta grupa jest wyłączona.")),
                Object.entries(d.grupy).map(([k, n]) => el("details", { class: "grupa" }, el("summary", {}, n, " ", el("span", { class: "cichy" }, `(${F.slowa[k].length})`)), slowa[k])));
            const pokaz = () => { szczegoly.hidden = !zazn("kwoty"); };
            K.kwoty.querySelector("input").addEventListener("change", pokaz); pokaz();
            const ustawienia = () => ({ ...Object.fromEntries(Object.keys(K).map(k => [k, zazn(k)])), okres: Number(okres.value), krotnosc: Number(razy.value), kwota_od: Number(od.value),
                slowa: Object.fromEntries(Object.entries(slowa).map(([k, t]) => [k, t.value.split("\n")])) });
            const zapisz = async przy => {
                const o = await zrob({ akcja: "antyscam_filtr", filtr: ustawienia() }, { przy, bezRysowania: true });
                if (o) rysuj(o.dane);
            };
            const form = el("form", { class: "pola", onsubmit: e => { e.preventDefault(); zapisz(e.submitter); } }, Object.values(K), szczegoly,
                pole("Sprawdzaj faktury z okresu", okres, "Krótszy okres przyspiesza program, gdy faktur są tysiące. Starsze faktury, także niezapłacone, nie dostaną wtedy ostrzeżeń, a program może nie zauważyć powtórzenia starszej faktury."),
                d.nieczytelne > 0 && el("p", {}, znak("uwaga", "uwaga"), ` Pliki, których filtr nie umie odczytać i nie sprawdził: ${d.nieczytelne}. Ich nazwy są w dziale Faktury i raport.`),
                d.starsze > 0 && el("p", { class: "cichy" }, `Filtr sprawdza faktury przyjęte od ${d.od}. Starsze, bez ostrzeżeń: ${d.starsze}.`),
                el("div", { class: "rzad" }, el("button", { type: "submit", class: "glowny" }, "Zapisz filtr")),
                el("p", { class: "cichy" }, d.razem ? `Do sprawdzenia: ${odmiana(d.razem, "faktura", "faktury", "faktur")}. Są na liście w dziale Faktury i raport. W raporcie Excel, w zakładce Anty-scam, są te z okresu raportu.` : "Teraz nie ma faktur do sprawdzenia."));
            tresc.replaceChildren(...[d.uwaga && d.nowe_firmy > 0 && el("div", { class: "pas uwaga" }, el("span", {}, d.uwaga), przycisk("Znam dotychczasowe firmy", async e => {
                const b = e.currentTarget;
                if (!await zapytaj("Uznać firmy za znane?", `Program przestanie oznaczać jako nowe firmy, od których masz już faktury (${d.nowe_firmy}). Zrób to, gdy przejrzysz je na liście faktur albo w raporcie. Pozostałe ostrzeżenia zostaną.`, "Znam je", "glowny")) return;
                const o = await zrob({ akcja: "antyscam_znam" }, { przy: b, bezRysowania: true });
                if (o) rysuj(o.dane);
            })), form].filter(Boolean));
        }
        async function wczytaj() {
            const o = await zrob({ akcja: "antyscam_stan" }, { cicho: true, bezRysowania: true });
            if (o) rysuj(o.dane);
            else tresc.replaceChildren(el("p", { class: "pusto" }, "Nie udało się wczytać filtra."), przycisk("Spróbuj ponownie", wczytaj));
        }
        setTimeout(wczytaj);
        return el("div", { class: "karta" }, el("h2", {}, "Filtr Anty-scam"),
            el("p", {}, "Zaznacz, czego program ma szukać w niezapłaconych fakturach. Wynik jest w raporcie Excel z działu Faktury i raport, w zakładce Anty-scam: faktury z okresu raportu, każda z powodem."), tresc);
    },

    email() {
        const P = S.poczta, u = P.ustawienia || {}, D = P.dostawcy;
        const zDomeny = a => { const d = a.trim().toLowerCase().split("@")[1]; return Object.keys(D).find(k => D[k].domeny.includes(d)); };
        const zSerwera = () => Object.keys(D).find(k => D[k].serwer === u.serwer && u.login === u.adres);
        const adres = el("input", { type: "email", required: true, autocomplete: "off", value: u.adres || "", onchange: () => { const k = zDomeny(adres.value); if (k) { dost.value = k; ustaw(true); } } });
        const serwer = el("input", { value: u.serwer || "", autocomplete: "off", spellcheck: false, placeholder: "np. smtp.firma.pl" });
        const port = el("input", { type: "number", min: 1, max: 65535, value: u.port || 465, class: "krotkie" });
        const login = el("input", { value: u.login && u.login !== u.adres ? u.login : "", autocomplete: "off", spellcheck: false });
        const haslo = el("input", { type: "password", autocomplete: "new-password", required: !P.ustawienia });
        const pomoc = el("p", { class: "cichy maly" }), pS = pole("Serwer poczty wychodzącej (SMTP)", serwer), pL = pole("Login, jeśli jest inny niż adres", login),
            pP = pole("Port", port, "465 albo 587. Gdy jeden nie działa, spróbuj drugiego. Połączenie jest zawsze szyfrowane.");
        const dost = el("select", { onchange: () => ustaw(true) }, Object.entries(D).map(([k, d]) => el("option", { value: k }, d.nazwa)), el("option", { value: "" }, "Inna skrzynka (np. firmowa)"));
        dost.value = P.ustawienia ? zSerwera() || "" : "";
        function ustaw(zmiana) {
            const d = D[dost.value];
            pS.hidden = pL.hidden = !!d; pomoc.hidden = !d; pomoc.replaceChildren(d?.pomoc || "", ...(d?.link ? [" ", el("a", { href: d.link, target: "_blank", rel: "noopener noreferrer" }, "Utwórz hasło do aplikacji")] : [])); serwer.required = !d; port.required = true;
            if (d && zmiana) { serwer.value = d.serwer; port.value = d.port; login.value = ""; }
        }
        ustaw(false);
        const zapisz = (e, probna) => { e.preventDefault(); zrob({ akcja: "poczta_zapisz", probna, adres: adres.value, serwer: serwer.value, port: port.value, login: login.value, haslo: haslo.value }, { przy: e.submitter }); };
        const skrzynka = el("form", { class: "karta", onsubmit: e => zapisz(e, e.submitter?.value !== "bez") }, el("h2", {}, "Skrzynka do wysyłania"),
            el("p", {}, "Z tej skrzynki program wysyła raporty i faktury. Co, komu i kiedy wysyłać, ustawiasz w dziale Faktury i raport, w części Wysyłanie e-mailem."),
            pole("Adres skrzynki", adres), pole("Poczta", dost), pomoc, pS, pP, pL,
            pole("Hasło do skrzynki", haslo, P.ustawienia ? "Hasło jest zapisane. Zostaw puste, jeśli się nie zmieniło." : "Zapisane tylko na serwerze, razem z tokenami. Nie wraca do przeglądarki."),
            el("div", { class: "rzad" }, el("button", { type: "submit", class: "glowny" }, "Zapisz i wyślij próbną"), el("button", { type: "submit", value: "bez" }, "Tylko zapisz"),
                P.ustawienia && przycisk("Usuń skrzynkę", async e => {
                    const b = e.currentTarget;
                    if (await zapytaj("Usunąć skrzynkę?", "Z programu zniknie adres, serwer i hasło. Nic nie będzie wychodzić e-mailem, dopóki nie ustawisz nowej. Sama skrzynka, faktury i lista odbiorców zostaną.", "Usuń", "grozny")) zrob({ akcja: "poczta_usun" }, { przy: b });
                }, "grozny")));
        return skrzynka;
    },

    pliki() {
        const u = S.ustawienia;
        const bom = wybor("checkbox", "bom", "bom", u.csv_bom, "Znacznik BOM", "Dzięki niemu Excel poprawnie pokazuje polskie znaki.");
        const kod = el("select", { name: "kod", onchange: () => { bom.hidden = kod.value !== "utf-8"; } },
            [["utf-8", "UTF-8 (zalecane)"], ["windows-1250", "Windows-1250 (starsze programy księgowe)"]].map(([v, t]) => el("option", { value: v, selected: v === u.csv_kodowanie }, t)));
        bom.hidden = u.csv_kodowanie !== "utf-8";
        const csv = el("form", { class: "karta", onsubmit: e => {
            e.preventDefault(); const d = e.target.elements;
            zrob({ akcja: "ustawienia", przelicz_csv: d.przelicz.checked, zmiany: { csv_separator: d.sep.value, csv_kodowanie: kod.value, csv_bom: d.bom.checked, csv_kolumny_dodatkowe: d.dod.checked, pdf: d.pdf.checked } }, { przy: e.submitter });
        } }, el("h2", {}, "Pliki CSV i PDF"),
        el("fieldset", {}, el("legend", {}, "Separator i kwoty"),
            wybor("radio", ";", "sep", u.csv_separator === ";", "Średnik, kwoty z przecinkiem (1234,56)", "Dla polskiego Excela."),
            wybor("radio", ",", "sep", u.csv_separator === ",", "Przecinek, kwoty z kropką (1234.56)", "Dla programów importujących standardowy CSV.")),
        pole("Kodowanie", kod), bom,
        wybor("checkbox", "dod", "dod", u.csv_kolumny_dodatkowe, "Dodatkowe kolumny w plikach pojedynczych faktur", "Sumy, płatność, rachunek bankowy."),
        wybor("checkbox", "pdf", "pdf", u.pdf, "Twórz PDF faktur"),
        wybor("checkbox", "przelicz", "przelicz", true, "Przelicz też istniejące pliki CSV"),
        el("div", { class: "rzad" }, el("button", { type: "submit", class: "glowny" }, "Zapisz")));

return csv;
    },

    kopia() {
        const K = S.kopie, RODZAJE = { konf: "Kopia (z hasłem)", json: "Ustawienia" };
        const rozmiar = b => b < 1024 ? `${b} B` : `${(b / 1024).toFixed(1).replace(".", ",")} KB`;
        const plik = el("input", { type: "file", accept: ".konf", hidden: true, onchange: () => plik.files[0] && wgraj(plik.files[0], wybierz) });
        const wybierz = przycisk("Import", () => { plik.value = ""; plik.click(); }, "glowny");
        const wiersz = p => {
            const roz = p.nazwa.split(".").pop().toLowerCase();
            return el("tr", {},
                el("td", { class: "lamany" }, el("strong", {}, p.nazwa), !p.obslugiwany && el("div", { class: "cichy maly" }, "Tego formatu program nie wczyta.")),
                el("td", {}, RODZAJE[roz] || "Inny plik"), el("td", {}, p.data), el("td", {}, rozmiar(p.rozmiar)),
                el("td", {}, el("div", { class: "rzad" }, p.obslugiwany && [przycisk("Import", e => importuj({ akcja: "import_pliku", plik: p.nazwa }, e.currentTarget)),
                    przycisk("Usuń", async e => {
                        const b = e.currentTarget;
                        if (await zapytaj("Usunąć plik?", `Plik ${p.nazwa} zniknie z folderu. Tego nie można cofnąć.`, "Usuń plik", "grozny")) zrob({ akcja: "kopia_usun", plik: p.nazwa }, { przy: b });
                    }, "grozny")])));
        };
        return [kartaEl("Import",
            el("p", {}, "Naciśnij Import i wybierz z komputera plik kopii (.konf). Zanim coś się zmieni, zobaczysz, co jest w pliku."),
            el("div", { class: "rzad" }, wybierz, plik),
            el("div", {}, el("p", {}, "Możesz też skopiować plik w Windows do folderu. Pojawi się na liście poniżej, z przyciskiem Import:"),
                el("strong", { class: "lamany" }, `\\\\${location.hostname}\\ksef_odebrane\\${K.folder}`)),
            el("h3", {}, "Pliki w folderze"),
            !K.pliki.length ? el("p", { class: "cichy" }, "Folder jest teraz pusty.")
                : el("div", { class: "przewijane" }, el("table", {},
                    el("thead", {}, el("tr", {}, ["Plik", "Rodzaj", "Data", "Rozmiar", ""].map(t => el("th", {}, t)))), el("tbody", {}, K.pliki.map(wiersz))))),
        kartaEl("Kopia zapasowa",
            el("dl", { class: "zapisy" },
                el("dt", {}, przycisk("Zapisz kopię", () => {
                    const h = el("input", { type: "password", minLength: 8, required: true, autocomplete: "new-password" }), h2 = el("input", { type: "password", required: true, autocomplete: "new-password" });
                    okno("Hasło do kopii", [el("p", {}, "Bez tego hasła kopii nie da się odczytać. Zapisz je w bezpiecznym miejscu."), pole("Hasło (co najmniej 8 znaków)", h), pole("Powtórz hasło", h2)],
                        { zapis: "Zapisz kopię", zapisz: (f, przy) => h.value !== h2.value ? void komunikat("Hasła się różnią.", "zle") : zrob({ akcja: "eksport", haslo: h.value }, { przy }) });
                }, "glowny")), el("dd", {}, "Firma, token, certyfikat i ustawienia, zaszyfrowane hasłem. Faktury kopiuj osobno.")),
            el("p", { class: "cichy maly" }, "Plik trafia do tego samego folderu i na listę powyżej."))];
    },

    backup() {
        return [S.backup.bez_nastepcy && el("div", { class: "pas uwaga" }, el("span", {}, BEZ_NASTEPCY)), el("div", { class: "dwie" }, kartaSync("nas"), kartaSync("usb")),
            el("p", { class: "cichy" }, "Firmę, token, certyfikat i ustawienia zapiszesz i wczytasz w dziale Kopia i import.")];
    },

    usluga() {
        const log = el("pre", {}, "Wczytywanie…");
        const wczytaj = async () => { const o = await zrob({ akcja: "dziennik" }, { cicho: true, bezRysowania: true }); log.textContent = o ? o.tekst.trim() || "Dziennik jest pusty." : "Nie udało się wczytać dziennika."; log.scrollTop = log.scrollHeight; };
        setTimeout(wczytaj);
        const dziala = S.usluga === "działa", polecenie = p => klik({ akcja: "usluga", polecenie: p });
        return [kartaEl("Usługa w tle", el("div", { class: "rzad" }, stanUslugi(), el("span", { class: "cichy" }, "Odbiera faktury o ustalonych godzinach.")),
            el("div", { class: "rzad" }, dziala ? przycisk("Uruchom ponownie", polecenie("restart")) : przycisk("Uruchom", polecenie("restart"), "glowny"),
                S.usluga !== "zatrzymana" && przycisk("Zatrzymaj", polecenie("stop"), "grozny"))),
        kartaNosnika(),
        kartaEl(null, el("div", { class: "rzad miedzy" }, el("h2", {}, "Dziennik"), przycisk("Odśwież", wczytaj)), log)];
    }
};

/* ---------- trwająca kopia zapasowa: sam postęp, bez przerysowania formularza ---------- */
const opisPostepu = t => t.etap + (t.ile ? `: ${t.ile}` : "…");
let sledzenieKopii = null;
function pilnujKopii() {
    clearTimeout(sledzenieKopii);
    if (!S?.backup.trwa || karta !== kartaPracy(S.backup.trwa.co)) return;
    sledzenieKopii = setTimeout(async () => {
        if (zajete || document.hidden || document.querySelector("dialog[open]")) return pilnujKopii();
        try {
            const co = S.backup.trwa.co, o = await wywolaj({ akcja: "backup_postep" });
            if (karta !== kartaPracy(co) || zajete) return pilnujKopii();
            if (o.trwa && o.trwa.co === co) { S.backup.trwa = o.trwa; const p = $("postep-kopii"); if (p) p.textContent = opisPostepu(o.trwa); return pilnujKopii(); }
            const n = await wywolaj({ akcja: "stan" });
            if (zajete) return pilnujKopii();
            if (n.stan) { S = n.stan; if (karta === kartaPracy(co)) rysuj(); const X = PRACE[co](S.backup); if (!X.blad && X.ostatnia) komunikat(co === "migracja folderu" ? "Folder przeniesiony, pliki sprawdzone." : "Synchronizacja gotowa, pliki sprawdzone."); }
        } catch (e) { console.warn("Postęp kopii:", e.message); pilnujKopii(); }
    }, 3000);
}

/* ---------- folder KOPIA_IMPORT: nowe pliki pojawiają się same ---------- */
let sledzony = null, odswiezanie = null;
function pilnujFolderu() {
    const sciezka = karta === "kopia" && S ? `${S.katalog_odebrane}/${S.kopie.folder}` : null;
    if (sledzony?.sciezka === sciezka) return;
    sledzony?.kanal.close();
    sledzony = null;
    if (!sciezka) return;
    /* inotify na serwerze: nic nie kosztuje, dopóki w folderze nic się nie dzieje */
    const kanal = cockpit.channel({ payload: "fswatch1", path: sciezka, superuser: "try" });
    kanal.addEventListener("message", () => odswiezFolder(1000));
    sledzony = { sciezka, kanal };
}
function odswiezFolder(zwloka) {
    clearTimeout(odswiezanie);
    odswiezanie = setTimeout(async () => {
        if (karta !== "kopia" || !S) return;
        if (zajete || document.querySelector("dialog[open]")) return odswiezFolder(2000);
        try {
            const o = await wywolaj({ akcja: "stan" });
            if (!o.stan || zajete || karta !== "kopia" || document.querySelector("dialog[open]")) return;
            const zmiana = JSON.stringify(o.stan.kopie) !== JSON.stringify(S.kopie);
            S = o.stan;
            if (zmiana) rysuj();
        } catch (e) { console.warn("Nie odświeżono folderu:", e.message); }
    }, zwloka);
}
/* powrót z Eksploratora Windows do przeglądarki, gdyby powiadomienie z serwera nie doszło */
window.addEventListener("focus", () => karta === "kopia" && odswiezFolder(300));

async function wgraj(f, przy) {
    if (f.size > 10 * 1024 * 1024) return komunikat("Plik jest za duży (najwyżej 10 MB).", "zle");
    const b64 = await b64Pliku(f).catch(() => null);
    if (b64 === null) return komunikat("Nie udało się odczytać pliku z komputera.", "zle");
    const o = await zrob({ akcja: "kopia_wgraj", nazwa: f.name, b64 }, { przy, cicho: true });
    if (o) importuj({ akcja: "import_pliku", plik: o.nazwa }, przy);
}

/* ---------- import: podgląd, potem zgoda ---------- */
async function importuj(zadanie, przy) {
    const o = await zrob(zadanie, { przy, cicho: true, bezRysowania: true });
    if (!o) return;
    const p = o.podglad;
    if (p.wymaga_hasla) {
        const h = el("input", { type: "password", required: true, autocomplete: "off" });
        let dalej = null;
        await okno("Hasło do kopii", pole("Hasło podane przy tworzeniu kopii", h), { zapis: "Otwórz", zapisz: async (f, b) => {
            const z = { ...zadanie, haslo: h.value };
            return await zrob(z, { przy: b, cicho: true, bezRysowania: true }) ? (dalej = z) : false;
        } });
        return dalej && importuj(dalej, przy);
    }
    const lista = (tytul, l, klasa) => l?.length > 0 && el("div", {}, el("strong", {}, tytul), el("ul", { class: klasa || "" }, l.map(x => el("li", { class: "lamany" }, x))));
    const ile = p.rodzaj === "ustawienia" ? p.zmiany.length : 1, f = p.firma;
    const tresc = [p.utworzono && el("p", { class: "cichy" }, `Plik utworzony: ${p.utworzono.replace("T", " ")}`),
        p.rodzaj === "ustawienia" ? (ile ? lista("Co się zmieni", p.zmiany.map(([k, a, b]) => `${k}: ${a} → ${b}`)) : el("p", {}, "Ustawienia w pliku są takie same jak obecne."))
            : f ? lista("Firma w pliku", [`${f.nazwa}, NIP ${f.nip}, ${f.token ? "z tokenem" : "bez tokenu"}, ${f.certyfikat ? "z certyfikatem" : "bez certyfikatu"}`]) : el("p", {}, "W pliku nie ma firmy, są same ustawienia."),
        p.pominiete_firmy > 0 && el("p", { class: "cichy" }, `Ta wersja obsługuje jedną firmę. Pominięte firmy z pliku: ${p.pominiete_firmy}.`),
        lista("Błędy, te wpisy zostaną pominięte", p.bledy), lista("Uwagi", p.ostrzezenia),
        f && wybor("checkbox", "nadpisz", "nadpisz", true, "Nadpisz firmę, jeśli już jest w programie"),
        p.rodzaj === "konf" && wybor("checkbox", "ust", "ust", true, "Wczytaj też ustawienia", `Godziny, CSV i środowisko (w pliku: ${NAZWY_SRODOWISK[p.srodowisko] || "brak"})${p.poczta ? `, skrzynka e-mail ${p.poczta}` : ""}.`)];
    if (!ile) return okno("Zawartość pliku", tresc, { zapis: "Zamknij", zapisz: () => true });
    okno("Zawartość pliku", tresc, { zapis: "Importuj", zapisz: (f, b) => zrob({ ...zadanie, zastosuj: true, sha256: p.sha256, nadpisz: f.elements.nadpisz?.checked, z_ustawieniami: f.elements.ust?.checked }, { przy: b }) });
}

/* ---------- start ---------- */
function ekranHasla(blad) {
    const h = el("input", { type: "password", required: true, autocomplete: "current-password" });
    $("tresc").replaceChildren(el("form", { class: "karta", onsubmit: e => { e.preventDefault(); hasloSudo = h.value; polacz(); } },
        el("h2", {}, "Potwierdź swoim hasłem"),
        el("p", {}, "Ustawienia KSeF może zmieniać administrator albo osoba z grupy ksef-admin. Wpisz hasło, którym logujesz się do Cockpita. Zostaje tylko w tej karcie przeglądarki."),
        blad && el("div", { class: "pas zle" }, el("span", { class: "lamany" }, blad)),
        pole("Hasło", h), el("div", { class: "rzad" }, el("button", { type: "submit", class: "glowny" }, "Dalej"))));
    h.focus();
}
async function polacz() {
    if (!admin.allowed && hasloSudo === null) { S = null; gora(); return ekranHasla(); }
    $("tresc").replaceChildren(el("p", { class: "pusto czeka" }, "Wczytywanie…"));
    try {
        const o = await wywolaj({ akcja: "stan" });
        if (!o.ok || !o.stan) throw new Error(o.blad || "Program nie podał stanu.");
        S = o.stan; rysuj();
    } catch (e) {
        S = null; gora();
        if (!admin.allowed) {
            hasloSudo = null;
            return ekranHasla(/not allowed|may not run|not in the sudoers/i.test(e.message) ? "To konto nie należy do grupy ksef-admin." : /incorrect|try again|password/i.test(e.message) ? "Niepoprawne hasło." : e.message);
        }
        $("tresc").replaceChildren(el("div", { class: "pas zle" }, el("span", { class: "lamany" }, "Nie można odczytać ustawień: " + e.message), przycisk("Spróbuj ponownie", polacz)));
    }
}
function motyw() {
    const s = localStorage.getItem("shell:style") || "auto";
    document.documentElement.classList.toggle("ciemny", s === "dark" || (s === "auto" && matchMedia("(prefers-color-scheme: dark)").matches));
}
motyw();
window.addEventListener("storage", motyw);
window.addEventListener("cockpit-style", motyw);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", motyw);

const zAdresu = () => KARTY.some(([id]) => id === cockpit.location.path[0]) ? cockpit.location.path[0] : "start";
cockpit.addEventListener("locationchanged", () => { const k = zAdresu(); if (k !== karta) { karta = k; rysuj(); } });
cockpit.transport.wait(() => {
    karta = zAdresu(); gora();
    let poprzednio;
    const zmiana = () => {
        if (admin.allowed === null || admin.allowed === poprzednio) return;
        poprzednio = admin.allowed; polacz();
    };
    admin.addEventListener("changed", zmiana); zmiana();
    /* Włączenie dostępu administracyjnego przeładowuje ramki Cockpita i czasem strona zostaje bez odpowiedzi o uprawnieniach.
       Wtedy wczytujemy ją ponownie, najwyżej dwa razy z rzędu. */
    setTimeout(() => {
        const n = Number(sessionStorage.getItem("ksef:ponowienia") || 0);
        if (admin.allowed !== null) sessionStorage.removeItem("ksef:ponowienia");
        else if (n < 2) { sessionStorage.setItem("ksef:ponowienia", n + 1); location.reload(); }
        else $("tresc").replaceChildren(el("div", { class: "pas zle" }, "Cockpit nie odpowiada. Odśwież stronę (F5) albo zaloguj się ponownie."));
    }, 4000);
});
