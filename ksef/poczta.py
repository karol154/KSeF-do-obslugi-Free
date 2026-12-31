"""Wysyłka raportu e-mailem przez skrzynkę użytkownika (SMTP, wyłącznie połączenie szyfrowane).

Ustawienia razem z hasłem leżą w dane/poczta.json (600, tylko ksef), tak jak tokeny: nie ma ich w config.json, w pliku
ustawień JSON ani w udziale SMB. Hasło nie trafia do dziennika ani do opisów błędów.
"""
from __future__ import annotations

import datetime as dt
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid

PLIK, PLIK_STANU = "poczta.json", "poczta_stan.json"
POLA = ("adres", "login", "serwer", "port", "odbiorcy")
MAKS_ODBIORCOW = 10
LIMIT_S = 30
TYPY = {"pdf": "pdf", "xml": "xml", "zip": "zip", "xlsx": "vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
GMAIL = "smtp.gmail.com"
# port 465: szyfrowanie od początku; każdy inny: STARTTLS, a bez niego program nie wysyła nic
DOSTAWCY = {
    "wp": {"nazwa": "WP Poczta", "domeny": ["wp.pl"], "serwer": "smtp.wp.pl", "port": 465, "imap": "imap.wp.pl",
           "pomoc": "W ustawieniach WP Poczty włącz dostęp IMAP/POP3 dla programów pocztowych. Przy logowaniu dwustopniowym utwórz tam osobne hasło do programu pocztowego."},
    "o2": {"nazwa": "o2 Poczta", "domeny": ["o2.pl", "tlen.pl", "go2.pl"], "serwer": "poczta.o2.pl", "port": 465, "imap": "poczta.o2.pl",
           "pomoc": "W ustawieniach poczty włącz dostęp IMAP/POP3 dla programów pocztowych. Przy logowaniu dwustopniowym utwórz tam osobne hasło do programu pocztowego."},
    "onet": {"nazwa": "Onet Poczta", "domeny": ["onet.pl", "op.pl", "onet.eu", "poczta.onet.pl", "vp.pl"], "serwer": "smtp.poczta.onet.pl", "port": 465, "imap": "imap.poczta.onet.pl",
             "pomoc": "W ustawieniach poczty sprawdź, czy dostęp dla programów pocztowych jest włączony."},
    "interia": {"nazwa": "Interia Poczta", "domeny": ["interia.pl", "interia.eu", "poczta.fm"], "serwer": "poczta.interia.pl", "port": 465, "imap": "poczta.interia.pl",
                "pomoc": "W ustawieniach poczty sprawdź, czy dostęp dla programów pocztowych jest włączony."},
    "gmail": {"nazwa": "Gmail", "domeny": ["gmail.com", "googlemail.com"], "serwer": "smtp.gmail.com", "port": 465, "imap": "imap.gmail.com",
              "link": "https://myaccount.google.com/apppasswords",
              "pomoc": "Zwykłe hasło Google nie zadziała. Włącz na koncie Google weryfikację dwuetapową, utwórz hasło do aplikacji (16 liter) i wklej je poniżej."},
}
_ADRES = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")
_SERWER = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?")


def adres_ok(a: str) -> bool:
    return bool(_ADRES.fullmatch(a)) and ".." not in a


def sprawdz_odbiorcow(z) -> list[str]:
    """Lista adresów albo tekst z adresami po przecinku."""
    odb = z or ""
    odb = [x.strip() for x in (re.split(r"[,;\s]+", odb) if isinstance(odb, str) else map(str, odb)) if x.strip()]
    odb = list(dict.fromkeys(odb))
    zle = [x for x in odb if not adres_ok(x)]
    if zle:
        raise ValueError(f"Niepoprawny adres odbiorcy: {', '.join(zle)[:200]}")
    if not odb:
        raise ValueError("Podaj adres, na który wysłać e-mail")
    if len(odb) > MAKS_ODBIORCOW:
        raise ValueError(f"Najwyżej {MAKS_ODBIORCOW} odbiorców")
    return odb


def sprawdz_ustawienia(z: dict, stare: dict | None = None) -> dict:
    """Pełne ustawienia z danych z okna / terminala albo ValueError. Puste hasło = zostaje dotychczasowe,
    ale tylko dla tego samego serwera i loginu (inaczej hasło poszłoby do obcego serwera)."""
    stare = stare or {}
    adres = str(z.get("adres") or "").strip()
    if not adres_ok(adres):
        raise ValueError("Podaj poprawny adres skrzynki, z której mają wychodzić raporty")
    odb = sprawdz_odbiorcow(z.get("odbiorcy"))
    serwer = str(z.get("serwer") or "").strip().lower()
    if not _SERWER.fullmatch(serwer):
        raise ValueError("Podaj nazwę serwera poczty wychodzącej (SMTP), np. smtp.wp.pl")
    try:
        port = int(z.get("port"))
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        raise ValueError("Port to liczba, najczęściej 465 albo 587")
    if port == 25:
        raise ValueError("Port 25 nie służy do wysyłania z programu. Użyj 465 albo 587.")
    login = str(z.get("login") or "").strip() or adres
    haslo = str(z.get("haslo") or "").strip()
    if not haslo:
        if not stare.get("haslo"):
            raise ValueError("Podaj hasło do skrzynki")
        if (serwer, login) != (stare.get("serwer"), stare.get("login")):
            raise ValueError("Po zmianie skrzynki albo serwera wpisz hasło jeszcze raz")
        haslo = stare["haslo"]
    if serwer == GMAIL:
        haslo = "".join(haslo.split())      # Google pokazuje hasło do aplikacji w czterech grupach z odstępami
    if not (login + haslo).isascii() or not (login + haslo).isprintable():
        raise ValueError("Login i hasło nie mogą zawierać polskich liter. Ustaw w poczcie hasło do programu pocztowego bez nich.")
    return {"adres": adres, "login": login, "serwer": serwer, "port": port, "odbiorcy": odb, "haslo": haslo}


def sprawdz_haslo_gmail(z: dict, stare: dict | None = None):
    """Przy zapisie w oknie i w terminalu: zwykłe hasło Google zostanie odrzucone na pewno, więc mówimy to od razu."""
    if str(z.get("serwer") or "").strip().lower() != GMAIL:
        return
    h = "".join(str(z.get("haslo") or "").split()) or (stare or {}).get("haslo") or ""
    if h and not re.fullmatch(r"[A-Za-z]{16}", "".join(h.split())):
        raise ValueError("To nie jest hasło do aplikacji Google, a zwykłego hasła Gmail nie przyjmuje. Hasło do aplikacji ma 16 liter. "
                         "Utworzysz je na stronie myaccount.google.com/apppasswords (najpierw włącz weryfikację dwuetapową).")


def bez_hasla(u: dict | None) -> dict | None:
    return {k: u.get(k) for k in POLA} if u else None


class _Rozlaczono(Exception):
    """Serwer zamknął połączenie; args[0]: na jakim etapie."""


def _zaloguj(s: smtplib.SMTP, u: dict):
    """Jak smtplib.login, ale zapamiętuje pierwszą odmowę. Gmail po złym haśle zamyka połączenie przy próbie następnej
    metody i smtplib.login zgłasza wtedy samo rozłączenie, bez prawdziwej przyczyny."""
    s.ehlo_or_helo_if_needed()
    metody = [m for m in ("CRAM-MD5", "PLAIN", "LOGIN") if m in s.esmtp_features.get("auth", "").upper().split()]
    if not metody:
        raise smtplib.SMTPNotSupportedError("brak znanej metody logowania")
    s.user, s.password = u["login"], u["haslo"]
    odmowa = None
    for m in metody:
        try:
            s.auth(m, getattr(s, "auth_" + m.lower().replace("-", "_")))
            return
        except smtplib.SMTPAuthenticationError as e:
            odmowa = odmowa or e
        except (smtplib.SMTPServerDisconnected, ConnectionError):
            raise odmowa or _Rozlaczono("logowanie") from None
    raise odmowa


def _opis_bledu(e: Exception, u: dict) -> str:
    gdzie = f"{u['serwer']}:{u['port']}"
    odp = ""
    if isinstance(e, smtplib.SMTPResponseException):
        t = e.smtp_error.decode("utf-8", "replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        odp = f" Odpowiedź serwera: {e.smtp_code} {' '.join(t.split())[:300]}".replace(u["haslo"], "***")
    if isinstance(e, _Rozlaczono):
        return (f"Serwer {gdzie} rozłączył się w czasie logowania. Najczęstsza przyczyna to niewłaściwe hasło albo wyłączony "
                "dostęp dla programów pocztowych. Przy logowaniu dwustopniowym potrzebne jest osobne hasło do programu.")
    if isinstance(e, smtplib.SMTPAuthenticationError) and u["serwer"] == GMAIL:
        return ("Gmail odrzucił login albo hasło. Potrzebne jest hasło do aplikacji utworzone na tym samym koncie Google "
                f"({u['login']}), na stronie myaccount.google.com/apppasswords. Zmiana hasła do konta unieważnia hasła do aplikacji." + odp)
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return ("Poczta odrzuciła login albo hasło. Sprawdź je i to, czy w ustawieniach skrzynki jest włączony dostęp dla "
                "programów pocztowych (IMAP/SMTP). Przy logowaniu dwustopniowym potrzebne jest osobne hasło do programu." + odp)
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return f"Serwer nie przyjął adresu odbiorcy: {', '.join(e.recipients)}."
    if isinstance(e, smtplib.SMTPSenderRefused):
        return f"Serwer nie pozwala wysyłać z adresu {u['adres']}.{odp}"
    if isinstance(e, smtplib.SMTPNotSupportedError):
        return f"Serwer {gdzie} nie oferuje szyfrowanego połączenia albo logowania, więc nic nie wysłano. Sprawdź port (465 albo 587)."
    if isinstance(e, smtplib.SMTPResponseException):
        return f"Serwer poczty nie przyjął wiadomości.{odp}"
    if isinstance(e, ssl.SSLCertVerificationError):
        return f"Certyfikat serwera {gdzie} jest niepoprawny, więc nic nie wysłano. Sprawdź nazwę serwera i datę w systemie."
    if isinstance(e, ssl.SSLError):
        return f"Nie udało się połączyć szyfrowanym połączeniem z {gdzie}. Sprawdź port (465 albo 587)."
    if isinstance(e, socket.gaierror):
        return f"Nie znaleziono serwera {u['serwer']}. Sprawdź nazwę serwera i połączenie z internetem."
    if isinstance(e, TimeoutError):
        return f"Serwer {gdzie} nie odpowiada. Sprawdź serwer, port i czy sieć nie blokuje wysyłki poczty."
    if isinstance(e, smtplib.SMTPServerDisconnected):
        return f"Serwer {gdzie} przerwał połączenie. Sprawdź port (465 albo 587)."
    return f"Nie udało się połączyć z {gdzie}: {type(e).__name__}."


def wyslij(u: dict, temat: str, tresc: str, zalaczniki=()) -> None:
    """zalaczniki: [(nazwa, bajty)]. Błąd: ValueError z opisem dla człowieka."""
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = u["adres"], ", ".join(u["odbiorcy"]), temat
    m["Date"] = format_datetime(dt.datetime.now().astimezone())
    m["Message-ID"] = make_msgid(domain=u["adres"].split("@")[1])
    # po X-KSeF-App pełna wersja programu, która czyta faktury ze skrzynki, poznaje listy wysłane przez program
    m["Auto-Submitted"], m["X-KSeF-App"] = "auto-generated", "1"
    m.set_content(tresc)
    for nazwa, dane in zalaczniki:
        # CSV jako application, nie text: niektóre programy pocztowe przekodowują załączniki tekstowe
        m.add_attachment(dane, maintype="application", filename=nazwa, subtype=TYPY.get(nazwa.lower().rsplit(".", 1)[-1], "octet-stream"))
    tls = ssl.create_default_context()
    s, zalogowany = None, False
    try:
        if u["port"] == 465:
            s = smtplib.SMTP_SSL(u["serwer"], u["port"], timeout=LIMIT_S, context=tls)
        else:
            s = smtplib.SMTP(u["serwer"], u["port"], timeout=LIMIT_S)
            s.starttls(context=tls)
        _zaloguj(s, u)
        zalogowany = True
        odrzuceni = s.send_message(m)
    except (OSError, smtplib.SMTPException, _Rozlaczono) as e:
        if zalogowany and isinstance(e, (smtplib.SMTPServerDisconnected, ConnectionError)):
            raise ValueError(f"Serwer {u['serwer']}:{u['port']} rozłączył się po zalogowaniu, w czasie wysyłania wiadomości. "
                             "Spróbuj ponownie za kilka minut.") from None
        raise ValueError(_opis_bledu(e, u)) from None
    finally:
        if s is not None:
            try:
                s.quit()            # wiadomość już przyjęta: błąd przy rozłączaniu nic nie zmienia
            except (OSError, smtplib.SMTPException):
                s.close()
    if odrzuceni:
        raise ValueError(f"Wiadomość wysłana, ale serwer nie przyjął odbiorców: {', '.join(odrzuceni)}.")


# ------------------------------------------------------------------ automatyczny raport
# Wybór w oknie: codziennie / co tydzień / co miesiąc o podanej godzinie, domyślnie wyłączone. Raport codzienny
# i tygodniowy obejmuje miesiąc, do którego należy wczorajszy dzień (1. dnia: cały poprzedni), miesięczny – poprzedni miesiąc.
KIEDY = {"nie": "Wyłączone", "codziennie": "Codziennie", "co_tydzien": "Co tydzień", "co_miesiac": "Co miesiąc"}
CO = {"raport": "Sam raport Excel", "raport_faktury": "Raport Excel i faktury", "faktury": "Same faktury"}
ZAWARTOSC = {"co": "raport", "pdf": True, "xml": True, "csv": False}          # pdf, xml, csv: pliki faktur, gdy faktury mają iść
AUTO_DOMYSLNE = {"kiedy": "nie", "godzina": "16:00", "dzien_tygodnia": 1, "dzien_miesiaca": 1, **ZAWARTOSC}
PROBY, PRZERWA_MIN = 5, 15        # po nieudanej wysyłce: tyle prób, co tyle minut


def sprawdz_zawartosc(z: dict) -> dict:
    """Co ma być w wiadomości; brak pól = sam raport, jak w starszych wersjach."""
    w = {k: d if z.get(k) is None else z[k] for k, d in ZAWARTOSC.items()}
    if not isinstance(w["co"], str) or w["co"] not in CO:
        raise ValueError("Nieznana zawartość e-maila")
    for x in ("pdf", "xml", "csv"):
        w[x] = w[x] is True
    if w["co"] != "raport" and not (w["pdf"] or w["xml"] or w["csv"]):
        raise ValueError("Zaznacz, w jakiej postaci mają iść faktury: PDF, XML albo CSV")
    return w


def sprawdz_auto(z: dict) -> dict:
    a = {**AUTO_DOMYSLNE, **{k: z[k] for k in AUTO_DOMYSLNE if z.get(k) is not None}}
    if a["kiedy"] not in KIEDY:
        raise ValueError("Nieznana częstotliwość raportu")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(a["godzina"])):
        raise ValueError("Godzinę raportu podaj jako GG:MM")
    for k, maks in (("dzien_tygodnia", 7), ("dzien_miesiaca", 28)):
        try:
            a[k] = int(a[k])
        except (TypeError, ValueError):
            a[k] = 0
        if not 1 <= a[k] <= maks:
            raise ValueError(f"Dzień raportu: od 1 do {maks}")
    return {**a, **sprawdz_zawartosc(a)}


def _pasuje(a: dict, dzien: dt.date) -> bool:
    return {"codziennie": True, "co_tydzien": dzien.isoweekday() == a["dzien_tygodnia"],
            "co_miesiac": dzien.day == a["dzien_miesiaca"]}.get(a["kiedy"], False)


def _termin(a: dict, teraz: dt.datetime, krok: int) -> dt.datetime | None:
    if a["kiedy"] == "co_godzine":                  # tylko synchronizacja z NAS
        pelna = teraz.replace(minute=0, second=0, microsecond=0)
        return pelna if krok < 0 else pelna + dt.timedelta(hours=1)
    g = dt.time.fromisoformat(a["godzina"])
    for i in range(33):
        t = dt.datetime.combine(teraz.date() + dt.timedelta(days=krok * i), g)
        if _pasuje(a, t.date()) and (t <= teraz if krok < 0 else t > teraz):
            return t
    return None


def nastepny_termin(a: dict, teraz: dt.datetime) -> dt.datetime | None:
    return _termin(a, teraz, 1)


def zalegly_termin(a: dict, od: str | None, stan: dict, teraz: dt.datetime) -> dt.datetime | None:
    """Ostatni termin, który minął i nie jest jeszcze załatwiony (także po wyłączeniu komputera). teraz: czas lokalny
    bez strefy. Terminy sprzed włączenia automatu (od) się nie liczą."""
    t = _termin(a, teraz, -1)
    if not t or (od and t.isoformat() <= od) or t.isoformat() <= (stan.get("zalatwiony") or ""):
        return None
    if stan.get("termin") == t.isoformat() and stan.get("proba") and \
            teraz < dt.datetime.fromisoformat(stan["proba"]) + dt.timedelta(minutes=PRZERWA_MIN):
        return None
    return t


# Okres raportu w harmonogramie na serwerze i u odbiorcy e-maila. Odbiorca ma jeszcze "dni": stały zakres okres_od–okres_do.
OKRESY = {"biezacy": "Bieżący miesiąc", "poprzedni": "Poprzedni miesiąc", "dzis": "Dzień raportu", "wczoraj": "Poprzedni dzień",
          "7": "Ostatnie 7 dni", "rok": "Bieżący rok", "wszystko": "Wszystkie faktury"}


def okres_domyslny(kiedy: str) -> str:
    """Okres odbiorcy, który go nie wybrał (wersje do 2s): miesięczny raport za poprzedni miesiąc, każdy inny za bieżący."""
    return "poprzedni" if kiedy == "co_miesiac" else "biezacy"


def okres_raportu(p: dict, termin: dt.datetime) -> str | None:
    """Okres raportu z danego terminu. Bieżący miesiąc i rok liczą się od dnia przed terminem: pierwszego dnia miesiąca wychodzi cały
    poprzedni miesiąc, a nie pusty nowy. Ostatnie 7 dni to pełne dni przed dniem raportu: z dniem raportu dzień sprzed tygodnia
    wypadałby z raportu tygodniowego, a dzisiejszy byłby niepełny."""
    d = termin.date()
    przed, o = d - dt.timedelta(days=1), p.get("okres") or okres_domyslny(p["kiedy"])
    if o == "dni":
        return f"{p['okres_od']}..{p['okres_do']}"
    return {"biezacy": f"{przed:%Y-%m}", "poprzedni": f"{d.replace(day=1) - dt.timedelta(days=1):%Y-%m}", "dzis": f"{d}..{d}", "wczoraj": f"{przed}..{przed}",
            "7": f"{d - dt.timedelta(days=7)}..{przed}", "rok": f"{przed:%Y}", "wszystko": None}[o]


def okresy_dodatkowe(p: dict, dni: list[str]) -> list[str]:
    """Okresy raportów, które nadrobią faktury z tych dni: całe miesiące, całe lata albo dni od pierwszego do ostatniego."""
    if not dni:
        return []
    if p["okres"] in ("biezacy", "poprzedni"):
        return sorted({d[:7] for d in dni})
    return sorted({d[:4] for d in dni}) if p["okres"] == "rok" else [f"{min(dni)}..{max(dni)}"]


def w_zakresie(p: dict, dzien: str) -> bool:
    """Czy faktura z tego dnia należy do okresu któregoś raportu. Przy krótkich okresach zależy to od harmonogramu: raport co tydzień
    z samego dnia raportu nie dotyczy faktur z pozostałych dni tygodnia."""
    if p["okres"] == "dni":
        return p["okres_od"] <= dzien <= p["okres_do"]
    if p["okres"] not in ("dzis", "wczoraj", "7") or p["kiedy"] == "nie":
        return True
    d = dt.date.fromisoformat(dzien)
    return any(_pasuje(p, d + dt.timedelta(days=i)) for i in {"dzis": (0,), "wczoraj": (1,), "7": range(1, 8)}[p["okres"]])
