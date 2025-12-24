from werkzeug.security import generate_password_hash, check_password_hash
from cryptography.fernet import Fernet

def hash_password(password: str) -> str:
    # PBKDF2 SHA256: evita limiti bcrypt (72 bytes) e problemi di compatibilità passlib/bcrypt
    return generate_password_hash(password, method="pbkdf2:sha256", salt_length=16)

def verify_password(password: str, password_hash: str) -> bool:
    return check_password_hash(password_hash, password)

class WPCrypto:
    def __init__(self, secret_key: str):
        if not secret_key:
            raise ValueError("WP_SECRET_KEY mancante. Impostala nel file .env")
        self.fernet = Fernet(secret_key.encode("utf-8"))

    def encrypt(self, value: str) -> str:
        if value is None:
            return ""
        return self.fernet.encrypt(value.encode("utf-8")).decode("utf-8")

    def decrypt(self, value: str) -> str:
        if not value:
            return ""
        return self.fernet.decrypt(value.encode("utf-8")).decode("utf-8")
