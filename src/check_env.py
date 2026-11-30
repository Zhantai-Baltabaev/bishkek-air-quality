"""Environment check. Run from the project root: python src/check_env.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

print("Python:", sys.version.split()[0])
print("Interpreter:", sys.executable)
if ".venv" not in sys.executable:
    print("WARNING: .venv does not seem to be activated")

ok = True
for name in ["pandas", "numpy", "matplotlib", "sklearn", "xgboost",
             "requests", "dotenv", "telegram", "streamlit"]:
    try:
        mod = __import__(name)
        print(f"  OK       {name} {getattr(mod, '__version__', '')}")
    except ImportError as e:
        ok = False
        print(f"  MISSING  {name}: {e}")

sys.path.insert(0, str(ROOT))
try:
    from src.load_data import data_files, load_air
    files = data_files()
    for f in files:
        print(f"  OK       data file {f.name}")
    air = load_air()
    print(f"  OK       {len(air)} days, {air.index.min().date()} .. {air.index.max().date()}")
except Exception as e:  # noqa: BLE001
    ok = False
    print(f"  ERROR    loading data: {e}")

env = ROOT / ".env"
if env.exists():
    from dotenv import dotenv_values
    token = dotenv_values(env).get("TELEGRAM_BOT_TOKEN") or ""
    print("  OK       .env found, token", "is set" if token else "is EMPTY")
else:
    print("  --       no .env yet (needed for the bot)")

print("\nAll good" if ok else "\nThere are problems, send this output")
