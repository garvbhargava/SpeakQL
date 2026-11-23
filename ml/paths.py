"""Where the data and the checkpoints live. One definition, imported by all."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Iterable, Iterator

# transformers imports TensorFlow if it can find it, and a machine with Keras 3
# installed for something else then fails on import. This project is torch-only.
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")

ML = Path(__file__).resolve().parent
BACKEND = ML.parent

DATA = ML / "data"
SPIDER = DATA / "spider"          # downloaded; gitignored
SYNTH = DATA / "synth"            # generated and committed: it is a deliverable
CHECKPOINTS = ML / "checkpoints"  # gitignored
RESULTS = ML / "results"          # the measured tables; committed

RETRIEVER = CHECKPOINTS / "retriever"
GENERATOR = CHECKPOINTS / "generator"
GENERATOR_STAGE1 = CHECKPOINTS / "generator-stage1"

for directory in (DATA, SPIDER, SYNTH, CHECKPOINTS, RESULTS):
    directory.mkdir(parents=True, exist_ok=True)


def write_jsonl(path: Path, rows: Iterable[dict]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    # LF on every platform: the files are committed, and a CRLF working copy
    # would differ byte for byte from the same commit checked out elsewhere.
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def read_jsonl(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


# ------------------------------------------------------- atomic folders ----
# A checkpoint the API loads, or the state a resumed run starts from, is a
# folder of several files. Written in place, a crash half way leaves a folder
# that loads as something it is not. So a folder is written beside its final
# name and swapped in, and whatever moment a crash interrupted that at,
# settle_folder() leaves exactly one complete folder, or none.

def settle_folder(folder: Path) -> None:
    """Finish or undo a replace_folder() that a crash interrupted."""
    new, old = Path(f"{folder}.new"), Path(f"{folder}.old")
    if new.exists() and not (new / "COMPLETE").exists():
        shutil.rmtree(new)
    if new.exists():
        if folder.exists():
            shutil.rmtree(old, ignore_errors=True)
            folder.rename(old)
        new.rename(folder)
    if old.exists():
        if folder.exists():
            shutil.rmtree(old)
        else:
            old.rename(folder)
    if folder.exists():
        (folder / "COMPLETE").unlink(missing_ok=True)


def replace_folder(folder: Path, write) -> None:
    """Write a folder atomically: write(new) builds it beside, then it is
    swapped in for the old one."""
    new, old = Path(f"{folder}.new"), Path(f"{folder}.old")
    settle_folder(folder)
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    write(new)
    (new / "COMPLETE").write_text("ok", encoding="utf-8")
    if folder.exists():
        folder.rename(old)
    new.rename(folder)
    shutil.rmtree(old, ignore_errors=True)
    (folder / "COMPLETE").unlink(missing_ok=True)
