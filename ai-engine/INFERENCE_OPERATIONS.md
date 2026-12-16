# Species inference operations

> Updated: input images now pass the three-way presence filter first. See
> [PRESENCE_GATE.md](PRESENCE_GATE.md) for runtime files, results and limitations.

The active classifier supports eight visual/commercial shrimp groups. It does not
measure length, weight, health, disease, color quality or batch uniformity.
Those criteria return "Chưa đánh giá". A confidence score is a model score,
not a measured probability that the answer is correct.

## Identification contract

- Default acceptance threshold: 80%, retained from the previous application
  warning threshold, not selected using the test split.
- Below threshold: `identification_status: uncertain`, `species: Chưa xác định`.
  `candidate_species` is only a suggestion. Backend enforces this rule even for
  responses from an older Python process.
- At/above threshold: `identified`. This does not guarantee a correct answer.
- Missing, incompatible or broken checkpoint: failure, no invented prediction.
- The species classifier alone can confidently misclassify non-shrimp inputs.
  Its confidence threshold is not an out-of-distribution detector. The initial
  presence filter now runs first; it still needs broader negative/real-camera data.
- History saves uncertain results under "Chưa xác định"; the suggestion is saved
  in the description. No database migration is necessary.

## Configuration

### Render

Create a Python **Private Service** from the backend repository in the same
workspace and region as NestJS. Use `ai-engine` as its root directory.

- Build command: `pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu && pip install -r requirements.txt`
- Start command: `uvicorn server:app --host 0.0.0.0 --port ${PORT:-10000}`
- Health check path: `/health`. This endpoint loads and validates the model and
  presence gate before reporting success.

In the NestJS service's Environment settings, set `SHRIMP_AI_ENGINE_URL` to
the Python service's internal address from **Connect → Internal**, with the
`http://` scheme and port. Use the base URL of the Python service. NestJS
appends `/predict` or `/predict-group` to that URL.

The deployed classifier defaults to `models/shrimp_model_best.pt` and the
group segmenter defaults to `models/segmentation_eight_v5/training/weights/best.pt`.
Keep `SHRIMP_GEMINI_VISION_FALLBACK=false` in NestJS to use the Python models
for scanner results. Set it to `true` only if you want Gemini Vision to
handle images when FastAPI and local Python both fail. The chat assistant
uses its own Gemini integration.

Check the Python service's `/health` for `model_file` and `model_version` to
verify the classifier. Then analyze a group photo and check the Python
service logs for a successful `POST /predict-group` to verify group inference.

### Local development

Both FastAPI and CLI fallback use the same Python configuration. Relative model
paths resolve against `ai-engine`, independently of the working directory:

```powershell
$env:SHRIMP_CONFIDENCE_THRESHOLD = '80'
.\venv\Scripts\python.exe server.py
```

Without overrides, `models/shrimp_model_best.pt` is used. If you set overrides,
set the same values in the shell running NestJS for its CLI fallback. Invalid
thresholds fail rather than silently reverting. Restart Python and NestJS after
code updates. Model loading is cached by path/file modification time/size; inference
is serialized per process. `/health` loads and validates the model and returns
the first 12 characters of its SHA256 as `model_version`, plus the threshold.

## Local trial rollout

The selected candidate is `models/species_curated_v1/shrimp_model_best.pt`.
Raw top-1 on the frozen internal test was 81.74% (197/241); macro F1 was 81.47%.
These scores precede the abstention policy. They do not establish the accuracy
of accepted-only predictions, non-shrimp rejection or deployment-camera images.
The candidate is suitable for a local trial, not a claim of validated production
accuracy. No further threshold selection should use the frozen test.

When activating, preserve the old checkpoint under `models/backups/` and record
both SHA256 values in a rollout JSON. To roll back, restore that backup to
`models/shrimp_model_best.pt` and restart Python. Remove a `SHRIMP_MODEL_PATH`
override if it would bypass the restored file. Keep the uncertainty behavior.

## Checks

```powershell
.\venv\Scripts\python.exe scripts/test_predict.py
.\venv\Scripts\python.exe scripts/test_prepare_dataset.py
```

Next data work: expert label review; new real-camera samples; targeted coverage
of freshwater prawns and Metapenaeus; and negative/non-shrimp examples.

## Multiple species in one photo

The scanner's group mode calls `POST /shrimp-analysis/analyze?mode=group` once.
The engine locates individual shrimp bodies, then applies the existing species
classifier and its confidence threshold to each crop. Box coordinates follow
the EXIF-oriented original. If a first pass produces no species labels on a
photo with a longest side below 1600 pixels, the worker scales it proportionally
to 1600 pixels and retries once. A definitive no-shrimp result skips the retry.
The group request allows up to 120 seconds for both passes. Images at least
960 pixels along either axis can get up to eight additional overlapping scans.
When at least three large regions
make up half or more of the full-frame proposals, the worker scans alternate
full-frame views with different orientation and contrast to keep close-up bodies
in view. The worker compares segmented body outlines across views and checks
loose boxes with a crop that softens surrounding detail. The checkboxes filter
the results in the browser. The close-up workflow requires no specific tray color.

Close-ups can also use the optional [Imageomics BioCLIP](https://huggingface.co/imageomics/bioclip)
verifier. It checks three views of each crop and can revise a label to tiger shrimp
or giant freshwater prawn when the views agree and the score is high. Unidentified
bodies get a second check with a slightly tighter crop. The existing classifier
supplies the other groups. Prepare the vision-only checkpoint once with
`pip install open_clip_torch==3.2.0` and
`python scripts/export_group_species_verifier.py models/bioclip/group_species_verifier.pt`.
The Docker build exports this checkpoint at the pinned BioCLIP revision and
includes the pinned MobileSAM weights. The running container loads the prepared
weights locally.
Inference loads this local checkpoint with PyTorch. Use `SHRIMP_GROUP_VERIFIER_PATH`
for another path or `SHRIMP_GROUP_VERIFIER=0` to disable it.

Overlapping boxes and unresolved group scans can use Grounding DINO Tiny to
propose new body crops. The existing shrimp classifier assigns species labels.
Install the Python requirements and populate the cache once from `ai-engine`,
using the same account as the Python worker.

```powershell
python -c "from huggingface_hub import snapshot_download; from scripts.group_localizer import MODEL_ID, MODEL_REVISION; snapshot_download(MODEL_ID, revision=MODEL_REVISION, allow_patterns=['*.json', '*.txt', 'model.safetensors'])"
```

The download is approximately 690 MB. Inference uses only cached files. When
the original scan finds no labels, classification of the original crop also
requires a body mask and checks for conflicting species labels with BioCLIP.
The worker uses its regular scan when the localizer cache is missing or
`SHRIMP_GROUP_LOCALIZER=0` is set.

For crowded photos, the worker can retry unresolved crops after isolating the
foreground with MobileSAM. Put the checkpoint in `models/mobile_sam.pt`:

```powershell
curl.exe -fL https://github.com/ultralytics/assets/releases/download/v8.4.0/mobile_sam.pt -o models/mobile_sam.pt
```

An added species label requires agreement across the masked classifier views
and a positive BioCLIP confirmation. The worker skips this retry if either
checkpoint is missing.

When a crowded scan labels only one or two bodies and still has unresolved
regions, the worker also scans the center at a closer scale. It adds only
previously uncounted regions that are visible in the mirrored crop and have
matching species labels from the aligned body and its tight source crop.

The group worker expects the local `models/segmentation_eight_v5/training/weights/best.pt`
checkpoint by default. For a deployment with the weights stored separately, set
`SHRIMP_GROUP_MODEL_PATH` to its absolute path or a path relative to `ai-engine`.
Set it in the Python worker environment and in the NestJS environment if it can
launch the Python script as a fallback. The checkpoint is experimental, and
crowded or overlapping shrimp may be missed or assigned the wrong group.
