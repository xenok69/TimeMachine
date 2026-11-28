"""Reads and writes the note of a backup."""

import json
import os
import uuid
from pathlib import Path

from .errors import BackupError


NOTE_FILE = "backup.json"
NOTE_LIMIT = 200


def one_line(note: str) -> str:
    return " ".join(note.splitlines()).strip()

def clean_note(note: str) -> str:
    note = one_line(note)
    if len(note) > NOTE_LIMIT:
        raise BackupError(f"Notes can be at most {NOTE_LIMIT} characters.")
    return note

def read_note(folder: Path) -> str:
    try:
        text = (folder / NOTE_FILE).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return ""
    try:
        data = json.loads(text)
    except RecursionError as error:
        raise ValueError("nested too deeply") from error
    note = data.get("note") if isinstance(data, dict) else None
    if not isinstance(note, str):
        raise ValueError('expected {"note": "..."}')
    note.encode()
    return one_line(note)

def write_note(folder: Path, note: str) -> None:
    note = clean_note(note)
    path = folder / NOTE_FILE
    if not note:
        path.unlink(missing_ok=True)
        return
    staging = folder / f".tm-{uuid.uuid4().hex[:8]}.json"
    try:
        staging.write_text(json.dumps({"note": note}, ensure_ascii=False), encoding="utf-8")
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)