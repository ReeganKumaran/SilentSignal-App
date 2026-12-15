# Adaption: what it can and cannot do for SilentSignal

Checked against the official docs at https://docs.adaptionlabs.ai (llms-full.txt) on 2026-12-13.

## Finding

- Adaption's training product, **AutoScientist**, fine-tunes **LLMs** (Gemma, Llama, Mistral,
  gpt-oss, Qwen and others; 3B to 120B parameters) with SFT or DPO on **prompt/completion** rows.
  Most models need **at least 1,000 rows**.
- It does **not** train tabular classifiers such as our logistic regression, and an LLM checkpoint
  cannot run our 1 Hz real-time loop on a laptop.
- **Decision:** the real-time fusion model is trained locally with scikit-learn
  (`training/train.py`). Adaption is used only as an **optional offline comparison**: an LLM
  fine-tuned to label the same feature windows. It is the first thing to cut if time is short.

## Steps (only if there is time)

1. Record sessions and build the dataset:
   ```
   make train                       # builds data/models/dataset.csv
   .venv/bin/python -m training.export_adaption   # -> data/models/adaption_dataset.csv
   ```
   The CSV has `instruction` (feature summary + task) and `response` (`calm` /
   `mild_discomfort` / `strong_pain`) columns, plus `person`.
2. For a fair comparison, hold out one person: split `adaption_dataset.csv` into
   `adaption_train.csv` (all other people) and `adaption_test.csv` (the held-out person).
3. Install the SDK and set the key (never commit it):
   ```
   .venv/bin/pip install adaption
   export ADAPTION_API_KEY="..."
   ```
4. Upload with raw processing and train (documented "Run on non-adapted data" flow):
   ```python
   from adaption import Adaption
   client = Adaption()
   dataset = client.datasets.upload_file(
       "data/models/adaption_train.csv",
       processing_mode="raw",
       column_mapping={"prompt": "instruction", "completion": "response"},
   )
   client.datasets.wait_for_completion(dataset.dataset_id)
   run = client.autoscientist.create(dataset_id=dataset.dataset_id)
   run = client.autoscientist.wait_for_completion(run.id)
   print(run.status, run.best_win_rate)
   ```
5. Download the checkpoint (`client.autoscientist.with_streaming_response.download(run.id)`),
   run it on `adaption_test.csv`, and compare its per-second accuracy with the local model's
   confusion matrix in `docs/METRICS.md`. Record the real result here; do not estimate it.

## Result

Not run yet.
