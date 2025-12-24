PATCH FIXED – DeepSeek API key per singolo sito WordPress

Correzione critica:
- RIMOSSO uso di current_app a import-time
- WPCrypto inizializzato lazy tramite helper _crypto()

File inclusi:
- models.py
- api.py
- link_filter_api.py
- article_rewrite_api.py

DB richiesto:
ALTER TABLE wordpress_sites ADD COLUMN deepseek_api_key_enc TEXT;
ALTER TABLE wordpress_sites ADD COLUMN deepseek_api_base VARCHAR(255);
