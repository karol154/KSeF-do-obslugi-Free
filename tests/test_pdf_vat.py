"""Tabela VAT w PDF: każda suma netto P_13_x z faktury ma swój wiersz. Kwoty odczytane z tekstu PDF (pdftotext)."""
import glob, os, re, shutil, subprocess, sys, tempfile
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KAT)
from ksef import csv_faktura, pdf

if not shutil.which("pdftotext"):
    print("test_pdf_vat: pominięty, brak pdftotext"); sys.exit(0)
tmp = tempfile.mkdtemp()


def wiersze(xml, nazwa):
    p = os.path.join(tmp, nazwa + ".pdf")
    pdf.generuj_pdf(xml, p, "test", "1234567890-20261201-AAAAAAAAAAAA-00")
    t = subprocess.run(["pdftotext", "-layout", p, "-"], capture_output=True, text=True, check=True).stdout
    return t[t.index("Stawka"):t.index("Razem brutto")].splitlines()[1:]


ile = 0
for f in sorted(glob.glob(os.path.join(KAT, "tests/faktury_fikcyjne/*.xml"))):
    xml = open(f, "rb").read()
    netto = [pdf._kw(k.decode()) for k in re.findall(rb"<P_13_\w+>([^<]+)", xml)]
    w = [x for x in wiersze(xml, "f") if x.strip()]
    assert len(w) == len(netto) and all(any(n in x for x in w) for n in netto), (f, netto, w)
    ile += len(netto)

# wszystkie pola naraz, każde z inną kwotą
xml = open(glob.glob(os.path.join(KAT, "tests/faktury_fikcyjne/FIKCYJNA-01*"))[0], "rb").read()
pola = [(pn, f"{100 + i}.11") for i, (pn, *_) in enumerate(csv_faktura.STAWKI)]
xml = re.sub(rb"<P_1[34]_\w+>[^<]*</P_1[34]_\w+>\s*", b"", xml).replace(b"<P_15>", "".join(f"<{p}>{k}</{p}>" for p, k in pola).encode() + b"<P_15>")
w = [x for x in wiersze(xml, "wszystkie") if x.strip()]
assert len(w) == len(pola) == 13 and all(k.replace(".", ",") in x for (_, k), x in zip(pola, w)), w
print("\n".join(w)); print(f"test_pdf_vat: OK ({ile} sum z faktur)")
