# logger.py
import os
from datetime import datetime
from typing import List

class Logger:
    _instance = None
    _logs: List[str] = []
    _max_logs = 1000  # Mantiene gli ultimi 1000 log in memoria

    def __init__(self):
        raise RuntimeError('Usa Logger.get_instance()')

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = object.__new__(cls)
            cls._instance._logs = []
        return cls._instance

    @classmethod
    def _add_log(cls, message: str, level: str):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{timestamp}] [{level}] {message}"
        
        cls._logs.append(log_entry)
        if len(cls._logs) > cls._max_logs:
            cls._logs.pop(0)

        # Opzionale: salvare su file
        with open("app.log", "a", encoding="utf-8") as f:
            f.write(log_entry + "\n")

    @classmethod
    def info(cls, message: str):
        """Log per informazioni generali"""
        cls._add_log(f"ℹ️ {message}", "INFO")

    @classmethod
    def warning(cls, message: str):
        """Log per avvertimenti"""
        cls._add_log(f"⚠️ {message}", "WARNING")

    @classmethod
    def error(cls, message: str):
        """Log per errori"""
        cls._add_log(f"❌ {message}", "ERROR")

    @classmethod
    def debug(cls, message: str):
        """Log per debugging"""
        cls._add_log(f"🔍 {message}", "DEBUG")

    @classmethod
    def success(cls, message: str):
        """Log per operazioni completate con successo"""
        cls._add_log(f"✅ {message}", "SUCCESS")

    @classmethod
    def get_logs(cls, level: str = None) -> List[str]:
        """
        Restituisce i log filtrati per livello se specificato
        Args:
            level (str, optional): Filtra i log per livello (INFO, WARNING, ERROR, DEBUG, SUCCESS)
        """
        if level:
            return [log for log in cls._logs if f"[{level.upper()}]" in log]
        return cls._logs

# Funzioni helper per retrocompatibilità
def log(message: str, level: str = "INFO"):
    logger = Logger.get_instance()
    if level.upper() == "ERROR":
        logger.error(message)
    elif level.upper() == "WARNING":
        logger.warning(message)
    elif level.upper() == "DEBUG":
        logger.debug(message)
    elif level.upper() == "SUCCESS":
        logger.success(message)
    else:
        logger.info(message)

def get_logs(level: str = None) -> List[str]:
    return Logger.get_instance().get_logs(level)