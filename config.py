import os
from pathlib import Path


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-listening-practice')
    DATA_DIR = Path(os.environ.get('DATA_DIR', Path(__file__).parent / 'data'))
    DATABASE = Path(os.environ.get('DATABASE', Path(__file__).parent / 'progress.db'))
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024 * 1024  # 16 GB upload limit
    WHISPER_MODEL = os.environ.get('WHISPER_MODEL', 'base')
    WHISPER_LANGUAGE = os.environ.get('WHISPER_LANGUAGE', 'en')
    CHUNK_TARGET_MIN = int(os.environ.get('CHUNK_TARGET_MIN', '4'))
    CHUNK_TARGET_MAX = int(os.environ.get('CHUNK_TARGET_MAX', '12'))
    CHUNK_MERGE = os.environ.get('CHUNK_MERGE', 'false').lower() in ('true', '1', 'yes')
