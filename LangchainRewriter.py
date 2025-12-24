# ✅ PromptManager incorporato in LangchainRewriter.py aggiornato
import os
import json
import re
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain_core.prompts import PromptTemplate
from logger import log

load_dotenv()

llm = ChatOpenAI(
    temperature=0.7,
    model_name="deepseek-chat",
    openai_api_key=os.getenv("DEEPSEEK_API_KEY"),
    openai_api_base="https://api.deepseek.com/v1"
)

PROMPT_FILE = "prompts.json"
APPEND_ARTICLE_REWRITER = """
### Input:
{content}

### Output:
Restituisci **esclusivamente** il codice HTML generato, già pronto per essere copiato e incollato in WordPress. **Nessuna spiegazione, nota o commento.**
"""

APPEND_LINK_FILTER = """
Sei un assistente editoriale.

Categoria proposta: "{categories}"

Contenuto:
{contenuto}

Valuta se la categoria è coerente con il contenuto. Rispondi **solo** con "si" o "no".

"""


def load_prompt(name):
    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    template = data[name]["template"]

    if name == "article_rewriter":
        template += "\n\n" + APPEND_ARTICLE_REWRITER
    elif name == "link_filter":
        template += "\n\n" + APPEND_LINK_FILTER

    return PromptTemplate(
        input_variables=data[name]["input_variables"],
        template=template
    )


def save_prompt(name, new_template):
    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    if name not in data:
        raise ValueError(f"Prompt '{name}' non esiste")
    data[name]["template"] = new_template
    with open(PROMPT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

prompt_template = load_prompt("article_rewriter")
prompt_link = load_prompt("link_filter")

chain = prompt_template | llm
chain2 = prompt_link | llm

def rielabora_articolo(content: str):
    return chain.invoke({"content": content}).content

def filtra_link(contenuto: str, categories: list[dict]):
    formatted = [f"{c['name']} ({c.get('description', '')})" for c in categories]
    log(formatted)
    log(prompt_link)
    return chain2.invoke({
        "contenuto": contenuto,
        "categories": ", ".join(formatted)
    }).content



def format_to_json(raw_response: str) -> list[dict]:
    matches = re.findall(r'{\s*"link"\s*:\s*"([^"]+)",\s*"data"\s*:\s*"([^"]+)"\s*}', raw_response)
    if not matches:
        lines = raw_response.splitlines()
        matches = []
        for line in lines:
            match = re.search(r'"link"\s*:\s*"([^"]+)"', line)
            date_match = re.search(r'"data"\s*:\s*"([^"]+)"', line)
            if match and date_match:
                matches.append((match.group(1), date_match.group(1)))
    return [{"link": l.strip(), "data": d.strip()} for l, d in matches]


# ▶ ESEMPIO USO
if __name__ == "__main__":
    print(prompt_link)
