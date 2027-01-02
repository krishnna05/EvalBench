"""Reproduce the project-authored benchmark-v2 CSV without a model or network."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from evalbench.pipelines.prompts import FIELDS, TASKS, load_prompts, validate_rows

SOURCE = "benchmark-v2"
SPLITS = ("train",) * 6 + ("validation",) * 2 + ("test",) * 2


def arithmetic(family, i):
    a, b, c = 32 + (i * 17 + family * 19) % 83, 4 + i, 2 + (i + family) % 7
    examples = [
        (f"A cart holds {a} books. Add {b} books. How many now?", a + b),
        (f"Subtract {b} from {a} twice. What remains?", a - 2 * b),
        (f"There are {b} racks of {a} jars each. How many jars?", a * b),
        (f"Divide {a * c} beads equally among {c} bags. How many in each?", a),
        (f"A meter reads {b}. It drops by {a}. What is the signed reading?", b - a),
        (f"What is the perimeter of a rectangle with sides {a} and {b}?", 2 * (a + b)),
        (f"A shop sells {c} boxes of {b} pens and {a} loose pens. How many pens?", b * c + a),
        (f"How many pieces remain after making full sets of {b} from {a} pieces?", a % b),
        (
            f"A trail is {a + 90} km. Walk {c} km on each of {b} days. How many km remain?",
            a + 90 - b * c,
        ),
        (f"What is the arithmetic mean of {a - b}, {a + c} and {a + b - c}?", a),
    ]
    question, answer = examples[family]
    return question + " Return only the integer.", str(answer)


def extraction(family, i):
    a, b, c = [f"{letter}{100 + 10 * family + i}" for letter in "KRT"]
    # Rotate field positions so a fixed token prefix cannot identify the answer.
    if i % 3 == 1:
        a, b, c = c, a, b
    elif i % 3 == 2:
        a, b, c = b, c, a
    examples = [
        (f"Batch {a} | Shelf {b} | Item {c}. Give the shelf.", b),
        (f"Route {a} via {b} to {c}. Give the origin.", a),
        (f"Code changed from {a} to {b}, then to {c}. Give the current code.", c),
        (f"Log: {a}=queued; {b}=sent; {c}=held. Which ID was sent?", b),
        (f"Primary [{a}] Backup [{b}] Spare [{c}]. Give the spare.", c),
        (f"From: {a} / To: {b} / Copy: {c}. Give the sender.", a),
        (f"List: {a}, {b}, {c}. Give the second entry from the right.", b),
        (f"Manifest: {a} (3 kg), {b} (8 kg), {c} (1 kg). Give the lightest ID.", c),
        (f"Archive: {a}. Live: {b}. Draft: {c}. Give the archived ID.", a),
        (f"Scan order: {a} > {b} > {c} > {b}. Which ID occurs twice?", b),
    ]
    question, answer = examples[family]
    return question + " Return only the code.", answer


def classification(family, i):
    value = 10 * (family + 1) + (i * 7 % 10)
    low, high = 10 * (family + 1) + 3, 10 * (family + 1) + 7
    limit = low + 2
    examples = [
        (f"Stock {value}. Reorder below {limit}. Should we reorder?", value < limit),
        (f"A score of at least {limit} passes. Score: {value}. Did it pass?", value >= limit),
        (f"Is {value} an even integer?", value % 2 == 0),
        (
            f"A parcel weighs {value} g. Maximum allowed: {limit - 1} g. Is it allowed?",
            value < limit,
        ),
        (
            f"The gate opens at minute {limit}. At minute {value}, has it opened?",
            value >= limit,
        ),
        (f"Is {value} between {low} and {high}, inclusive?", low <= value <= high),
        (f"Is the last digit of {value} odd?", value % 2 == 1),
        (
            f"An alarm sounds outside [{low}, {high}]. Reading {value}. Does it sound?",
            not low <= value <= high,
        ),
        (
            f"Capacity {limit + 5} seats. Already booked: {value}. Can 6 more people fit?",
            value + 6 <= limit + 5,
        ),
        (
            f"Target {limit}. Actual {value}. Is the absolute error at most 2?",
            abs(value - limit) <= 2,
        ),
    ]
    question, answer = examples[family]
    return question + " Reply only yes or no.", "yes" if answer else "no"


def structured(family, i):
    code = f"Z{family}{i}"
    count = (family * 13 + i * 7) % 47
    active = i % 2 == 0
    state = "on" if active else "off"
    examples = [
        (f"Box {code} holds {count} pens.", dict(box=code, pens=count)),
        (f"Switch {code} is {state}.", dict(switch=code, enabled=active)),
        (f"Row {count}, seat {code}.", dict(row=count, seat=code)),
        (
            f"Line {code} has {count} units, power {state}.",
            dict(line=code, units=count, powered=active),
        ),
        (f"{count} photos in album {code}.", dict(photos=count, album=code)),
        (
            f"Node {code}: logging {state}, retries {count}.",
            dict(node=code, logging=active, retries=count),
        ),
        (f"Parcel {code} weighs {count} grams.", dict(id=code, grams=count)),
        (f"Device {code}: sound {state}.", dict(device=code, muted=not active)),
        (f"Desk {code} has {count} tickets. Ignore zone 7.", dict(desk=code, tickets=count)),
        (
            f"Sensor {code} reads {count}. Alert if the reading exceeds 20.",
            dict(sensor=code, reading=count, alert=count > 20),
        ),
    ]
    description, answer = examples[family]
    types = {str: "string", int: "integer", bool: "boolean"}
    schema = ", ".join(f"{k} ({types[type(v)]})" for k, v in answer.items())
    return f"{description} Return only a JSON object with keys {schema}.", json.dumps(
        answer, sort_keys=True, separators=(",", ":")
    )


def generate():
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(FIELDS)
    builders = (arithmetic, extraction, classification, structured)
    for family, split in enumerate(SPLITS):
        for i in range(10):
            for task, build in zip(TASKS, builders, strict=True):
                group = f"{task}-{family:02}"
                writer.writerow([f"{group}-{i:02}", group, split, task, *build(family, i)])
    raw = output.getvalue()
    validate_rows(csv.DictReader(io.StringIO(raw), strict=True), version=2)
    return raw.encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Create a new candidate file for review")
    args = parser.parse_args()
    raw = generate()
    if args.output:
        with args.output.open("xb") as handle:
            handle.write(raw)
    else:
        load_prompts(Path.cwd(), SOURCE)
        if (Path("data/sample") / f"{SOURCE}.csv").read_bytes() != raw:
            parser.error("Registered benchmark differs from generator")
    print(SOURCE, hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
