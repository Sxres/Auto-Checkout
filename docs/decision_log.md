# Decision log

Each row is a decision that changed how Auto Vision Checkout is built or run, dated by the commit that carried it out. Add a row in the same pull request as any new decision, including ones made in a meeting or an issue.

| Date | Decision | Alternatives and why chosen | Phase and framework | Commit |
| --- | --- | --- | --- | --- |
| 2026-11-09 | Build the kiosk and console in Svelte, the API in FastAPI, and detection with Ultralytics YOLO | Streamlit; Svelte gives full control of the kiosk screen and the manager console | 4, serving | 5b0e65d |
| 2026-11-12 | Lock Python dependencies with uv and uv.lock | pip with a requirements file; uv pins every version and fetches the right Python | 8, dependencies | f626ea9 |
| 2026-11-17 | YOLO11s with a frozen backbone, trained on 30 s videos | YOLO11n and YOLO11m, 15 s videos; 11s on 30 s videos got 53 of 60 swipes right, the most of any setup | 3, model layer | 16f50d0 |
| 2026-11-18 | Recognize one swiped item from a live stream | Several stationary items counted in one still (early proposal); swiping one item matches how current self-checkouts work | 3, ingestion | 3607f86 |
| 2026-11-19 | Train on raw auto-labels with no hand check | Hand-checked labels; 8 seeds each showed no measurable difference (Mann-Whitney p of 0.10 or more) | 3, transformation | c3966ae |
| 2026-11-23 | Deploy the capture API to AWS, with the catalog as a file in the store instead of DynamoDB | AWS as designed in Assignment 3; DynamoDB was too complex for the data and added cost and another service to manage | 2, environment | 8d8191b |
| 2026-11-30 | Move the capture stack from AWS to GCP | Stay on AWS; AWS rejected the team's request for a GPU allowance, and GCP gave a quota of 1 GPU | 2, environment | 777004e |
| 2026-12-02 | Request-based billing on Cloud Run and a 30-minute cap on Pub/Sub retries | Instance-based billing charges while idle; uncapped retries looped on a bad message | 7, cost | 7286d4e |
| 2026-12-03 | Gate every retrain on swipe clips with the kiosk's voting rule, at a 75% floor | Validation mAP50 did not predict swipes; a 90% floor was out of reach on the 25 clips | 3, training and serving | 677ebd0 |
| 2026-12-04 | Recognition on a CPU VM, with the L4 VM started only for retrains | One GPU VM for both; the GPU quota is 1, and the CPU VM ran YOLO11s at about 20 fps | 2 and 7, cost and capacity | 0130ce4 |
| 2026-12-04 | Motion-blur augmentation on half the training images | No blur; seed 0 went from 57 right and 4 wrong to 64 right and 3 wrong | 3, feature logic | faf3e04 |
| 2026-12-04 | Threshold alerts and kiosk heartbeats in the console | Not recorded yet | 8, observability | 65f5430 |
| 2026-12-09 | Roll back by promoting any gated model from the console | Republishing weights by hand from a terminal | 4, rollback | c2f6199 |
| 2026-12-09 | Stream at 15 fps and run the swipe vote on the server | One frame at a time (about 5 fps), which got 9 of 20 clips right against 17 at 11 to 15 fps | 7, performance | c3ad32e |
| 2026-12-09 | Serve the model with OpenVINO on the CPU VM | PyTorch at 50 ms a frame against 16 ms with OpenVINO | 7, performance | 094ca85 |
| 2026-12-09 | Stop publishing metrics from the recognition VM | Grant write access; every write failed with 403 under the read-only account | 8, monitoring | 49e1c83 |
| 2026-12-11 | Raise the confidence floor to 0.55 and the vote to 2.5 | Keep 0.35 and 2.0; after OpenVINO raised the stream to 15 fps, a swipe gave the vote more frames and false positives rose | 3, model layer | ff34f9c |
| 2026-12-16 | Restore the swipe gate to at least 90% of clips right and at most 5% wrong | Keep 75% and 10%; the looser limits ran from 2026-12-03 while testing the pipeline, and the live model meets 90% and 5% at current settings | 3, training and serving | 05dcfa3 |
| 2026-12-16 | Name Gregorius Reynard Lin as model owner with post-promotion report review | Leave ownership as "our team"; Phase 6 requires a named owner, and the owner approves gate thresholds, reviews each new model's report.json, and rolls back if needed until the console adds pre-promotion sign-off | 6, governance | docs/model_card.md |

## As designed (Assignment 3) and as built

| Part | As designed | As built | Reason for the difference |
| --- | --- | --- | --- |
| Cloud platform | AWS | GCP | AWS rejected the team's request for a GPU allowance; GCP gave a quota of 1 GPU |
| Scanning | One item passed under the camera at a time (kiosk mockup), with item counting still on the roadmap | One item swiped through a 15 fps stream, charged by a vote across frames | Swiping one item matches how current self-checkouts work, and the vote stops a single false detection from charging an item |
| Accuracy target | No accuracy target stated | At least 90% of swipes right and at most 5% wrong | Those were the project's original targets (issue #16 and ml/README.md). The gate ran at 75% and 10% at first so the team could test the full pipeline while improving the model |
| Latency target | No latency target stated | A frame answered in 110 ms (p95) with 4 kiosks in the load test | Swipes need several frames a second, so latency is set per frame |
| Structured records | DynamoDB | JSON files in the bucket, updated with conditional writes | DynamoDB was more complex than the data needs, and it adds cost and another service to manage |
| Inference | Amazon SageMaker endpoint | Compute Engine CPU VM with OpenVINO | GPU quota of 1, kept for training; OpenVINO brought CPU inference to 16 ms |
| Retraining | Amazon SageMaker retrain and evaluate | L4 VM started by the console, 3 seeds, swipe gate, then powered off | The GPU only bills during a run (about US$0.40 for one) |
| Labelling | Automatic annotation from Week 1 (roadmap) | Automatic labels, compared once against 433 hand-checked boxes | As planned; models trained on auto-labels matched hand labels over 8 seeds |
| Monitoring | Kiosk, API, and inference metrics with staff alerts | Built as designed, except recognizer metrics are off | The recognition VM's account is read-only |
