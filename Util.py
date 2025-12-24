import os
import shutil
from pathlib import Path

def sync_env_files():
    """
    Mantiene .env accessibile in modo prevedibile.
    - Se manca .env ma esiste .env.example -> crea .env copiandolo.
    - Se esiste un .env in parent e non in questa cartella -> copia qui.
    """
    here = Path(__file__).resolve().parent
    env_here = here / ".env"
    env_example = here / ".env.example"
    parent_env = here.parent / ".env"

    try:
        if not env_here.exists() and env_example.exists():
            shutil.copy(env_example, env_here)

        if not env_here.exists() and parent_env.exists():
            shutil.copy(parent_env, env_here)

    except Exception:
        # la sincronizzazione è best-effort: non blocchiamo l'app
        pass
