"""Temporary health check script — delete after use."""
import sys, threading, time, urllib.request, os
sys.path.insert(0, "backend/src")
os.environ["PRIVACYGUARD_ALLOW_SQLITE"] = "1"
import uvicorn
from privacyguard.platform.app import create_app

app = create_app("sqlite:///:memory:")

def check():
    time.sleep(3)
    try:
        r1 = urllib.request.urlopen("http://127.0.0.1:8000/health/live")
        print(f"LIVE: {r1.status} {r1.read().decode()}")
    except Exception as e:
        print(f"LIVE ERROR: {e}")
    try:
        r2 = urllib.request.urlopen("http://127.0.0.1:8000/health/ready")
        print(f"READY: {r2.status} {r2.read().decode()}")
    except urllib.error.HTTPError as e:
        print(f"READY: {e.code} {e.read().decode()}")
    except Exception as e:
        print(f"READY ERROR: {e}")
    os._exit(0)

t = threading.Thread(target=check, daemon=True)
t.start()
uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
