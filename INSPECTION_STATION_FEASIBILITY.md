# Inspection station feasibility (research only, no purchases)

Status: feasibility notes for an optional future station with several light directions and a camera. Nothing is bought or built. The fi-7160 stays the production scanner. Everything here is unverified until a prototype is measured.

## 1. Why

A flatbed or sheet-fed scan lights the card from one fixed direction. It cannot show dents, soft creases, surface scratches on gloss or holo, or gloss differences (CONDITION_ASSESSMENT.md, CARDCONDITION_DESIGN.md section 10: "not observable with this equipment"). A station that lights the card from several directions could turn those from "not observable" into measured.

## 2. Techniques

| Technique | What it gives | Limits on trading cards |
|---|---|---|
| Photometric stereo (4 to 8 lights at known directions, fixed camera, one image per light) | surface normals, so dents, creases and embossing appear as shape; albedo separated from shape | assumes matte (Lambertian) surfaces. Gloss, holo and foil break that assumption, so errors concentrate on exactly the cards that matter. Needs calibrated light directions and intensities |
| Raking (low-angle) directional light | scratches, creases and dents as highlights and shadows; simple | qualitative, direction-dependent: a scratch parallel to the light can vanish. Needs 4 or more azimuths |
| Reflectance transformation imaging (12 to 48 light positions, per-pixel reflectance model) | handles shiny surfaces better than classic photometric stereo, lets a person relight interactively | more captures, larger data, still not true geometry on mirror-like foil |
| Polarization (polarized lights, polarizer on the lens) | cross-polarized: specular reflection removed, giving true colour and print for centering and whitening. Parallel-polarized: specular only, where scratches on gloss show clearly | polarizer film costs light (longer exposure). Holo and foil can partly depolarize, so removal is incomplete |
| Specular-aware photometric stereo (many lights, robust fitting that drops saturated or specular samples) | usable normals on moderately glossy cards | needs 8 to 16 lights. Mirror foil still fails; report it as not assessable |

**Reflective foil is the main limit.** On mirror-like foil, no small set of lights gives reliable shape. The honest output is "not assessable" for foil regions, found by specular saturation across lights, with the parallel-polarized image shown to a person.

## 3. Resolution and optics

- Matching 600 DPI (42 µm per px) over a 95 x 70 mm field needs about 2,300 x 1,700 px. A 12 to 24 MP sensor gives 15 to 25 µm per px with margin.
- Lens: a macro or low-distortion lens at a fixed distance. Distortion and scale are calibrated with a printed dot grid at every session. A telecentric lens would remove perspective but is expensive and large.
- Flatness: cards warp. A glass cover adds reflections, so a gentle vacuum or an edge clamp is preferable. Warp itself is measurable by photometric stereo.
- Flat-field: one capture of a uniform grey card per light, to correct falloff.

## 4. Enclosure and electronics (concept)

- A 3D-printable box or dome with a black interior. 8 to 16 LED segments at two elevations (about 15 and 45 degrees) and 4 to 8 azimuths, each with a diffuser and polarizer film. A fixed camera mount overhead.
- LED switching and camera trigger from a small microcontroller, controlled by one of the existing Raspberry Pis (Ansible-managed) or directly by sol over USB. Capture of 8 to 16 frames per side in a few seconds.
- Processing local on sol with numpy and OpenCV. Photometric stereo is a per-pixel least-squares solve, cheap at this size.
- Candidate cameras to evaluate later (no purchase): a Raspberry Pi HQ or Global Shutter camera with a C-mount macro lens, or a used mirrorless body controlled through gphoto2.

## 5. What a prototype would have to show

1. Repeatability of the normal maps and of dent and crease detection on the same card placed 10 times.
2. Detection of known soft creases and dents that the fi-7160 misses, on expendable cards.
3. The share of holo and foil area that ends up "not assessable".
4. Centering and edge measurements agreeing with the fi-7160 within their uncertainty, so both stations can share references.

## 6. Constraints and cautions

- No hardware purchase or implementation without Patrick's approval. Nothing here changes the scanner setup or ScannerLink.
- **Patent caution (not legal advice):** US10459931B2 (Tag P LLC, estimated expiry 2036) describes a light-tight housing, a camera and switched LED lighting for grading. Its independent claims are broad system claims. This project is personal use. Any commercial use of a station like this, or of the grading features, needs a review by patent counsel first.
- The same rule as everywhere: measurements and suggestions only, never a predicted or official grade.
