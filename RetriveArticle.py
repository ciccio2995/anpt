import sqlite3
from datetime import datetime



def create_db():
    """
    Crea il database SQLite e le tabelle 'visited_links' e 'last_execution' se non esistono già.
    """
    conn = sqlite3.connect('visited_links.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS visited_links (
            link TEXT PRIMARY KEY
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS last_execution (
            id INTEGER PRIMARY KEY, 
            timestamp TEXT
        )
    ''')
    conn.commit()
    conn.close()

def get_last_execution_time():
    """
    Ottiene il timestamp dell'ultima esecuzione come oggetto datetime.
    """
    conn = sqlite3.connect('visited_links.db')
    cursor = conn.cursor()

    # Crea la tabella se non esiste
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS last_execution (
            id INTEGER PRIMARY KEY,
            timestamp TEXT
        )
    ''')

    cursor.execute('SELECT timestamp FROM last_execution WHERE id = 1')
    result = cursor.fetchone()
    conn.close()

    if result and result[0]:
        try:
            # Tenta parsing automatico (funziona con ISO 8601 o formati standard)
            return datetime.fromisoformat(result[0])
        except Exception:
            # Fallback se il formato è tipo "01-01-1970 00:00:00"
            return datetime.strptime(result[0], "%d-%m-%Y %H:%M:%S")
    else:
        # Default: prima esecuzione
        return datetime(1970, 1, 1, 0, 0, 0)

def update_last_execution_time():
    """
    Aggiorna il timestamp dell'ultima esecuzione.
    """
    current_time = datetime.now().strftime("%d-%m-%Y %H:%M:%S")
    conn = sqlite3.connect('visited_links.db')
    cursor = conn.cursor()
    cursor.execute('INSERT OR REPLACE INTO last_execution (id, timestamp) VALUES (1, ?)', (current_time,))
    conn.commit()
    conn.close()

def check_if_link_visited(link):
    """
    Verifica se un link è già stato visitato.
    """
    conn = sqlite3.connect('visited_links.db')
    cursor = conn.cursor()
    cursor.execute('SELECT 1 FROM visited_links WHERE link = ?', (link,))
    result = cursor.fetchone()
    conn.close()
    return result is not None

def save_link_to_db(link):
    """
    Salva un link nel database dopo l'analisi.
    """
    conn = sqlite3.connect('visited_links.db')
    cursor = conn.cursor()
    cursor.execute('INSERT OR IGNORE INTO visited_links (link) VALUES (?)', (link,))
    conn.commit()
    conn.close()

def convert_to_standard_date(date_str):
    """
    Converte una data in formato standard "dd-mm-yyyy hh:mm:ss".
    """
    month_mapping = {
        "january": "01", "february": "02", "march": "03", "april": "04",
        "may": "05", "june": "06", "july": "07", "august": "08",
        "september": "09", "october": "10", "november": "11", "december": "12",
        "ocak": "01", "şubat": "02", "mart": "03", "nisan": "04", "mayıs": "05",
        "haziran": "06", "temmuz": "07", "ağustos": "08", "eylül": "09",
        "ekim": "10", "kasım": "11", "aralık": "12"
    }

    try:
        # Formato "10 Nisan 2025 20:30"
        day, month_name, year, time = date_str.split()
        month = month_mapping[month_name.lower()]
        day = f"{int(day):02d}"
        standard_date = f"{day}-{month}-{year} {time}:00"
    except (ValueError, KeyError):
        try:
            if any(month in date_str.lower() for month in month_mapping):
                # Formato con mese in lettere (e.g., "22 November 2024")
                day, month_name, year = date_str.split()
                month = month_mapping[month_name.lower()]
                day = f"{int(day):02d}"
                standard_date = f"{day}-{month}-{year} 00:00:00"
            elif "T" in date_str and "Z" in date_str:
                # ISO 8601 con Z (e.g., "2024-11-22T11:01:08Z")
                parsed_date = datetime.strptime(date_str, "%Y-%m-%dT%H:%M:%SZ")
                standard_date = parsed_date.strftime("%d-%m-%Y %H:%M:%S")
            elif "T" in date_str:
                # ISO 8601 senza Z (e.g., "2024-11-22T11:01")
                parsed_date = datetime.strptime(date_str, "%Y-%m-%dT%H:%M")
                standard_date = parsed_date.strftime("%d-%m-%Y %H:%M:%S")
            elif "/" in date_str:
                # Formato "05/05/25 00:00" → "dd/mm/yy HH:MM"
                parsed_date = datetime.strptime(date_str, "%d/%m/%y %H:%M")
                standard_date = parsed_date.strftime("%d-%m-%Y %H:%M:%S")
            else:
                raise ValueError(f"Formato data sconosciuto: {date_str}")
        except Exception as e:
            print(f"[Errore conversione data] '{date_str}': {e}")
            return "01-01-1970 00:00:00"  # fallback

    return standard_date


def set_custom_execution_time(custom_time):
    """
    Imposta un timestamp personalizzato nel database.

    Args:
        custom_time (str): La data e ora personalizzata in formato "dd-mm-yyyy hh:mm:ss".
    """
    try:
        # Verifica che il formato della data sia corretto
        datetime.strptime(custom_time, "%d-%m-%Y %H:%M:%S")

        # Aggiorna il timestamp nel database
        conn = sqlite3.connect('visited_links.db')
        cursor = conn.cursor()
        cursor.execute('INSERT OR REPLACE INTO last_execution (id, timestamp) VALUES (1, ?)', (custom_time,))
        conn.commit()
        conn.close()
        print(f"Timestamp impostato a: {custom_time}")
    except ValueError:
        raise ValueError("Il formato della data deve essere 'dd-mm-yyyy hh:mm:ss'.")




if __name__ == "__main__":
    if check_if_link_visited("https://www.gsmarena.com/apple_to_bring_back_battery_case_for_iphone_17_air_-news-67648.php"):
        print("visto")