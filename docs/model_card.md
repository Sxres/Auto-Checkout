# Model card

| Field | Entry |
| --- | --- |
| Model | YOLO11s object detector, COCO-pretrained, first 10 layers frozen, image size 640 |
| Live version | `20261211T005348Z`, published 2026-12-11, 6 products, 808 training images |
| Intended use | Recognizing one grocery item swiped under a top-down camera at a staffed self-checkout, with simulated payment |
| Out of scope | Several items in one frame, mostly white products on the white kiosk surface, produce sold by weight, and unattended checkout with real payment |
| Training data | Kiosk videos filmed by the team, about 30 s per product for training and 15 s for validation, labelled automatically by YOLOE-11l at 3 frames per second. Half the training images get motion blur. |
| Evaluation | Recorded swipe clips (five 3 s swipes per product) replayed through the kiosk's vote at 15 fps. 28 of 30 right, 2 wrong, 0 rescans at vote 2.0 and confidence 0.35. Validation mAP50 0.968 and mAP50-95 0.873 for the picked seed. |
| Known limits | The swipe clips come from the same session as the training video, so scores are optimistic. Dim light and low-resolution webcams reduce detection. Nutella has been charged as White Zero Sugar Monster, Betty Crocker cake mix as Catelli pasta, and, on the previous model, Coca-Cola as ketchup. |
| Safeguards | Confidence floor 0.55, vote 2.5 to charge, review queue for unsure and removed items, swipe gate before release, rollback from the console |
| Owner and sign-off | Our team, as the company providing the service. Sign-off on the Retraining page before promotion is the target; the console does not have that step yet. |

The swipe results above were measured before commit `ff34f9c` raised the live settings to confidence 0.55 and vote 2.5.

## Per-product check

The acceptable gap is that no product falls more than 20 points below the overall rate.

| Product | Clips | Right | Wrong | Rescan | Right rate | Within the gap? |
| --- | --- | --- | --- | --- | --- | --- |
| Coca Cola Zero Sugar 355ml | 5 | 5 | 0 | 0 | 100% | Yes |
| Nutella 375g | 5 | 4 | 1 | 0 | 80% | Yes |
| Kirkland Water Bottle 500ml | 5 | 5 | 0 | 0 | 100% | Yes |
| Catelli Protein Pasta 340g | 5 | 5 | 0 | 0 | 100% | Yes |
| Betty Crocker Chocolate Cake Mix 375g | 5 | 4 | 1 | 0 | 80% | Yes |
| White Zero Sugar Monster Energy 473ml | 5 | 5 | 0 | 0 | 100% | Yes |
| All products | 30 | 28 | 2 | 0 | 93% | Baseline |

With only 5 clips per product, one wrong swipe moves a product's rate by 20 points. The previous model (`20261209T223006Z`, 15 products) had its lowest result on Coca-Cola 330ml, with 2 of 5 swipes right, which would have failed the gap.

## Running the model locally

The recognition VM loads the live model from the cloud bucket. The local Docker Compose setup serves the same weights and product catalog, downloaded from the repository's `model-20261211T005348Z` release and checked against their SHA-256.
