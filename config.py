"""Project-wide paths. Import this instead of writing "travel.db" or "data/..." in any script."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DB_PATH = ROOT / "database" / "travel.db"          # the ONE database (SQLite)
KNOWLEDGE_BASE_DIR = DATA_DIR / "wikivoyage"       # text files for the RAG pipeline (Person 1)
MANUAL_DIR = DATA_DIR / "manual"                   # CSVs the team fills by hand
BACKUP_DIR = ROOT / "database" / "backups"
HISTORY_DIR = DATA_DIR / "history"                # place history text (history_scraper.py); also readable by RAG
CHROMA_DIR = ROOT / "chroma_db"                  # vector database of the RAG (built by: python -m agent.rag)

base = "light"
primaryColor = "#C8553D"
backgroundColor = "#FFF8EC"
secondaryBackgroundColor = "#FBE9D0"
textColor = "#3A2418"