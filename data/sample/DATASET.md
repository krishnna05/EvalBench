# EvalBench prompt pilot v1

This is a small, public set of original synthetic prompts and reference answers for testing the offline pipeline. It contains no model responses, measured results or visitor data. The examples are public, so even the test split cannot establish unseen model performance. Do not use this pilot to rank models, train predictors or estimate real-world quality.

## Reproduce the input table

From the repository root in a clean Python 3.12 environment run

```sh
python -m pip install . -r requirements-data.txt
python -m evalbench.pipelines.prompts
python -m evalbench.pipelines.prompts --prepare
```

The first command after installation checks the source without writing a dataset. The second creates an ignored local file at `data/processed/pilot-v1.parquet`. Pass `--root` with the checkout path when running elsewhere. Both commands work offline after installation.

## Contract

The input is a UTF-8 CSV with LF endings and a fixed header. The Parquet output prepends the registered source ID. All columns are non-null strings. The schema metadata records `prompts-v1` and offline scope.

| Field | Meaning |
|---|---|
| source_id | Versioned key in [the register](../../configs/sources.toml) |
| prompt_id | Stable unique identifier within the source |
| family_id | Related prompt template, confined to one task and split |
| split | train, validation or test |
| task | arithmetic, extraction or classification |
| prompt | Unique after normalization, up to 2,048 printable characters |
| reference | Expected short answer, up to 256 printable characters |

Each of the nine task and split combinations contains two examples. Templates stay together to reduce leakage. Arithmetic references are integers, extraction references occur verbatim in the prompt and classification labels are specified by each prompt. Structural validation cannot establish answer correctness. Review answers before registering new content.

## Source and publication policy

Only commit samples cleared for public source control. Keep unreviewed inputs under ignored `data/raw/`. Before adding a source, review its origin, license, personal information, redistribution terms and each reference answer. Use a new version ID for changed bytes, record the review date and count, and calculate SHA-256 over the exact CSV bytes. Review the register and CSV together. The digest detects changes to approved inputs but cannot independently verify rights or privacy.

The current register permits local preparation only. The public sample file is separate from the website release process. Never promote it to the live dashboard or publish responses based on this approval. Future releases require separate checks for prompt display, generated text, model terms, measured results and provenance.
