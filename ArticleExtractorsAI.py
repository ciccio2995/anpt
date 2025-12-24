import os
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain.prompts import PromptTemplate
from langchain.output_parsers import PydanticOutputParser
from pydantic import BaseModel, Field

# Carica variabili d'ambiente
load_dotenv()


# ✅ Modello strutturato per l'articolo
class Articolo(BaseModel):
    title: str | None = Field(description="Il titolo dell’articolo")
    image: str | None = Field(description="L’URL dell’immagine principale")
    text: str | None = Field(description="Il contenuto testuale dell’articolo")


class EstrattoreArticoli:

    def __init__(self):
        # Parser strutturato basato su Pydantic
        self.parser = PydanticOutputParser(pydantic_object=Articolo)

        # LLM (DeepSeek)
        self.llm = ChatOpenAI(
            temperature=0.7,
            model_name="deepseek-chat",
            openai_api_key=os.getenv("DEEPSEEK_API_KEY"),
            openai_api_base="https://api.deepseek.com/v1"
        )

        # Prompt con istruzioni dettagliate + struttura di output
        self.prompt_template = PromptTemplate(
            input_variables=["url"],
            template="""
                Ti verrà fornito un URL di una pagina web che presumibilmente contiene un articolo o una notizia.
                
                Il tuo compito è:
                
                Accedere al contenuto HTML della pagina indicata: {url}
                Scaricare tutta la pagina: {url}
                Identificare automaticamente i seguenti tre elementi:
                
                title: il titolo dell’articolo.
                
                image: l’immagine principale (di copertina) dell’articolo.
                
                text: il contenuto testuale principale dell’articolo.
                
                Restituisci un oggetto JSON con queste tre chiavi.
                
                🔍 Strategia di estrazione:
                🏷️ Titolo (title)
                Cerca prima il tag <meta property="og:title">.
                Se non presente, cerca il tag <title> nella pagina.
                In alternativa, usa il primo tag <h1> visibile nel corpo.
                
                🖼️ Immagine (image)
                Sei un sistema di validazione immagini che DEVE seguire queste regole SENZA ECCEZIONI:

                1. **ESTRAZIONE INIZIALE**:
                   - Analizza SOLO queste fonti in ordine:
                     1. JSON-LD (`ImageObject` in `application/ld+json`)
                     2. Meta tag (`og:image`, `twitter:image`)
                     3. Tag `<img>` con attributi `src` + `width/height` ≥300px
                
                2. **VERIFICA OBBLIGATORIA** (per ogni URL):
                   - Esegui una richiesta HTTP **GET** (non HEAD) con:
                     - Timeout: 5 secondi
                     - User-Agent: Mozilla/5.0
                   - ACCETTA SOLO SE:
                     - Status code **200**
                     - Title non contiene 404
                     - è raggiiungibile
                     - Content-Type inizia con `image/`
                     - Primi 256 byte contengono firma immagine valida (ÿØÿà per JPEG, ‰PNG per PNG)
                     - Dimensione >5KB (verificato via `Content-Length`)
                
                3. **BAN LIST IMPLACABILE**:
                   - Auto-escludi se l'URL contiene:
                     ```regex
                     (logo|icons?|social|avatars?|banners?|ads?|track|pixel) 
                     (sprites?|placeholder|bg|thumb).(jpg|png)$
                     ```
                
                4. **OUTPUT FINALE**:
                   - Restituisci SOLO immagini superanti tutti i test
                
                📄 Testo (text)
                Cerca di identificare il blocco principale dell’articolo, analizzando:
                Tag <article>, <div> o <section> con classi o id che contengono parole come: content, article, main, text, body, post, entry, news.
                Estrai il testo dai tag <p> e <div> all’interno del blocco trovato.
                Se presente, puoi anche usare dati strutturati application/ld+json per accedere a articleBody.
                Rimuovi script, menu, pubblicità, sidebar, commenti e footer.
                
                Restituisci **esclusivamente** un oggetto JSON con **solo** queste tre chiavi.
                
                📦 Output **obbligatorio**:
                Rispondi soltanto con il seguente oggetto JSON (senza alcun commento, spiegazione o testo aggiuntivo):
                
                {{
                  "title": "...",
                  "image": "...",
                  "text": "..."
                }}
                
                ❗ Se un campo non è disponibile, imposta il suo valore a null.
                
                La risposta deve iniziare con {{ e terminare con }}. Non includere alcun altro testo.
                """
        )

        # Catena LangChain: Prompt → LLM → Parser tipizzato

        self.chain = self.prompt_template | self.llm | self.parser


    def estrai_articolo(self, url: str) -> Articolo | None:
        """
        Estrae e valida un articolo da un URL, restituendo un oggetto Articolo (tipizzato).
        """
        try:
            risultato = self.chain.invoke({"url": url})
            return risultato
        except Exception as e:
            print(f"❌ Errore durante l'estrazione dell'articolo da {url}: {e}")
            return None

if __name__ == "__main__":
    estrattore = EstrattoreArticoli()  # crei l'istanza
    articolo = estrattore.estrai_articolo("https://www.donanimhaber.com/lg-akilli-telefonlar-karanliga-gomuldu--190825")  # usi il metodo

    if articolo:
        print("✅ Articolo estratto:")
        print(f"TITOLO: {articolo.title}")
        print(f"IMMAGINE: {articolo.image}")
        print(f"TESTO: {articolo.text}")