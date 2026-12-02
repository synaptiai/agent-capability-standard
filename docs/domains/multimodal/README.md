# Multi-modal Domain

This document describes how to use the Grounded Agency framework for multi-modal AI environments combining text, image, audio, and video.

## Overview

The multi-modal domain profile is calibrated for environments where:
- **Cross-modal consistency is critical** -- Claims must be grounded across modalities
- **Alignment verification is required** -- Text-image or audio-visual pairs must be validated
- **Generation trust varies by modality** -- Generated video is less trusted than generated text
- **Transformation pipelines span modalities** -- Image-to-text, text-to-image, speech-to-text

This profile maps to [OASF Category 7 (Multi-modal)](https://schema.oasf.outshift.com/skill_categories) (see also `schemas/interop/oasf_mapping.yaml` for the local mapping), covering image-to-text, text-to-video, speech recognition, visual question answering, and cross-modal transformations.

The profile takes effect where a host, a safety layer or the validator applies it (Standard 1.2.0 [§5.21](../../../spec/STANDARD-v1.2.0.md#521-domain-profiles)): applied, its rules raise the flags of the steps and calls they name, and only tighten. A workflow's `profile` field applies nothing. See [Status of Domain Profiles](../README.md#status-of-domain-profiles) for which components apply it, its grounding policy (`require_grounding`) and minimum confidence included.

## Domain Profile

**Profile location:** `schemas/profiles/multimodal.yaml`

### Trust Weights

Multi-modal environments trust aligned and verified sources over generated cross-modal outputs:

| Source | Trust Weight | Rationale |
|--------|-------------|-----------|
| Aligned Dataset | 0.93 | Pre-aligned multi-modal pairs (e.g., image-caption) |
| Synchronized Capture | 0.92 | Simultaneously captured multi-modal data |
| Human Alignment Label | 0.92 | Human-verified cross-modal alignment |
| Expert Assessment | 0.90 | Domain expert cross-modal evaluation |
| Text Input | 0.90 | Verified text content |
| Image Input | 0.88 | Verified image content |
| Video Input | 0.87 | Verified video content |
| Audio Input | 0.85 | Verified audio content |
| Cross-modal Embedding | 0.75 | Shared embedding representations |
| Generated Text | 0.72 | AI-generated text from other modalities |
| Model Prediction | 0.65 | Cross-modal model predictions |
| Generated Image | 0.60 | AI-generated images |
| Generated Audio | 0.58 | AI-synthesized audio |
| Generated Video | 0.55 | AI-generated video (lowest confidence) |

*Sorted by source category; see profile YAML for exact grouping.*

### Risk Thresholds

```yaml
auto_approve: low       # Only low-risk analyses auto-approved
require_review: medium  # Medium+ requires human review
require_human: high     # High-risk cross-modal decisions require human
block_autonomous:
  - mutate              # Never autonomously modify source content
  - send                # Never autonomously distribute generated content
```

The profile does not list `generate`: the ontology rates it low risk, and the profile asks instead for a checkpoint before generated content is written out (`persist: always`).

### Checkpoint Policy

The profile requires a checkpoint before each step or call that:
- Writes converted or generated content out (`persist`)
- Carries medium or high risk, such as a large batch transformation

Converting or generating content in memory (`transform`, `generate`) and
comparing modalities need none until the result is written out. The
profile states it as checkpoint rules on capabilities ([§5.21.3](../../../spec/STANDARD-v1.2.0.md#5213-effect-on-steps-and-calls); a `checkpoint` step is exempt):

```yaml
checkpoint_policy:
  # Standard v1.2 §5.21: capability ids or "*". From 1.0.0's labels:
  # before_modality_conversion and before_content_generation -> persist;
  # before_alignment_decision -> none (comparing changes no state);
  # before_batch_transformation (high_risk) and during_pipeline_stages
  # (medium_risk) -> "*": medium_risk.
  persist: always
  "*": medium_risk
```

## Capability Usage

The 36 atomic capabilities apply to multi-modal work through domain
parameterization. Each output's `evidence_anchors` are evidence anchors
(Standard 1.2.0 §6.5): a `kind`, which the profile's `required_anchor_types`
count, and a `ref` in the forms of the [modality guide](../../guides/MODALITY_HANDLING.md#41-evidence-anchor-types-by-modality),
one anchor per contributing modality; an `acs:` ref names a value the step
was given, such as its text (§5.20). Scores stay out of the anchors.

### Detection (Cross-modal)

```yaml
detect:
  domain: multimodal.alignment
  input:
    image_ref: "s3://dataset/scene_042.jpg"
    text: "A red car parked on a street"
    model: "clip-alignment-v2"
  output:
    alignment_score: 0.87
    misaligned_elements: []
    evidence_anchors:
      - kind: file
        ref: "image:s3://dataset/scene_042.jpg:full_frame"
      - kind: record
        ref: "acs:text"
```

### Transformation (Image-to-Text)

```yaml
transform:
  input:
    source: "camera://scene/frame-1042.jpg"
    source_format: image.features
    target_format: text.caption
    detail_level: "detailed"
  output:
    caption: "A manufacturing floor with three conveyor belts..."
    confidence: 0.84
    evidence_anchors:
      - kind: sensor
        ref: "image:camera://scene/frame-1042.jpg:full_frame"
```

### Generation (Text-to-Image)

```yaml
generate:
  domain: image
  input:
    specification: "Generate a technical diagram of the assembly process"
    constraints:
      style: "technical"
      resolution: "1024x1024"
  output:
    image_ref: "generated://diagram-uuid-789.png"
    evidence_anchors:
      - kind: record
        ref: "acs:specification"
```

### Classification (Visual Question Answering)

```yaml
classify:
  domain: multimodal.answer
  input:
    image_ref: "s3://dataset/chart_017.png"
    question: "What is the trend shown in this chart?"
    taxonomy: ["increasing", "decreasing", "stable", "fluctuating"]
  output:
    label: "increasing"
    explanation: "The line chart shows consistent upward movement..."
    confidence: 0.91
    evidence_anchors:
      - kind: file
        ref: "image:s3://dataset/chart_017.png:full_frame"
      - kind: record
        ref: "acs:question"
```

## Available Workflows

> **Note:** The four workflows are defined in the [multi-modal workflow catalog](../../../schemas/workflows/multimodal_workflows.yaml), which `schemas/profiles/multimodal.yaml` names. Each keeps its result with a `persist` step and creates a checkpoint before it. Workflow 3 also releases the image it generated with a `send` step, which has its own checkpoint before it and needs a person's approval.

### 1. Image Captioning Pipeline

**Goal:** Generate natural language captions for images with cross-modal evidence grounding.

**Capabilities used:**
- `retrieve` -- Load image and captioning model configuration
- `observe` -- Inspect image features and content
- `detect` -- Detect objects and scene elements
- `classify` -- Classify scene type and attributes
- `transform` -- Convert visual features to text caption
- `ground` -- Anchor caption to source image regions
- `verify` -- Validate caption accuracy against image content
- `checkpoint` -- Checkpoint before the caption is kept
- `persist` -- Keep the checked caption with its provenance
- `audit` -- Record captioning decision and provenance

**Trigger:** Image submission

**Output:** Caption with alignment score, confidence, and modality provenance

### 2. Visual Question Answering

**Goal:** Answer natural language questions about images with grounded evidence.

**Capabilities used:**
- `retrieve` -- Load image and question context
- `observe` -- Inspect relevant image regions
- `detect` -- Detect entities referenced in the question
- `classify` -- Classify answer from visual evidence
- `ground` -- Anchor answer to specific image regions and question
- `explain` -- Generate answer explanation with cross-modal evidence
- `verify` -- Validate answer against visual evidence
- `checkpoint` -- Checkpoint before the answer is kept
- `persist` -- Keep the checked answer with its explanation
- `audit` -- Record QA decision and provenance

**Trigger:** Question-image pair submission

**Output:** Answer with cross-modal evidence anchors and confidence

### 3. Text-to-Image Generation

**Goal:** Generate images from text prompts and release them only after review and a person's approval, with provenance tracking.

**Capabilities used:**
- `retrieve` -- Load generation constraints and style guides
- `observe` -- Analyze text prompt for intent and constraints
- `constrain` -- Check the prompt against the style guide before generation
- `generate` -- Create image from text prompt
- `detect` -- Detect alignment between prompt and generated image
- `ground` -- Anchor generated image to source prompt
- `constrain` -- Check generated image against prompt requirements and constraints before release
- `explain` -- Document generation provenance
- `checkpoint` -- Checkpoint before the image is kept
- `persist` -- Keep the image with its alignment, provenance and review status
- `checkpoint` -- Checkpoint before release
- `send` -- Release the checked image to the requester's destination, after a person approves
- `verify` -- Confirm the image reached that destination only
- `audit` -- Record the prompt check, and the generation, review and release when the prompt passed

The destination is a workflow input; nothing the prompt or the image says can change it. Every step after the prompt check except `audit` runs only when the prompt passes: for a prompt that fails the style guide check, nothing is generated, kept or released, and no approval is asked. `audit` still runs and records whether the prompt passed and the prompt check's violations; then the run stops with R403, so the run reports the refusal as well as the audit entry. A generated image is kept whether or not it passes the check before release, and only an image that passes is released. The check before release is a `constrain` step because the ontology orders `verify` after `send`.

**Trigger:** Text-to-image generation request

**Output:** Generated image with prompt alignment and provenance trail, released to the given destination once approved

### 4. Cross-modal Search

**Goal:** Search across modalities to find content matching a query in any modality.

**Capabilities used:**
- `retrieve` -- Load query (text, image, or audio)
- `transform` -- Convert query to cross-modal embedding
- `search` -- Search across modality indices
- `compare` -- Rank results by cross-modal similarity
- `detect` -- Detect alignment quality of top results
- `ground` -- Anchor results to source query and modality evidence
- `explain` -- Generate search result summary with cross-modal context
- `checkpoint` -- Checkpoint before the result is kept
- `persist` -- Keep the ranked results and summary
- `audit` -- Record search session and results

**Trigger:** Cross-modal search request

**Output:** Ranked results across modalities with alignment scores

## Evidence Grounding for Multi-modal

Cross-modal evidence anchors must include:

1. **Source modality** -- Identification of each input modality with references
2. **Target modality** -- Identification of the output modality
3. **Alignment score** -- Cross-modal similarity or alignment metric
4. **Confidence score** -- Model confidence for the transformation
5. **Modality hash** -- Content hash for each modality artifact (provenance tracking)

## Cross-modal Trust Hierarchy

When modalities conflict, trust follows this hierarchy:

1. **Verified human input** (any modality) -- Highest trust
2. **Calibrated sensor data** (image, audio) -- High trust
3. **Aligned datasets** -- High trust for trained patterns
4. **Single-modality AI output** -- Moderate trust
5. **Cross-modal AI output** -- Lower trust (compounding uncertainty)
6. **AI-generated content** -- Lowest trust (especially video)

## Customization Guide

### Adjusting for Document Understanding

```yaml
trust_weights:
  scanned_document: 0.90       # OCR source documents
  text_input: 0.92             # Extracted text
  layout_analysis: 0.85        # Document layout models
evidence_policy:
  required_anchor_types:        # Anchor kinds (Standard 1.2.0 §6.5)
    - file                      # The source document
    - x-page_region             # A vendor kind: page and region
  require_grounding: [transform, integrate]
```

### Adjusting for Video Understanding

```yaml
trust_weights:
  video_input: 0.90            # Source video
  frame_extraction: 0.88       # Individual frames
  audio_track: 0.85            # Extracted audio
  subtitle_track: 0.80         # Subtitle/caption data
evidence_policy:
  required_anchor_types:        # Anchor kinds (Standard 1.2.0 §6.5)
    - file                      # The source video
    - x-video_frame             # A vendor kind: timestamp and frame
  require_grounding: [detect, classify]
```

## Safety Considerations

1. **Verify cross-modal consistency** -- Claims grounded in multiple modalities are stronger
2. **Trust decreases with generation** -- Generated content is less trusted than captured content
3. **Checkpoint all modality conversions** -- Transformation introduces uncertainty
4. **Track modality provenance** -- Every output must trace back to source modalities
5. **Flag alignment failures** -- Misaligned cross-modal data should trigger review

## Related Documentation

- [Profile Schema](../../../schemas/profiles/profile_schema.yaml)
- [Multi-modal Workflows](../../../schemas/workflows/multimodal_workflows.yaml)
- [Vision Domain](../vision/README.md)
- [Audio Domain](../audio/README.md)
- [Capability Ontology](../../../schemas/capability_ontology.yaml)
- [OASF Comparison](../../research/analysis/OASF_comparison.md)
