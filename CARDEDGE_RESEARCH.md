# CardEdge research (milestone 12.1, Experiment 2, phase A)

Targeted research for one question: why a border-geometry network trained only on procedural cards (CardEdge-M0) fails on real fi-7160 scans, and which established methods should fix it. Written on 2027-01-01 after the phase B forensics (CARDEDGE_EXPERIMENT_2.md section 2), so the evidence from our own data shapes what is tested now.

**Method and limits.** Nine web searches this session (standard mode) confirmed the primary sources marked "verified" below (title, authors, venue, identifier). The other sources are well-established papers cited from prior knowledge; their identifiers were not rechecked this session. No paywalled text was read. No private data, scans or card images were sent anywhere. Commercial grading systems are treated as conceptual inspiration only: no proprietary method was sought or reproduced.

## 1. What our own data already says (summary of phase B)

The strongest evidence is local, not from the literature:

- **Learned colour templates.** Setting a* = b* = 0 on real strips (no retraining) makes M0 measure **88 of 88 real back axes, up from 10**. The per-column "no border" probability falls from 0.61 to 0.00. The real back border is dark navy (L* 2.3) with a lighter interior. The synthetic back was mid blue (L* 19.5) with a darker band. In colour, M0 applies its "back" template and rejects the real back. In grayscale it sees a dark border with a lighter interior, which its dark-border family covers.
- **Untrained combinations.** Transplanting a dark sparkle border onto synthetic cards drops M0 from 448 to 119 of 480 axes. A light mosaic border does not hurt it. Smooth dark borders work. Real dark textured fronts (Mew ex, Mega Gardevoir ex, Fuecoco ex) fail the same way. Each synthetic family had one narrow palette and one texture, so the network learned conjunctions of family attributes, not "a straight boundary parallel to the cut".
- **Ruled out:** sensor noise, the clipped black background, blur and halftone-like texture on synthetic cards (no effect on M0), preprocessing drift (identical code path), and calibration (the abstentions are "no printed border", not uncertainty).

This is a textbook case of shortcut learning (section 2.2). The literature mostly tells us how to remove the shortcut and how to check that it is gone.

## 2. Findings

### 2.1 Synthetic-to-real transfer and domain randomization

- **Domain randomization.** Tobin et al., "Domain Randomization for Transferring Deep Neural Networks from Simulation to the Real World", IROS 2017, [arXiv:1703.06907](https://arxiv.org/abs/1703.06907) (verified). Randomizing textures, colours, lighting and camera parameters in a cheap renderer lets a network trained only on simulated RGB images transfer to real images with no real data. The real world becomes "one more variation". Tremblay et al., "Training Deep Networks with Synthetic Data: Bridging the Reality Gap by Domain Randomization", CVPR Workshops 2018, [arXiv:1804.06516](https://arxiv.org/abs/1804.06516), adds non-realistic distractors and shows randomization can beat photorealistic rendering.
  - *Applicability:* direct. Our generator randomized inside each family but kept families narrow and distinct, the opposite of the principle. The fix is to sample border colour, texture, inner polarity, band structure and art **independently**, so that only the geometry (a continuous straight boundary at a consistent depth, parallel to the cut) predicts the label.
  - *Complexity:* medium (a second generator; geometry and truth code reused unchanged).
- **Domain adaptation with unlabeled target data.** Ganin and Lempitsky, "Unsupervised Domain Adaptation by Backpropagation", ICML 2015, [arXiv:1409.7495](https://arxiv.org/abs/1409.7495); Wang et al., "Tent: Fully Test-time Adaptation by Entropy Minimization", ICLR 2021, [arXiv:2006.10726](https://arxiv.org/abs/2006.10726) (verified). Both adapt to the target domain with unlabeled target images.
  - *Applicability:* plausible later, but it would train on private scans, which this milestone forbids. Entropy minimization is also dangerous for an abstaining measurement model: it pushes the network to be confident, which is the opposite of safe abstention. **Deferred**, with a design in CARDEDGE_EXPERIMENT_2.md section 9.

### 2.2 Shape bias, texture bias and shortcuts

- Geirhos et al., "Shortcut Learning in Deep Neural Networks", Nature Machine Intelligence 2020, [arXiv:2004.07780](https://arxiv.org/abs/2004.07780) (verified). Networks solve tasks with whatever cue is easiest in the training distribution. Failures appear when the cue and the intended concept separate.
- Geirhos et al., "ImageNet-trained CNNs are biased towards texture; increasing shape bias improves accuracy and robustness", ICLR 2019, [arXiv:1811.12231](https://arxiv.org/abs/1811.12231) (verified). Training on stylized images (texture randomized) produced shape-based representations and better robustness to distortions. Hermann et al. (NeurIPS 2020, [arXiv:1911.09071](https://arxiv.org/abs/1911.09071)) showed the bias comes mostly from the data and augmentation, not the architecture.
  - *Applicability:* direct. Our "textures" were family identifiers, so texture was a valid shortcut. Randomizing texture across families, and using the same texture set for borders **and** for artwork (including full art, the "absent" class), removes it. This supports trying a better generator before a bigger network.
  - *Complexity:* low to medium.

### 2.3 Colour and photometric invariance

- AugMix (Hendrycks et al., ICLR 2020, [arXiv:1912.02781](https://arxiv.org/abs/1912.02781)) and standard colour jitter, grayscale and channel shuffle augmentation improve robustness to photometric shift. Removing chroma entirely is the strongest invariance: it cannot learn hue shortcuts, but it cannot see isoluminant edges either.
  - *Applicability:* direct, and our forensics show chroma was the dominant shortcut on backs. Test it as an input variable: CIELAB versus luminance only, both with a randomized generator. Measure the isoluminant cost (synthetic border and interior of equal lightness but different hue) as a stress set.
  - *Complexity:* low.

### 2.4 Neural edge and line detection, explicit gradients

- HED (Xie and Tu, ICCV 2015, [arXiv:1504.06375](https://arxiv.org/abs/1504.06375)) and PiDiNet (Su et al., "Pixel Difference Networks for Efficient Edge Detection", ICCV 2021, [arXiv:2108.07009](https://arxiv.org/abs/2108.07009), verified). PiDiNet builds classical gradient operators (Sobel, LBP-like differences) into convolutions and reaches strong edge detection from scratch with under 1 M parameters on small datasets.
- Deep Hough Transform for semantic lines (Zhao et al., TPAMI 2021, [arXiv:2003.04676](https://arxiv.org/abs/2003.04676)) aggregates evidence along whole lines, which is the "continuity across the edge" cue we need against energy banners.
  - *Applicability:* explicit gradient channels (Scharr derivatives of lightness along and across the edge) are a cheap test of whether a gradient inductive bias helps transfer. Our network has a narrow along-edge context (a kernel-5 context layer over 0.64 mm columns, about 3 mm), so it cannot see whether a candidate edge spans the whole edge. Wider along-edge context (dilated 1-D convolutions over the 140 columns) is the cheap version of line-level aggregation.
  - *Complexity:* gradients low; wider context low (an architecture change, so it is a separate variant).

### 2.5 Sub-pixel boundary localization and metrology

- Trujillo-Pino et al., "Accurate Subpixel Edge Location Based on Partial Area Effect", Image and Vision Computing 31 (2013) 72 to 90, doi:10.1016/j.imavis.2012.10.005 (verified). The partial-area model recovers edge position, orientation and contrast under blur and noise without assuming smooth images.
- ISO 12233 slanted-edge method: the edge spread function from a slightly rotated straight edge, averaged in sub-pixel bins, gives the system's blur (MTF) without a test chart.
  - *Applicability:* our synthetic edges are already drawn with an exact partial-area (box filter) model. We used the slanted-edge method on real card edges to measure the fi-7160's blur: the outer-edge 10 to 90% width is 2.3 px on real and on synthetic scans, so blur was already matched. Experiment 1 showed that network lines beat deterministic refinement on synthetic data. The precision question is open only on physical cards.
  - *Complexity:* done (measurement); no new method needed now.

### 2.6 Scanner and print simulation

- Document-image work trains restoration and OCR models on simulated print-and-scan degradation and reports good real transfer (for example the Augraphy library, [arXiv:2208.14558](https://arxiv.org/abs/2208.14558), and BMVC 2022 document scanning work). None of the search results covered halftone simulation directly.
- Immerkaer, "Fast Noise Variance Estimation", CVIU 64(2), 1996: the Laplacian-difference estimator used in our forensics.
  - *Applicability:* measured, not assumed: real fi-7160 scans are far cleaner than our synthetic ones (border noise 0.08 versus 0.68 L*), the background is clipped to exactly 0, dark inks are crushed (the navy back border reads L* 2.3), and real prints show halftone screen peaks. Generator v2 adds a black-point clip, lower noise, halftone screening, mild sharpening, anisotropic blur and white-balance casts. It keeps wider ranges than measured for robustness, because one scanner and 22 cards are a narrow sample.
  - *Complexity:* low to medium.

### 2.7 Confidence calibration and out-of-distribution detection

- Guo et al., "On Calibration of Modern Neural Networks", ICML 2017, [arXiv:1706.04599](https://arxiv.org/abs/1706.04599): temperature scaling calibrates in-distribution.
- Ovadia et al., "Can You Trust Your Model's Uncertainty? Evaluating Predictive Uncertainty Under Dataset Shift", NeurIPS 2019, [arXiv:1906.02530](https://arxiv.org/abs/1906.02530) (verified): calibration fitted in-distribution degrades under shift for every method; ensembles hold up best.
- Hendrycks and Gimpel, maximum softmax baseline for OOD detection ([arXiv:1610.02136](https://arxiv.org/abs/1610.02136)); Liu et al., energy-based OOD scores ([arXiv:2010.03759](https://arxiv.org/abs/2010.03759)). Angelopoulos and Bates, conformal prediction introduction ([arXiv:2107.07511](https://arxiv.org/abs/2107.07511)).
  - *Applicability:* our temperature comes from synthetic validation, so per Ovadia it cannot be trusted on real scans. That is why physical accuracy stays unverified until human references exist. Under shift, M0 failed by abstaining, which is the safe direction. An ensemble (two independent seeds) is cheap to evaluate as a disagreement signal, and the seed-repeat run gives us one for free. Conformal intervals need labelled real data: **deferred** until the annotation set exists.
  - *Complexity:* ensemble check low; conformal deferred.

### 2.8 Self-supervised consistency

- Mean Teacher (Tarvainen and Valpola, NeurIPS 2017, [arXiv:1703.01780](https://arxiv.org/abs/1703.01780)) and FixMatch (Sohn et al., NeurIPS 2020, [arXiv:2001.07685](https://arxiv.org/abs/2001.07685)) train on unlabeled data by making predictions consistent across augmentations.
  - *Applicability:* a future option for unlabeled real strips: the same card scanned twice, two augmentations, and the known geometric relation between the strips. Not in this milestone (no training on private images). Design in CARDEDGE_EXPERIMENT_2.md section 9.

### 2.9 Hard negatives, curriculum and boundary-aware losses

- Online hard example mining (Shrivastava et al., CVPR 2016, [arXiv:1604.03540](https://arxiv.org/abs/1604.03540)); boundary loss (Kervadec et al., MIDL 2019, [arXiv:1812.07032](https://arxiv.org/abs/1812.07032)).
  - *Applicability:* our loss is already boundary-specific (a depth distribution per column plus a line loss), so boundary losses add little. Energy banners are a hard-negative problem. Generator v2 makes banner-like decoys frequent and varied (partial spans, several parallel lines, frames ending before the corners, dark and light banners). Loss reweighting is kept for an optional variant only if banners still fail.

### 2.10 Document border detection and industrial print registration

- Document localization networks (for example recursive corner refinement, Javed and Shafait 2017) target corner accuracy of a few pixels at low resolution: far coarser than our 0.03 mm need. Industrial print inspection measures register with designed fiducial marks, which trading cards do not have.
  - *Applicability:* conceptual only. Both support our split of the task: learn which edge is the border, then measure it precisely along the whole edge.

### 2.11 Commercial grading systems (conceptual only)

- TAG's public pages describe "Photometric Stereoscopic Imaging" for surface defects ([taggrading.com/dig](https://taggrading.com/dig)). Nothing public explains how its centering is measured (search this session; design section 14 lists the pages read earlier). Third-party apps describe finding the card edges first and then computing ratios ([cardgrade.io](https://cardgrade.io/blog/how-ai-detects-card-issues)). A 2022 patent application ([US 2022/0374946](https://patents.justia.com/patent/20220374946)) describes computerized grading in general terms.
  - *Applicability:* none technically. We do not need their method. Our published-limit profiles (design section 15) already use only public wording.

## 3. What to test now (Experiment 2) and what to defer

| Idea | Evidence for it | Test now? | Complexity |
|---|---|---|---|
| Independent attribute randomization (colour, texture, polarity, bands, art shared with borders) | our forensics; Tobin; Tremblay; Geirhos | **yes: generator v2** | medium |
| Measured scanner model (black clip, low noise, halftone, sharpening) | our forensics | **yes: generator v2** | low |
| Realistic back design statistics (dark border, lighter interior, sharp edge) | our forensics (grayscale test) | **yes: generator v2** | low |
| Dark and textured borders, holo mosaics, sparkle | our transplant test | **yes: generator v2** | low |
| Luminance-only input | our grayscale test | **yes: M2** | low |
| Explicit gradient channels | PiDiNet | **yes: M3, M4** | low |
| Energy banner hard negatives | Experiment 1 failures | **yes: generator v2** | low |
| Wider along-edge context | Deep Hough (line-level evidence) | **yes, only if banners still fail (M5)** | low |
| Seed ensemble as a disagreement signal | Ovadia | yes, if the seed repeat runs | low |
| Self-supervised consistency on real strips | Mean Teacher, FixMatch | no: needs approval to train on private scans | medium |
| Test-time entropy adaptation | Tent | no: conflicts with safe abstention | medium |
| Conformal intervals | Angelopoulos and Bates | no: needs labelled real data | low once data exists |
| Bigger or different architecture | none of our evidence points to capacity | no, unless v2 fails with inputs that clearly match | high |
| Catalog images as training data | none yet | no: licensing and data shift (section 4) | high |

## 4. Catalog imagery for a future experiment (feasibility only)

- **Licensing.** Card artwork is copyrighted by its owners. Catalog images come from a retailer's or data aggregator's CDN under their terms of service. Using them to train a model is a legal question this project cannot answer (not a legal opinion). Personal, non-distributed research use is the least risky, but it is not automatically permitted. Nothing here downloads or uses them.
- **Technical value.** Catalog images are resized, colour-processed photos or scans with unknown cropping. They cannot supply border truth at 0.03 mm. They could supply realistic artwork and border textures near the inner edge, composited into procedural geometry with exact truth. That would address the texture gap without needing truth from the image.
- **Recommendation:** first see how far procedural randomization goes (this experiment). Reconsider composited catalog textures only if the physical annotation set shows a remaining texture gap, and only after Patrick decides the licensing question.

## 5. Assumptions and limitations

- The phase B conclusions rest on 22 development cards (44 scans per batch side pair) from one scanner. They are development data, used here for diagnosis and model selection, not independent evidence.
- centering-v2's lines located border regions for the statistics only. Where v2 had no line, an edge was left out of the border statistics. This biases the real statistics towards edges v2 can measure.
- Research claims about transfer come from other domains (robotics, natural images, documents). They motivate hypotheses; only our own measurements decide.
