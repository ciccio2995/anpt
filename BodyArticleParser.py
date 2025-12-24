import re

def pulisci_testo_html_per_wordpress(testo):
    # Rimuove eventuali delimitatori di blocchi di codice tipo ```html o ```
    testo = re.sub(r"^```(?:html)?\s*|```$", "", testo.strip(), flags=re.MULTILINE)

    # Sostituisce tutti i tag <br>, <br/>, <br /> con una riga vuota
    testo = re.sub(r"<br\s*/?>", "\n\n", testo, flags=re.IGNORECASE)

    # Divide il testo in righe
    righe = testo.split("\n")

    risultato = []
    buffer = []

    for riga in righe:
        riga = riga.strip()

        if not riga:
            if buffer:
                risultato.append(" ".join(buffer))
                buffer = []
            continue

        # Se è un titolo <h1>-<h6> da solo su una riga
        if re.fullmatch(r"<h[1-6]>.*?</h[1-6]>", riga):
            if buffer:
                risultato.append(" ".join(buffer))
                buffer = []
            risultato.append(riga)
        else:
            buffer.append(riga)

    if buffer:
        risultato.append(" ".join(buffer))

    return "\n\n".join(risultato)
