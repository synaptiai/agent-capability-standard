# Vision Domain

This document describes how to use the Grounded Agency framework for computer vision and image processing environments.

## Overview

The vision domain profile is calibrated for environments where:
- **Visual evidence is primary** -- Detections and classifications are anchored to image regions
- **Spatial grounding matters** -- Bounding boxes and pixel evidence provide accountability
- **Source quality varies widely** -- Calibrated cameras vs. generated imagery have very different trust levels
- **Generation requires oversight** -- AI-generated images need checkpoint-before-create policies

This profile maps to [OASF Category 2 (Computer Vision)](https://schema.oasf.outshift.com/skill_categories) (see also `schemas/interop/oasf_mapping.yaml` for the local mapping), covering image segmentation, object detection, image generation, and visual transformations.

The profile takes effect where a host, a safety layer or the validator applies it (Standard 1.2.0 [§5.21](../../../spec/STANDARD-v1.2.0.md#521-domain-profiles)): applied, its rules raise the flags of the steps and calls they name, and only tighten. A workflow's `profile` field applies nothing. See [Status of Domain Profiles](../README.md#status-of-domain-profiles) for which components apply it, its grounding policy (`require_grounding`) and minimum confidence included.

## Domain Profile

**Profile location:** `schemas/profiles/vision.yaml`

### Trust Weights

Vision environments trust calibrated capture systems over processed or synthetic sources:

| Source | Trust Weight | Rationale |
|--------|-------------|-----------|
| Calibrated Camera | 0.95 | Fixed, calibrated industrial/scientific cameras |
| LiDAR Scan | 0.94 | High geometric accuracy point clouds |
| Stereo Camera | 0.93 | Depth-enabled stereo vision |
| Satellite Imagery | 0.92 | Verified satellite/aerial providers |
| Screen Capture | 0.90 | Screenshots with known provenance |
| Digital Camera | 0.88 | Standard digital photography |
| Annotated Image | 0.85 | Human-annotated image data |
| Smartphone Camera | 0.82 | Mobile device cameras |
| Crowd Annotation | 0.72 | Crowdsourced annotations |
| Augmented Image | 0.70 | Augmented/transformed training data |
| Model Prediction | 0.65 | Predictions from other ML models |
| Synthetic Image | 0.60 | AI-generated or synthetic imagery |
| Ground Truth Label | 0.95 | Verified ground truth annotations |
| Expert Annotation | 0.90 | Domain expert visual annotations |

*Sorted by source category; see profile YAML for exact grouping.*

### Risk Thresholds

```yaml
auto_approve: low       # Only low-risk visual analysis auto-approved
require_review: medium  # Medium+ requires human review
require_human: high     # High-risk visual decisions require human
block_autonomous:
  - mutate              # Never autonomously modify source imagery
  - send                # Never autonomously distribute visual content
```

### Checkpoint Policy

The profile requires a checkpoint before each step or call that:
- Modifies source imagery (`mutate`)
- Writes a final classification or a generated image out (`persist`)
- Carries medium or high risk, such as a large batch

Classifying or generating an image in memory (`classify`, `generate`) needs
none until the result is written out. The profile states it as checkpoint rules on capabilities ([§5.21.3](../../../spec/STANDARD-v1.2.0.md#5213-effect-on-steps-and-calls); a `checkpoint` step is exempt):

```yaml
checkpoint_policy:
  # Standard v1.2 §5.21: capability ids or "*". From 1.0.0's labels:
  # before_image_modification -> mutate; before_classification_output and
  # before_generation -> persist; before_batch_processing (high_risk) and
  # during_pipeline_stages (medium_risk) -> "*": medium_risk.
  mutate: always
  persist: always
  "*": medium_risk
```

## Capability Usage

The 36 atomic capabilities apply to vision through domain parameterization.
Each output's `evidence_anchors` are evidence anchors (Standard 1.2.0 §6.5):
a `kind`, which the profile's `required_anchor_types` count, and a `ref` in
the forms of the [modality guide](../../guides/MODALITY_HANDLING.md#41-evidence-anchor-types-by-modality);
an `acs:` ref names a value the step was given, such as its prompt
(§5.20). Other data stay out of the anchors.

### Detection

```yaml
detect:
  domain: image.object
  input:
    image_ref: "camera://line-4/frame-12847"
    model: "yolov8-custom"
  output:
    detections:
      - label: "defect_crack"
        bounding_box: [120, 45, 180, 90]
        confidence: 0.92
    evidence_anchors:
      - kind: sensor
        ref: "image:camera://line-4/frame-12847:bbox:120,45,180,90"
```

### Classification

```yaml
classify:
  domain: image.scene
  input:
    image_ref: "s3://dataset/img_0042.jpg"
    taxonomy: ["indoor", "outdoor", "aerial"]
  output:
    label: "outdoor"
    confidence: 0.89
    evidence_anchors:
      - kind: file
        ref: "image:s3://dataset/img_0042.jpg:full_frame"
```

### Generation

```yaml
generate:
  domain: image
  input:
    prompt: "Industrial component schematic, technical drawing style"
    constraints:
      resolution: "1024x1024"
      style: "technical"
  output:
    image_ref: "generated://uuid-abc123"
    evidence_anchors:
      - kind: record
        ref: "acs:prompt"
```

### Transformation

```yaml
transform:
  domain: image
  input:
    source: "camera://raw/frame-001.raw"
    operations: ["denoise", "normalize", "resize"]
  output:
    image_ref: "processed://frame-001.png"
    operations_applied: ["denoise", "normalize", "resize"]
    evidence_anchors:
      - kind: sensor
        ref: "image:camera://raw/frame-001.raw:full_frame"
```

## Available Workflows

> **Note:** The four workflows are defined in the [vision workflow catalog](../../../schemas/workflows/vision_workflows.yaml), which `schemas/profiles/vision.yaml` names. Each keeps its result with a `persist` step and creates a checkpoint before it. Workflow 4 also releases the image it generated with a `send` step, which has its own checkpoint before it and needs a person's approval.

### 1. Image Classification Pipeline

**Goal:** Classify images into predefined categories with evidence grounding.

**Capabilities used:**
- `retrieve` -- Load image and reference taxonomy
- `observe` -- Inspect image features
- `detect` -- Detect objects and regions of interest
- `classify` -- Assign category labels with confidence
- `ground` -- Anchor classification to visual evidence
- `explain` -- Generate classification report
- `checkpoint` -- Checkpoint before the result is kept
- `persist` -- Keep the grounded classification result
- `audit` -- Record classification decision

**Trigger:** Image submission or batch schedule

**Output:** Classification label with confidence and visual evidence anchors

### 2. Object Detection Pipeline

**Goal:** Detect and localize objects within images with bounding box evidence.

**Capabilities used:**
- `retrieve` -- Load image and detection model
- `detect` -- Detect objects with bounding boxes
- `classify` -- Classify each detected object
- `measure` -- Quantify detection confidence
- `ground` -- Anchor detections to image regions
- `verify` -- Validate detections against thresholds
- `explain` -- Generate detection report
- `checkpoint` -- Checkpoint before the result is kept
- `persist` -- Keep the checked detection result
- `audit` -- Record detection results

**Trigger:** Image or video frame submission

**Output:** Detected objects with bounding boxes, labels, and confidence scores

### 3. Visual Quality Inspection

**Goal:** Inspect visual inputs for defects or quality deviations.

**Capabilities used:**
- `retrieve` -- Load reference specifications
- `observe` -- Capture inspection image
- `detect` -- Identify visual defects
- `compare` -- Compare against quality standards
- `classify` -- Recommend disposition (pass/fail/review)
- `ground` -- Anchor findings to image regions
- `explain` -- Generate inspection report
- `checkpoint` -- Checkpoint before the result is kept
- `persist` -- Keep the disposition recommendation and report
- `audit` -- Record inspection cycle

**Trigger:** Batch completion or continuous inspection

**Output:** Disposition recommendation with defect evidence. Acting on the disposition is a person's decision outside the workflow.

### 4. Image Generation Review

**Goal:** Generate images from prompts and release them only after review and a person's approval.

**Capabilities used:**
- `retrieve` -- Load generation constraints and style guides
- `constrain` -- Check the prompt against the style guide before generation
- `generate` -- Create image from prompt
- `ground` -- Anchor generated image to source prompt
- `constrain` -- Check generated image against constraints before release
- `explain` -- Document generation provenance
- `checkpoint` -- Checkpoint before the image is kept
- `persist` -- Keep the image with its provenance and review status
- `checkpoint` -- Checkpoint before release
- `send` -- Release the checked image to the requester's destination, after a person approves
- `verify` -- Confirm the image reached that destination only
- `audit` -- Record the prompt check, and the generation, review and release when the prompt passed

The destination is a workflow input; nothing the prompt or the image says can change it. Every step after the prompt check except `audit` runs only when the prompt passes: for a prompt that fails the style guide check, nothing is generated, kept or released, and no approval is asked. `audit` still runs and records whether the prompt passed and the prompt check's violations; then the run stops with R403, so the run reports the refusal as well as the audit entry. A generated image is kept whether or not it passes the check before release, and only an image that passes is released. The check before release is a `constrain` step because the ontology orders `verify` after `send`.

**Trigger:** Generation request

**Output:** Generated image with provenance trail and review status, released to the given destination once approved

## Evidence Grounding for Vision

Visual evidence anchors must include:

1. **Image reference** -- URI or hash of the source image
2. **Bounding box** -- Spatial coordinates for region-specific claims
3. **Confidence score** -- Model confidence for each detection/classification
4. **Pixel evidence** -- Segmentation masks or attention maps when applicable

## Customization Guide

### Adjusting for Medical Imaging

```yaml
trust_weights:
  dicom_source: 0.96        # DICOM-compliant medical imaging
  calibrated_camera: 0.95
  expert_annotation: 0.94   # Radiologist annotations
```

### Adjusting for Autonomous Vehicles

```yaml
trust_weights:
  lidar_scan: 0.96          # Primary sensor for self-driving
  calibrated_camera: 0.94
  radar_return: 0.92
checkpoint_policy:             # Capability ids or "*" (Standard 1.2.0 §5.21)
  persist: always               # Classification output written out: safety-critical
  mutate: always                # Image modification
  "*": high_risk
```

## Safety Considerations

1. **Always ground** detections to specific image regions with bounding boxes
2. **Never trust synthetic images** at the same level as captured images
3. **Checkpoint before generation** -- AI-generated images should be reviewed
4. **Maintain provenance** -- Track the full pipeline from capture to classification
5. **Flag low confidence** -- Detections below `minimum_confidence` (0.80) require review

## Related Documentation

- [Profile Schema](../../../schemas/profiles/profile_schema.yaml)
- [Vision Workflows](../../../schemas/workflows/vision_workflows.yaml)
- [Capability Ontology](../../../schemas/capability_ontology.yaml)
- [OASF Comparison](../../research/analysis/OASF_comparison.md)
