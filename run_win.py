import os, sys, socket
from pathlib import Path

# Папка, где лежит LocalHub.exe (или сам скрипт)
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).parent
    BUNDLE_DIR = APP_DIR

sys.path.insert(0, str(BUNDLE_DIR / "app" / "src" / "main" / "python"))
import server

def get_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()

if __name__ == "__main__":
    data_dir = APP_DIR / "data"
    data_dir.mkdir(exist_ok=True)
    ip = get_ip()
    print(f"\n  http://{ip}:8080\n")
    server.start_server(str(data_dir), 8080)
