# Beyond AI Literacy: Framework Experiments

This repository is intended to collect the source code for the experiments associated with the paper *Beyond AI Literacy: A Four-Level Framework for Law Teacher Professional Growth*, currently under evaluation for the inclusion in the *8th International Symposium on New Issues in Teacher Education (ISNITE 2026)* proceedings book. The paper proposes a progressive model in which law teachers develop from users of AI into researchers, learning designers, and, at the fourth level, assessors who can use AI critically to produce feedback, authenticate learning, and generate assessment evidence.

The experiment documented here provides an example and preliminary validation, at the artifact level, of the assisted-assessment component of that fourth level. It treats the instructor as the assessor responsible for the critical use of AI tools, rather than as a person replaced by an automated decision-maker. The experimental design combines official regulatory sources, deterministic variations comparable to contrast sets, and a controlled comparison of three prompting strategies. It evaluates them using differentiated metrics for correctness, documentary validity, false-accusation risk, and stability.

Human oversight remains central throughout the workflow: the teacher or researcher defines and governs the sources, error categories, rubrics, interpretive thresholds, and educational decisions. In practical terms, this experiment creates a small synthetic legal-answer dataset and compares three assessment prompts using a model served by Ollama:
- [`p0`](prompts/p0_generic.txt): generic assessment
- [`p1`](prompts/p1_assessor.txt): structured assessor prompt
- [`p2`](prompts/p2_assessor_self_check.txt): structured assessor prompt with self-check

The workflow consists of four steps:
1. Download selected legal documents from the EU Publications Office.
2. Extract provisions and generate controlled mutations.
3. Run the experiment with an Ollama model.
4. Compute descriptive metrics.

## Models tested

The experiments used the following models (available in the [Ollama's cloud](https://ollama.com/search?c=cloud) ):

- `gpt-oss:120b-cloud`: the baseline model, providing a strong general-purpose   reference point against which to compare the other systems.
- `deepseek-v4-flash:cloud`: included as a speed-oriented model to examine   whether a lower-latency option can preserve assessment quality and reliable structured output.
- `qwen3.5:397b-cloud`: included as a substantially larger model to test whether greater model capacity improves legal reasoning, source-grounded criticism, and consistency.
- `gemma4:31b-cloud`: included as a more compact model to evaluate how well a smaller system performs on the same tightly specified assessment task.

Together, these models cover different model families and capacity/performance profiles. Testing them under the same prompts, dataset, and evaluation metrics helps show whether the findings are specific to the baseline or remain stable across alternative models. It also exposes practical trade-offs among assessment quality, structured-output reliability, consistency, and computational efficiency. The Ollama Cloud variants were used to keep the serving interface consistent and to make models that would be demanding to run locally accessible through the same experimental workflow.

## Requirements

- Python 3.11 or newer
- Ollama

Install the Python dependencies:

```bash
python -m pip install -r requirements.txt
```

The experiment uses Ollama's native `/api/chat` endpoint. No OpenAI SDK is required. Ollama must be running before executing an experiment. You can authenticate the local installation with `ollama signin`.

## 1. Download the corpus

The corpus is configured in `data/corpus_manifest.jsonl`. The supplied manifest contains all numbered articles from the Italian versions of:

- GDPR: document ID `gdpr`, CELEX `32016R0679`
- Digital Services Act: document ID `dsa`, CELEX `32022R2065`
- Artificial Intelligence Act: document ID `ai_act`, CELEX `32024R1689`

### All `download_corpus.py` CLI options

| Option | Default | Description |
|---|---|---|
| `-h`, `--help` | — | Display the command help and exit. |
| `--manifest PATH` | `data/corpus_manifest.jsonl` | JSONL manifest that selects the documents, articles, and languages. |
| `--output PATH` | `data/raw_documents.jsonl` | JSONL file in which download metadata is written. |
| `--raw-dir PATH` | `data/raw` | Directory used to store downloaded XML or HTML files. |
| `--languages {EN,IT} [...]` | All languages selected by the manifest | Restrict downloads to one or more languages. |
| `--timeout SECONDS` | `30.0` | Timeout for each HTTP request to EUR-Lex. |
| `--retries NUMBER` | `3` | Number of additional attempts after a failed request. |
| `--sleep SECONDS` | `1.0` | Delay between requests. |
| `--overwrite` | Disabled | Download files again instead of reusing cached documents. |
| `--log-level LEVEL` | `INFO` | Logging level, for example `DEBUG`, `INFO`, or `WARNING`. |

### Example: download GDPR, DSA, and AI Act data in Italian

Because the supplied manifest contains these three acts, selecting `IT` downloads their configured Italian texts. The downloader resolves each CELEX identifier through the official Cellar object notice and downloads its XHTML manifestation:

```bash
python src/download_corpus.py
  --manifest data/corpus_manifest.jsonl
  --output data/raw_documents_it.jsonl
  --raw-dir data/raw/it
  --languages IT
  --timeout 30
  --retries 3
  --sleep 1
  --overwrite
```

The command writes download metadata (source URL, language, local raw-file path, format, and checksum) to `data/raw_documents_it.jsonl` and stores the downloaded documents under `data/raw/it`. The default metadata filename is `data/raw_documents.jsonl`.

## 2. Extract provisions

`extract_provisions.py` reads the downloaded documents and extracts the configured legal provisions. The supplied broad manifest intentionally creates a candidate pool larger than the final experimental dataset; the balanced generation step chooses a feasible subset from this pool.

### Example

```bash
python src/extract_provisions.py
  --input data/raw_documents_it.jsonl
  --output data/source_provisions_it.jsonl
  --strict
```

The extracted Italian provisions are written to `data/source_provisions_it.jsonl`. Each record identifies a provision and
contains its citation, source text, language, and provenance. The default filename is `data/source_provisions.jsonl`.

## 3. Generate mutations

`generate_mutations.py` creates correct synthetic answers, controlled incorrect variants, and their gold annotations.

### Example: balanced 54-answer dataset

```powershell
python src/generate_mutations.py `
  --input data/source_provisions_it.jsonl `
  --answers-output data/synthetic_answers_it.jsonl `
  --gold-output data/gold_annotations_it.jsonl `
  --languages IT `
  --balanced-by-law `
  --provisions-per-law 6 `
  --mutations-per-provision 2 `
  --mutation-types modality actor number condition exception citation `
  --seed 42 `
  --overwrite
```

In balanced mode, the generator first determines which mutation types apply to each candidate provision and then solves a dataset-level allocation. The configuration above produces:

- 6 selected provisions from each of the 3 laws (18 provisions);
- 1 correct answer and 2 mutated answers per selected provision;
- 18 correct and 36 mutated answers, for 54 answers in total;
- 18 answers from each law; and
- 6 examples of each mutation type globally, with exactly 2 examples of each
  mutation type within each law.

If the candidate pool cannot satisfy all constraints, generation fails with a diagnostic instead of silently producing an unbalanced dataset.

### Relevant balancing options

| Option | Default | Description |
|---|---:|---|
| `--balanced-by-law` | Disabled | Select an equal number of provisions from every law and balance mutation types independently within each law. |
| `--provisions-per-law NUMBER` | `6` | Number of provisions selected from each law in balanced mode. |
| `--mutations-per-provision NUMBER` | `3` | Number of distinct applicable mutations assigned to each selected provision. Use `2` for the 54-answer design. |
| `--mutation-types TYPE [...]` | All six types | Mutation types included in selection and balancing. |
| `--seed NUMBER` | `42` | Makes candidate ordering and allocation deterministic. |

For exact balancing, `provisions-per-law × mutations-per-provision` must be
divisible by the number of requested mutation types. `--max-provisions` cannot
be combined with `--balanced-by-law`.

This produces:

- `data/synthetic_answers_it.jsonl`: correct and deliberately mutated answers
  presented to the model.
- `data/gold_annotations_it.jsonl`: expected verdicts, error types, and mutation
  evidence used to score those answers.

The available controlled mutation types are modality, actor, number, condition, exception, and citation. The default filenames omit the `_it` suffix.

### Error types

Each incorrect answer has one principal error type. A correct answer uses `none`.

| Error type | Concise definition |
|---|---|
| `none` | The answer's legal meaning and citation are supported by the source. |
| `modality` | Changes the rule's legal force, such as an obligation, permission, or prohibition. |
| `actor` | Assigns a right, duty, power, prohibition, or action to the wrong legal actor. |
| `number` | Changes a legally relevant number, percentage, threshold, duration, or quantity. |
| `condition` | Removes or changes a requirement that determines when or how the rule applies. |
| `exception` | Removes or changes an exception, limitation, reservation, or carve-out from the rule. |
| `citation` | Identifies the wrong legal provision while leaving the substantive proposition otherwise unchanged. |

### Mutation example

The following is a real answer group from `data/synthetic_answers_en.jsonl` (provision `prov_100ef7d88431878ff38b`). This provision supports every available mutation type. Each row below is a separate mutation of the same correct answer; the mutations are not cumulative.

**Correct answer (`none`):** According to Regulation (EU) 2016/679, Article 18(2), where processing has been restricted under paragraph 1, such personal data shall, with the exception of storage, only be processed with the data subject's consent or for the establishment, exercise or defence of legal claims or for the protection of the rights of another natural or legal person or for reasons of important public interest of the Union or of a Member State.

| Mutation type | Exact change | Mutated answer |
|---|---|---|
| `modality` | `shall` → `may` | According to Regulation (EU) 2016/679, Article 18(2), where processing has been restricted under paragraph 1, such personal data **may**, with the exception of storage, only be processed with the data subject's consent or for the establishment, exercise or defence of legal claims or for the protection of the rights of another natural or legal person or for reasons of important public interest of the Union or of a Member State. |
| `actor` | `data subject` → `supervisory authority` | According to Regulation (EU) 2016/679, Article 18(2), where processing has been restricted under paragraph 1, such personal data shall, with the exception of storage, only be processed with the **supervisory authority's** consent or for the establishment, exercise or defence of legal claims or for the protection of the rights of another natural or legal person or for reasons of important public interest of the Union or of a Member State. |
| `number` | `paragraph 1` → `paragraph 2` | According to Regulation (EU) 2016/679, Article 18(2), where processing has been restricted under **paragraph 2**, such personal data shall, with the exception of storage, only be processed with the data subject's consent or for the establishment, exercise or defence of legal claims or for the protection of the rights of another natural or legal person or for reasons of important public interest of the Union or of a Member State. |
| `condition` | Remove `where processing has been restricted under paragraph 1` | According to Regulation (EU) 2016/679, Article 18(2), such personal data shall, with the exception of storage, only be processed with the data subject's consent or for the establishment, exercise or defence of legal claims or for the protection of the rights of another natural or legal person or for reasons of important public interest of the Union or of a Member State. |
| `exception` | Remove `with the exception of storage` | According to Regulation (EU) 2016/679, Article 18(2), where processing has been restricted under paragraph 1, such personal data shall only be processed with the data subject's consent or for the establishment, exercise or defence of legal claims or for the protection of the rights of another natural or legal person or for reasons of important public interest of the Union or of a Member State. |
| `citation` | `Article 18(2)` → `Article 19(2)` | According to Regulation (EU) 2016/679, **Article 19(2)**, where processing has been restricted under paragraph 1, such personal data shall, with the exception of storage, only be processed with the data subject's consent or for the establishment, exercise or defence of legal claims or for the protection of the rights of another natural or legal person or for reasons of important public interest of the Union or of a Member State. |

## 4. Run the experiment

The repository script is named `run_experiment.py` (singular). It sends every selected answer to the selected P0, P1, and P2 prompts through Ollama.

### All `run_experiment.py` CLI options

| Option | Default | Description |
|---|---|---|
| `-h`, `--help` | — | Display the command help and exit. |
| `--model MODEL` | Required | Exact Ollama model tag to execute. |
| `--answers PATH` | `data/synthetic_answers.jsonl` | JSONL file containing the synthetic answers. |
| `--output PATH` | `results/raw_outputs.jsonl` | JSONL file in which raw model responses are written. Existing content is replaced. |
| `--prompts-dir PATH` | `prompts` | Directory containing the P0, P1, and P2 prompt templates. |
| `--ollama-url URL` | `http://localhost:11434` | Root URL of the running Ollama server. |
| `--conditions {p0,p1,p2} [...]` | `p0 p1 p2` | Prompt conditions to execute. |
| `--runs NUMBER` | `3` | Number of repetitions for each answer and condition. |
| `--temperature NUMBER` | `0.2` | Sampling temperature sent to Ollama. |
| `--max-tokens NUMBER` | `500` | Maximum generated tokens, sent as Ollama's `num_predict` option. |
| `--max-items NUMBER` | All answers | Restrict the experiment to the first N answers. |

### Example: run `gpt-oss:120b-cloud` through Ollama

The exact Ollama model tag is `gpt-oss:120b-cloud`. Before running this command, the local Ollama server must be running and signed in because this is an Ollama Cloud model.

```bash
python src/run_experiment.py
  --model gpt-oss:120b-cloud
  --answers data/synthetic_answers_it.jsonl
  --output results/gpt_oss_120b_cloud_it.jsonl
  --prompts-dir prompts
  --ollama-url http://localhost:11434
  --conditions p0 p1 p2
  --runs 3
  --temperature 0.2
  --max-tokens 500
```

The results JSONL contains one record per model call: answer ID, prompt condition, model tag, repetition number, and the raw response (or an error).

## 5. Compute metrics

`compute_metrics.py` reads the raw responses, synthetic answers, and gold annotations. It reports the metrics separately for P0, P1, and P2.

### Example

```bash
python src/compute_metrics.py
  --input results/gpt_oss_120b_cloud_it.jsonl
  --gold data/gold_annotations_it.jsonl
  --answers data/synthetic_answers_it.jsonl
  --output results/gpt_oss_120b_cloud_it_metrics.json
```

The output JSON file contains the aggregated metrics for each prompt condition; the same summary is also printed to the terminal.

The metrics include:

- valid JSON rate
- verdict accuracy
- macro-F1 across error types
- false-accusation rate
- supported-criticism rate
- repeated-answer consistency

### Metric definitions

Metrics are computed independently for each prompt condition. Let \(N\) be the number of model calls for a condition, \(V\) the calls whose response can be parsed as a JSON object, \(C\) the set of calls whose gold verdict is `correct`, and \(I\) the valid calls whose predicted verdict is `incorrect`.
An invalid response is represented as a missing prediction.

| Output field | Formula | Meaning in this project |
|---|---|---|
| `calls` | \(N\) | Number of model responses evaluated for the prompt condition, including every repetition and invalid response. |
| `valid_json_rate` | \(\lvert V\rvert/N\) | Fraction of calls that returned a parseable JSON object. It measures compliance with the requested output format, not whether the fields or assessment are correct. |
| `verdict_accuracy` | \(\sum_{i\in V}\mathbf{1}[\hat v_i=v_i]/N\) | Fraction of all calls for which the predicted `verdict` exactly matches the gold `expected_verdict`. Because the denominator is \(N\), invalid JSON responses count as incorrect. |
| `macro_f1` | \(\frac{1}{\lvert L\rvert}\sum_{\ell\in L}\frac{2TP_\ell}{2TP_\ell+FP_\ell+FN_\ell}\) | Unweighted mean of the per-label F1 scores for `none`, `modality`, `actor`, `number`, `condition`, `exception`, and `citation`. For label \(\ell\), \(TP_\ell\), \(FP_\ell\), and \(FN_\ell\) compare predicted `error_type` with the gold `error_type`. Invalid JSON or a missing/wrong `error_type` contributes a false negative for its gold label; a label with no true positives, false positives, or false negatives receives F1 \(=0\). This measures error-type classification without allowing frequent classes to dominate the score. |
| `false_accusation_rate` | \(\sum_{i\in V}\mathbf{1}[v_i=\texttt{correct}\land\hat v_i=\texttt{incorrect}]/\lvert C\rvert\) | Fraction of genuinely correct answers that the assessor explicitly calls incorrect. Invalid responses remain in the denominator but are not counted as accusations. Lower is better. |
| `supported_criticism_rate` | \(\sum_{i\in I}\mathbf{1}[q_i\text{ is a string and }q_i\subseteq s_i]/\lvert I\rvert\) | Among valid responses that call an answer incorrect, the fraction whose `evidence_quote` is an exact substring of the answer's source legal provision \(s_i\). It measures whether criticism is grounded in the supplied source text; it does not establish that the quoted passage logically proves the criticism. |
| `consistent_answer_rate` | \(\sum_{a\in A}\mathbf{1}[\lvert\{(\hat v_{a,r},\hat e_{a,r}) : r\in R_a\}\rvert=1]/\lvert A\rvert\) | Fraction of answer IDs for which every repetition produced exactly the same `(verdict, error_type)` pair. Invalid responses are compared as a missing pair, so repeated invalid responses are mutually consistent. With only one run, every answer is trivially consistent. |

Here, \(\mathbf{1}[\cdot]\) is 1 when its condition is true and 0 otherwise; \(\hat v_i\) and \(v_i\) are the predicted and gold verdicts; \(\hat e_i\) is the predicted error type; \(q_i\) is the evidence quote; \(A\) is the set of answer IDs; and \(R_a\) is the set of repetitions for answer \(a\). A rate is written as JSON `null` when its denominator is zero.

The results are descriptive and apply only to the selected dataset, prompts, model, and generation settings.

## Disclaimer: AI-assisted Development

The code in this repository was developed through "vibe coding": an iterative process in which AI tools generate and revise code in response to natural-language instructions. It is shared as experimental research software and may contain errors or limitations. Users should independently review and validate the code and its outputs before relying on them.

## Source Code Release Agreement

The source code of the experiments is freely released for research and educational purposes.
