"""Load .env at the project root before anything else imports os.getenv."""
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")
