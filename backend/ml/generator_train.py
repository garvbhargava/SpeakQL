"""Model B: CodeT5-small, fine-tuned to write SQL (§15 phase 0, §2.1).

Two stages, and the order is the point.

    stage 1   Spider, 7,000 questions over 140 databases. Teaches the model
              what SQL is, over schemas it will never see again.
    stage 2   Spider again plus this warehouse's verified synthetic pairs
              (--with-spider, §2.1: "Spider + about 1,500 verified pairs for
              this schema"). Teaches it the 18 tables it will actually be
              asked about without forgetting the SQL stage 1 taught.

Stage 2 alone on the pairs would give a model that writes fluent SQL for one
schema and nothing else. Stage 1 alone would give the published Spider
numbers, which are not what a business asks. The checkpoint that ships is
stage 1 then stage 2.

CPU unless torch can see a GPU: the demo laptop has none, and 60M parameters
is what makes that tolerable -- and is why the fallback to Gemma exists for
the questions it cannot handle.

**Resuming.** Hours of CPU training must not depend on nothing interrupting
them. Every --save-every steps the whole state -- weights, optimiser,
schedule, the position in the epoch -- is saved, atomically, to a progress
folder beside the checkpoint (`generator.progress`), with a fingerprint of the
data and settings it belongs to. --resume carries on from exactly there, and
refuses a progress folder from a different run. The finished model replaces
the API's checkpoint folder only at the end, so the API never loads half a
model, and a run never "resumes" from an older finished model.

    python -m ml.generator_train --stage 1 --epochs 1
    python -m ml.generator_train --stage 2 --epochs 6 --with-spider --resume

Both write a checkpoint the API can load; neither touches the running API.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

from ml.paths import (  # noqa: E402 - sets USE_TF before transformers loads
    GENERATOR, GENERATOR_STAGE1, RESULTS, RETRIEVER, SPIDER, SYNTH, read_jsonl,
    replace_folder, settle_folder,
)
from ml.serialize import (
    QUESTION_TOKENS, columns_for, to_input, training_context, training_schema_context,
)

BASE_MODEL = "Salesforce/codet5-small"
MAX_INPUT = 384
MAX_TARGET = 160
SEED = 20260923


def _rows_for_stage(stage: int, limit: int | None, with_spider: bool
                    ) -> tuple[list[dict], list[dict], list[dict]]:
    """(warehouse or stage-1 training rows, dev rows, Spider rows to mix in)."""
    if stage == 1:
        train = list(read_jsonl(SPIDER / "train.jsonl"))
        dev = list(read_jsonl(SPIDER / "dev.jsonl"))
        spider: list[dict] = []
    else:
        train = list(read_jsonl(SYNTH / "train.jsonl"))
        dev = list(read_jsonl(SYNTH / "dev.jsonl"))
        spider = list(read_jsonl(SPIDER / "train.jsonl")) if with_spider else []
    if limit:
        train, dev = train[:limit], dev[: max(8, limit // 10)]
        spider = spider[:limit]
    return train, dev, spider


def _warehouse_columns():
    """Every column of the seeded warehouse as the API reads it from the
    registry: in id order, with its real nullability (§11.4, 18 tables).

    Taken from the registry rather than typed out again: what the model is
    trained on is what the API will send it.
    """
    from ml.warehouse import registry_columns  # noqa: PLC0415
    return registry_columns()


def _trained_retriever():
    """Model A as the API loads it. Stage 2 builds every warehouse input from
    its ranking, so a missing checkpoint stops the run rather than quietly
    training on some other schema."""
    from core.schema_retriever import EmbeddingRetriever  # noqa: PLC0415
    retriever = EmbeddingRetriever(str(RETRIEVER))
    if not retriever.available():
        raise SystemExit(f"no retriever checkpoint at {RETRIEVER}; train it first "
                         "(python -m ml.retriever_train)")
    return retriever


def balance(rows: list[dict], target: int, rng: random.Random) -> list[dict]:
    """Give every question SHAPE the same weight, whatever its slots allow.

    The generator counts combinations, so a template with a customer slot and
    a period slot produces 178 pairs while "total sales by region" -- which
    has no slots and is the demo's first question -- produces three. Trained
    on that, the model learns the shapes it saw two hundred times and fumbles
    the ones it saw three, which is exactly backwards.

    A repeated warehouse pair is the same input again: its schema is what
    the API would send for that question, and the API sends one.
    """
    if not target:
        return rows

    by_template: dict[str, list[dict]] = {}
    for row in rows:
        by_template.setdefault(row.get("template", "?"), []).append(row)

    out: list[dict] = []
    for group in by_template.values():
        if len(group) <= target:
            out.extend(group)
            out.extend(rng.choice(group) for _ in range(target - len(group)))
            continue

        # Cutting a 178-pair template down to 25 AT RANDOM is how the first
        # balanced model learned to answer every date question with the
        # commonest range it had seen: asked for November it wrote Q4. So the
        # cut goes round-robin over the distinct SQL targets instead, which
        # keeps one of every month, region and carrier the template can say.
        pools: dict[str, list[dict]] = {}
        for row in group:
            pools.setdefault(row["sql"], []).append(row)
        ordered = list(pools.values())
        for pool in ordered:
            rng.shuffle(pool)
        rng.shuffle(ordered)

        picked: list[dict] = []
        depth = 0
        while len(picked) < target:
            for pool in ordered:
                if len(picked) >= target:
                    break
                picked.append(pool[depth % len(pool)])
            depth += 1
        out.extend(picked)

    rng.shuffle(out)
    return out


def build_examples(rows: list[dict], rng: random.Random, *, warehouse=None,
                   retriever=None, fits=None) -> list[tuple[str, str]]:
    """(model input, target SQL) per row.

    A row that carries its own schema (Spider) is serialised from it; a
    warehouse row gets what the API would send for its question -- the
    trained retriever's ranking under the API's own rule, plus any gold table
    it missed (ml/serialize.py training_schema_context). Same function at
    evaluation time.
    """
    examples: list[tuple[str, str]] = []
    for row in rows:
        if "schema" in row:
            columns = columns_for(row["schema"]["tables"], row["schema"]["foreign_keys"])
            schema = training_context(columns, row["tables"], rng)
        else:
            if retriever is None:
                raise ValueError("a warehouse row needs the retriever: its schema is "
                                 "what the API would send for it")
            schema = training_schema_context(
                retriever, warehouse, row["question"], row["tables"], fits=fits).compact
        examples.append((to_input(row["question"], schema), row["sql"]))
    return examples


# --------------------------------------------------------------- resuming ----

def fingerprint(args, files: list[Path], warehouse) -> str:
    """What a progress folder belongs to: the data, the settings that shape
    the run, and the schema the warehouse examples are built from."""
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    settings = {k: getattr(args, k) for k in (
        "stage", "epochs", "batch", "accumulate", "lr", "limit", "balance",
        "with_spider")}
    settings.update(max_input=MAX_INPUT, max_target=MAX_TARGET, seed=SEED)
    digest.update(json.dumps(settings, sort_keys=True).encode())
    if warehouse:
        digest.update(json.dumps([
            (c.table_name, c.column_name, c.is_nullable, c.references_to)
            for c in warehouse]).encode())
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=int, choices=(1, 2), required=True)
    parser.add_argument("--epochs", type=float, default=2.0)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--accumulate", type=int, default=2)
    parser.add_argument("--lr", type=float, default=5e-5)
    parser.add_argument("--limit", type=int, default=0,
                        help="use only N training rows -- for a smoke run")
    parser.add_argument("--balance", type=int, default=0,
                        help="pairs per question shape (stage 2): evens out "
                             "templates whose slots produce hundreds against "
                             "templates that produce three")
    parser.add_argument("--with-spider", action="store_true",
                        help="stage 2: train on Spider plus the warehouse pairs (§2.1)")
    parser.add_argument("--save-every", type=int, default=100,
                        help="save the full training state every N optimiser steps")
    parser.add_argument("--resume", action="store_true",
                        help="carry on from this run's progress folder if it exists")
    parser.add_argument("--out", type=Path, default=None,
                        help="checkpoint folder (default: the stage's own, which "
                             "the API loads); a smoke run points this elsewhere")
    # Physical cores, not the sixteen logical processors: hyperthreads share
    # the same vector units, which is what this is bound by.
    parser.add_argument("--threads", type=int, default=10)
    args = parser.parse_args()

    import torch  # noqa: PLC0415
    from torch.utils.data import DataLoader  # noqa: PLC0415
    from transformers import (  # noqa: PLC0415
        AutoTokenizer, T5ForConditionalGeneration, get_linear_schedule_with_warmup,
    )

    if args.threads:
        torch.set_num_threads(args.threads)
    torch.manual_seed(SEED)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    destination = args.out or (GENERATOR_STAGE1 if args.stage == 1 else GENERATOR)
    progress = Path(f"{destination}.progress")
    record_path = (RESULTS / f"generator-stage{args.stage}.json" if args.out is None
                   else Path(f"{destination}.record.json"))
    start_from = BASE_MODEL if args.stage == 1 else str(GENERATOR_STAGE1)
    if args.stage == 2 and not (GENERATOR_STAGE1 / "config.json").exists():
        raise SystemExit("stage 1 has not been trained yet; run --stage 1 first")

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)

    def fits(schema: str) -> bool:
        return len(tokenizer(schema).input_ids) <= MAX_INPUT - QUESTION_TOKENS

    rng = random.Random(SEED)
    train_rows, dev_rows, spider_rows = _rows_for_stage(
        args.stage, args.limit or None, args.with_spider)
    if args.balance:
        before = len(train_rows)
        train_rows = balance(train_rows, args.balance, rng)
        print(f"balanced {before} -> {len(train_rows)} rows, "
              f"{args.balance} per question shape")
    warehouse = _warehouse_columns() if args.stage == 2 else None
    retriever = _trained_retriever() if args.stage == 2 else None
    # Spider rows join after balance(), which groups by template and would
    # throw all 7,000 into one shape.
    train = build_examples(train_rows + spider_rows, rng, warehouse=warehouse,
                           retriever=retriever, fits=fits)
    # Dev has its own generator, so mixing Spider in does not change its inputs.
    dev = build_examples(dev_rows, random.Random(f"{SEED}:dev"),
                         warehouse=warehouse, retriever=retriever, fits=fits)
    print(f"stage {args.stage}: {len(train)} training examples "
          f"({len(train_rows)} {'warehouse' if args.stage == 2 else 'Spider'}"
          f"{f' + {len(spider_rows)} Spider' if spider_rows else ''}), "
          f"{len(dev)} dev, on {device}")
    print("example input:\n  " + train[0][0][:300])
    print("example target:\n  " + train[0][1][:200])

    files = [SPIDER / "train.jsonl"] if (args.stage == 1 or args.with_spider) else []
    # The retriever's weights too: they decide every warehouse input.
    files += ([SYNTH / "train.jsonl", SYNTH / "dev.jsonl", RETRIEVER / "model.safetensors"]
              if args.stage == 2 else [])
    files += [SPIDER / "dev.jsonl"] if args.stage == 1 else []
    run_id = fingerprint(args, files, warehouse)

    def collate(batch):
        inputs = tokenizer([b[0] for b in batch], max_length=MAX_INPUT,
                           truncation=True, padding=True, return_tensors="pt")
        targets = tokenizer([b[1] for b in batch], max_length=MAX_TARGET,
                            truncation=True, padding=True, return_tensors="pt")
        labels = targets.input_ids
        # -100 is what the loss ignores: padding must not be learned.
        labels[labels == tokenizer.pad_token_id] = -100
        inputs["labels"] = labels
        return {k: v.to(device) for k, v in inputs.items()}

    class Buckets(torch.utils.data.Sampler):
        """Batch examples of similar length together.

        Padding is per batch, so one 380-token schema in a batch of short
        questions makes every other row in it 380 tokens long -- and on a CPU
        that padding is most of the arithmetic. Sorting by length first, then
        shuffling the ORDER of the batches, keeps the randomness that matters
        for training and drops the padding that does not. The order of epoch
        N comes from (seed, N) alone, so a resumed run sees the same batches
        in the same order and can skip the ones already done.
        """

        def __init__(self, examples, batch_size: int, seed: int):
            lengths = [len(tokenizer(text, truncation=True,
                                     max_length=MAX_INPUT).input_ids)
                       for text, _ in examples]
            order = sorted(range(len(examples)), key=lambda i: lengths[i])
            self.batches = [order[i:i + batch_size]
                            for i in range(0, len(order), batch_size)]
            self.seed = seed
            self.epoch = 0

        def __iter__(self):
            batches = list(self.batches)
            random.Random(f"{self.seed}:{self.epoch}").shuffle(batches)
            return iter(batches)

        def __len__(self):
            return len(self.batches)

    sampler = Buckets(train, args.batch, SEED)
    loader = DataLoader(train, batch_sampler=sampler, collate_fn=collate)
    dev_loader = DataLoader(dev, batch_size=args.batch, collate_fn=collate)

    steps_per_epoch = math.ceil(len(loader) / args.accumulate)
    total_steps = max(1, int(steps_per_epoch * args.epochs))

    # ---- where this run starts: a matching progress folder, or stage 1 ----
    settle_folder(progress)
    state = None
    if progress.exists():
        saved = json.loads((progress / "state.json").read_text(encoding="utf-8"))
        if not args.resume:
            raise SystemExit(f"{progress} holds an unfinished run; pass --resume "
                             "to continue it, or move the folder aside")
        if saved["fingerprint"] != run_id:
            raise SystemExit(f"{progress} belongs to a different run (other data "
                             "or settings); move it aside to start this one")
        state = saved
        # Loaded from a private copy, not from the progress folder itself: the
        # weights file stays mapped while the model lives, and on a Docker
        # Desktop bind mount a folder with an open file cannot be renamed --
        # so the next save, which swaps the folder, would fail.
        staging = Path(tempfile.mkdtemp(prefix="speakql-resume-"))
        for name in ("config.json", "generation_config.json", "model.safetensors"):
            if (progress / name).exists():
                shutil.copy2(progress / name, staging / name)
        start_from = str(staging)
        print(f"resuming from {progress}: epoch {state['epoch'] + 1}, "
              f"batch {state['batch']}, step {state['step']}/{total_steps}")
    else:
        print(f"no progress folder: starting from {start_from}")

    model = T5ForConditionalGeneration.from_pretrained(start_from).to(device)
    model.train()
    optimiser = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    schedule = get_linear_schedule_with_warmup(
        optimiser, num_warmup_steps=int(0.06 * total_steps),
        num_training_steps=total_steps,
    )
    if state:
        optimiser.load_state_dict(torch.load(progress / "optimiser.pt", map_location=device))
        schedule.load_state_dict(torch.load(progress / "schedule.pt"))

    print(f"{total_steps} optimiser steps "
          f"(batch {args.batch} x {args.accumulate}, lr {args.lr})")

    history: list[dict] = state["history"] if state else []
    resumes = state["resumes"] + 1 if state else 0
    before = state["minutes"] if state else 0.0
    step = state["step"] if state else 0
    first_epoch = state["epoch"] if state else 0
    skip = state["batch"] if state else 0
    started = time.monotonic()
    step_at_start = step

    def minutes() -> float:
        return round(before + (time.monotonic() - started) / 60, 1)

    def save_progress(epoch: int, next_batch: int) -> None:
        def write(folder: Path) -> None:
            model.save_pretrained(folder)
            torch.save(optimiser.state_dict(), folder / "optimiser.pt")
            torch.save(schedule.state_dict(), folder / "schedule.pt")
            (folder / "state.json").write_text(json.dumps({
                "fingerprint": run_id, "epoch": epoch, "batch": next_batch,
                "step": step, "history": history, "resumes": resumes,
                "minutes": minutes(),
            }), encoding="utf-8")
        replace_folder(progress, write)

    def optimiser_step() -> None:
        nonlocal step
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimiser.step()
        schedule.step()
        optimiser.zero_grad()
        step += 1

    done = step >= total_steps
    for epoch in range(first_epoch, math.ceil(args.epochs)):
        if done:
            break
        sampler.epoch = epoch
        running, counted = 0.0, 0
        pending = 0
        for index, batch in enumerate(loader):
            if epoch == first_epoch and index < skip:
                continue                  # already trained before the resume
            loss = model(**batch).loss / args.accumulate
            loss.backward()
            running += loss.item() * args.accumulate
            counted += 1
            pending += 1

            last_in_epoch = index + 1 == len(loader)
            if (index + 1) % args.accumulate == 0 or last_in_epoch:
                # The last batch of an epoch is stepped even when it is short of
                # a full accumulation, so no gradient leaks into the next epoch.
                optimiser_step()
                pending = 0

                if args.save_every and step % args.save_every == 0 and not last_in_epoch:
                    save_progress(epoch, index + 1)

                if step % 25 == 0:
                    elapsed = time.monotonic() - started
                    rate = (step - step_at_start) / elapsed if elapsed else 0
                    left = (total_steps - step) / rate if rate else 0
                    print(f"  step {step}/{total_steps} "
                          f"loss {running / max(1, counted):.4f} "
                          f"{rate * 60:.1f} steps/min "
                          f"eta {left / 60:.0f} min", flush=True)
                    running, counted = 0.0, 0

                if step >= total_steps:
                    done = True
                    break

        # Dev loss each epoch: the number that says whether another epoch is
        # worth its forty minutes.
        model.eval()
        with torch.no_grad():
            losses = [model(**batch).loss.item() for batch in dev_loader]
        model.train()
        dev_loss = sum(losses) / max(1, len(losses))
        history.append({"epoch": epoch + 1, "step": step, "dev_loss": dev_loss,
                        "minutes": minutes()})
        print(f"epoch {epoch + 1}: dev loss {dev_loss:.4f} "
              f"after {history[-1]['minutes']:.1f} min", flush=True)
        if not done:
            save_progress(epoch + 1, 0)

    def write_model(folder: Path) -> None:
        model.save_pretrained(folder)
        tokenizer.save_pretrained(folder)

    replace_folder(destination, write_model)
    shutil.rmtree(progress, ignore_errors=True)

    weights = destination / "model.safetensors"
    record = {
        "stage": args.stage, "base_model": BASE_MODEL,
        "started_from": str(GENERATOR_STAGE1) if args.stage == 2 else BASE_MODEL,
        "with_spider": args.with_spider, "spider_examples": len(spider_rows),
        "warehouse_examples": len(train_rows) if args.stage == 2 else 0,
        "examples": len(train), "epochs": args.epochs, "batch": args.batch,
        "accumulate": args.accumulate, "lr": args.lr, "steps": step,
        "max_input": MAX_INPUT, "max_target": MAX_TARGET,
        "device": device, "threads": args.threads, "resumes": resumes,
        "fingerprint": run_id,
        "sha256": hashlib.sha256(weights.read_bytes()).hexdigest()
        if weights.exists() else None,
        "history": history, "minutes": minutes(),
        "checkpoint": str(destination),
    }
    record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"saved {destination} in {record['minutes']} minutes")


if __name__ == "__main__":
    sys.exit(main())
