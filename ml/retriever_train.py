"""Model A: a MiniLM bi-encoder that finds the right tables (§2.1, §15 phase 0).

The generator never sees the whole schema. It sees the tables this model
retrieved -- so a table missed here cannot be recovered later, whatever the
generator does. On an 18-table warehouse that is a convenience; on a
registered database with two hundred tables it is the difference between a
prompt that fits and one that does not.

**Bi-encoder, not cross-encoder.** Each table is embedded once, in advance;
a question is one embedding and then a vector search. A cross-encoder would
score the question against every table on every request, which is a model call
per table per question -- accurate and unusable.

Training is contrastive with in-batch negatives (MultipleNegativesRankingLoss):
for each (question, its gold table) pair, every other table in the batch is a
negative, and one hard negative is added per example -- a table from the SAME
database that the query does not use (§2.1, "in-schema hard negatives").

For the warehouse, half of those hard negatives are mined: the wrong table
the untrained model ranks highest for that question. That is how an orders
question meets purchase_orders as its negative without a hand-made list of
confusable tables. The other half stay random, so every table is seen.

Each warehouse table is described exactly as the API describes it to the
model at serving time -- every column with its description, from the
registry (ml/warehouse.py; tests/test_retriever_text.py holds the two to the
same text). Spider has no descriptions, so its tables are names only.

No batch holds the same table text twice. Two copies of the orders table in
one batch would make one example's right answer another example's wrong one,
and the loss would push against exactly the distinction being taught.

    python -m ml.retriever_train --epochs 1

Evaluation is a separate script, so the recall table cannot be quietly
produced by the code that did the training.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import time
from pathlib import Path

from core.schema_retriever import table_document
from ml.paths import RESULTS, RETRIEVER, SPIDER, SYNTH, read_jsonl, replace_folder
from ml.warehouse import registry_columns, table_documents

BASE_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SEED = 20260923
MINED_SHARE = 0.5


def spider_examples(rng: random.Random, limit: int | None = None) -> list[tuple[str, str, str]]:
    """(question, gold table document, hard negative document)."""
    examples: list[tuple[str, str, str]] = []
    for row in read_jsonl(SPIDER / "train.jsonl"):
        tables = row["schema"]["tables"]
        others = [t for t in tables if t not in row["tables"]]
        for gold in row["tables"]:
            if gold not in tables:
                continue
            if not others:
                continue          # no hard negative available in this database
            negative = rng.choice(others)
            examples.append((
                row["question"],
                table_document(gold, tables[gold]),
                table_document(negative, tables[negative]),
            ))
        if limit and len(examples) >= limit:
            break
    return examples


def warehouse_examples(rng: random.Random, documents: dict[str, str],
                       ranked=None) -> tuple[list[tuple[str, str, str]], int]:
    """The same, over this warehouse: the questions it will actually be asked.

    `ranked(question)` lists the warehouse tables best first by the untrained
    model; with it, about half the negatives are the highest-ranked wrong
    table. Returns the examples and how many negatives were mined.
    """
    examples: list[tuple[str, str, str]] = []
    mined = 0
    for row in read_jsonl(SYNTH / "train.jsonl"):
        others = [t for t in documents if t not in row["tables"]]
        if not others:
            continue
        order = ranked(row["question"]) if ranked else None
        for gold in row["tables"]:
            if gold not in documents:
                continue
            if order is not None and rng.random() < MINED_SHARE:
                negative = next(t for t in order if t not in row["tables"])
                mined += 1
            else:
                negative = rng.choice(others)
            examples.append((row["question"], documents[gold], documents[negative]))
    return examples, mined


def batches_without_duplicates(examples, size: int, rng: random.Random):
    """Batches in which no table text is anyone's answer twice.

    An example joins a batch only if its positive is not already a positive
    or a negative there, and its negative is not already a positive there.
    What cannot be placed is returned rather than forced in.
    """
    pending = list(examples)
    rng.shuffle(pending)
    batches = []
    while pending:
        batch, positives, texts, rest = [], set(), set(), []
        for example in pending:
            question, positive, negative = example
            if (len(batch) < size and positive not in texts
                    and negative not in positives and question not in {b[0] for b in batch}):
                batch.append(example)
                positives.add(positive)
                texts.update((positive, negative))
            else:
                rest.append(example)
        if len(batch) < 2:            # in-batch negatives need two
            return batches, pending
        batches.append(batch)
        pending = rest
    return batches, []


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=1)
    # 20, not 32: no table may appear twice in a batch, and the busiest
    # warehouse table (orders) answers about 500 training questions -- more
    # than there are batches of 32 in an epoch.
    parser.add_argument("--batch", type=int, default=20)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--spider-limit", type=int, default=0)
    parser.add_argument("--threads", type=int, default=0)
    parser.add_argument("--out", type=Path, default=None,
                        help="checkpoint folder (default: the one the API loads); "
                             "a smoke run points this elsewhere")
    args = parser.parse_args()

    import torch  # noqa: PLC0415
    from sentence_transformers import SentenceTransformer, losses  # noqa: PLC0415
    from transformers import get_linear_schedule_with_warmup  # noqa: PLC0415

    if args.threads:
        torch.set_num_threads(args.threads)
    torch.manual_seed(SEED)
    destination = args.out or RETRIEVER
    record_path = (RESULTS / "retriever-train.json" if args.out is None
                   else Path(f"{destination}.record.json"))

    model = SentenceTransformer(BASE_MODEL)
    documents = table_documents(registry_columns())
    names = list(documents)
    table_vectors = model.encode([documents[n] for n in names],
                                 normalize_embeddings=True, show_progress_bar=False)
    questions = sorted({row["question"] for row in read_jsonl(SYNTH / "train.jsonl")})
    question_vectors = model.encode(questions, normalize_embeddings=True,
                                    show_progress_bar=False, batch_size=64)
    ranking = {
        question: [names[i] for i in (table_vectors @ vector).argsort()[::-1]]
        for question, vector in zip(questions, question_vectors)
    }

    rng = random.Random(SEED)
    spider = spider_examples(rng, args.spider_limit or None)
    warehouse, mined = warehouse_examples(rng, documents, ranking.get)
    examples = spider + warehouse
    print(f"{len(spider)} Spider pairs + {len(warehouse)} warehouse pairs "
          f"({mined} with a mined negative)")

    loss_fn = losses.MultipleNegativesRankingLoss(model)

    # The loop is written out rather than calling SentenceTransformer.fit():
    # fit() pulls in `datasets` and `accelerate` for a training set that is a
    # list of triples in memory, and a hundred megabytes of dependency in the
    # serving image is a real cost for no benefit here.
    epochs = []
    left_out = 0
    for epoch in range(args.epochs):
        batches, rest = batches_without_duplicates(examples, args.batch,
                                                   random.Random(f"{SEED}:{epoch}"))
        epochs.append(batches)
        left_out += len(rest)
    total_steps = sum(len(b) for b in epochs)
    print(f"{total_steps} steps of batch {args.batch}"
          + (f"; {left_out} examples could not be placed without a duplicate "
             "and sit out" if left_out else ""))

    optimiser = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    schedule = get_linear_schedule_with_warmup(
        optimiser, num_warmup_steps=int(0.06 * total_steps),
        num_training_steps=total_steps)

    started = time.monotonic()
    step = 0
    model.train()
    for batches in epochs:
        running = 0.0
        for batch in batches:
            # Anchor, positive, and one hard negative -- a table from the same
            # database that this query does not use. The easy negatives, from
            # other databases entirely, come free as in-batch negatives and
            # teach almost nothing on their own.
            columns = list(zip(*batch))
            features = [model.tokenize(list(column)) for column in columns]
            value = loss_fn(features, torch.zeros(len(batch)))

            value.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
            schedule.step()
            optimiser.zero_grad()

            running += float(value)
            step += 1
            if step % 25 == 0:
                rate = step / (time.monotonic() - started)
                print(f"  step {step}/{total_steps} loss {running / 25:.4f} "
                      f"{rate * 60:.1f} steps/min "
                      f"eta {(total_steps - step) / rate / 60:.0f} min", flush=True)
                running = 0.0

    minutes = round((time.monotonic() - started) / 60, 1)
    # Swapped in whole, so the API never loads half a model.
    replace_folder(destination, lambda folder: model.save(str(folder)))

    weights = destination / "model.safetensors"
    record_path.write_text(json.dumps({
        "base_model": BASE_MODEL, "spider_pairs": len(spider),
        "warehouse_pairs": len(warehouse), "mined_negatives": mined,
        "negatives": f"same-schema: {int(MINED_SHARE * 100)}% of warehouse "
                     "negatives mined from the untrained model's ranking, the "
                     "rest uniform; Spider uniform",
        "warehouse_text": "every column with its registry description",
        "left_out": left_out, "epochs": args.epochs, "batch": args.batch,
        "lr": args.lr, "steps": total_steps, "minutes": minutes,
        "sha256": hashlib.sha256(weights.read_bytes()).hexdigest()
        if weights.exists() else None,
        "checkpoint": str(destination),
    }, indent=2), encoding="utf-8")
    print(f"saved {destination} in {minutes} minutes")


if __name__ == "__main__":
    main()
