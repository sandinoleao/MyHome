"""Inicia o servidor: python -m myhome (porta em PORT, padrão 8080)."""
import os

from waitress import serve

from .app import VERSION, create_app

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"[MyHome] servidor {VERSION} na porta {port}", flush=True)
    # Cada página ou app aberto mantém uma conexão de eventos ao vivo: daí o número maior de threads.
    serve(create_app(), host="0.0.0.0", port=port, threads=32, channel_timeout=300)
