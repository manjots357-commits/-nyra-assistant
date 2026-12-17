# Cyber 3D particle avatar

The HUD (`/` → `app/dashboard/static/cyber.html`) renders Cyber as a **3D particle point-cloud
talking face** (`app/dashboard/static/cyber-avatar3d.js`, Three.js `THREE.Points` with a custom
additive glow shader). About 20k glowing dots (cyan / violet / gold / soft white) start scattered
at the outer screen edges and swirl inward, wave by wave, into a face, hair, neck and shoulders
(~2 s). The HUD panels then glide in one by one: left cards from the left, right cards from the
right, top pills from above, and the speech bubble and command bar from below (`intro-wait` /
`intro-run` body classes, with a 3.6 s fallback if the face is slow to load). The cloud sits on a
full-viewport canvas behind the HUD and is centred on `#reactorOrb`. Behind it are layered
indigo / violet / cyan nebula glows, a perspective cyber-grid floor with a horizon glow line
(CSS on `body.particles-3d`), and about 5k drifting multi-colour stardust points with depth parallax.

Fallback chain, so the stage is never blank:

1. a point cloud sampled from `app/dashboard/static/cyber_3d.glb` (if present)
2. a depth-mapped point cloud built from `cyber_avatar.png`
3. the static `cyber_avatar.png` (no WebGL / three.js unreachable)

**The solid GLB mesh is never rendered.** It is only read once to sample surface points, then its
geometries, materials and textures are disposed.

## How the GLB is sampled

Area-weighted random points on the skinned surface (bone transforms applied), restricted to the
head-and-shoulders region; the front of the face gets ~3× density. Mesh names decide the role:

| Mesh name contains           | Becomes                          |
|------------------------------|----------------------------------|
| `human` / `body` / `head`    | skin (face contours, gold lips)  |
| `eye` / `high-poly`          | eyes (bright cyan irises)        |
| `eyebrow` / `eyelash`        | brows / lashes (violet)          |
| `hair` / `ponytail` / `bun`  | hair (violet-cyan, two-sided)    |
| `suit` / `shirt` / `outfit`  | shoulders (points only)          |
| `teeth` / `tongue` / `shoe`  | skipped                          |

Texture alpha < 0.4 is skipped (transparent hair-card areas). Morph targets are baked into
per-point offsets (names matched case-insensitively; any subset works):

| Purpose    | Morphs                                                        |
|------------|---------------------------------------------------------------|
| Jaw / lips | `jawOpen`; lips found via `mouthRollUpper` + `mouthRollLower` |
| Blink      | `eyeBlinkLeft` + `eyeBlinkRight`                              |
| Expression | `mouthSmileLeft/Right`, `browInnerUp`                         |

Without morphs, the same motion falls back to geometric regions (PNG cloud uses ellipses).

Clean-up and detail passes (GLB cloud only):

- **Hidden-point filter:** the shader has no depth test, so forward-facing surfaces inside the
  face (mouth cavity, eye sockets, nostrils) used to glow through as stray clumps. Points more
  than ~1.3 cm behind the front surface of a front-view depth map are dropped (skipped if it would
  remove >15%, i.e. an unexpected pose).
- **Lips / eyelids** get extra sampling density so lip-sync and blinks read crisply.
- **Flowing hair locks:** ~150 procedural locks (6k points) start at a centre part, arc over the
  measured skull to the temples, hug the cheeks, then fall past the jaw and flare over the
  shoulders. Roots stay fixed; tips sway with idle breathing, swing faster and glint while Cyber
  speaks (`aHair` attribute). The scalp above the hairline is tinted as a soft hair cap.

**Licence:** only use a model you are allowed to use (CC0 / CC-BY with attribution, or your
own). Do not commit models with unclear licensing (`cyber_3d.glb` is git-ignored).

### Current local model

`cyber_3d.glb` here is `mpfb.glb` (36.8 MB) from
[met4citizen/TalkingHead](https://github.com/met4citizen/TalkingHead) `avatars/`, a female
avatar made with Blender + MPFB, released under **CC0**. It takes a few seconds to download and
parse; the starfield shows meanwhile.

## How it behaves

- STANDBY: breathing, head sway, mouse parallax, shimmer, blink every 3–5 s (eye points
  compress and dim for ~150 ms)
- LISTENING: leans closer, cyan/gold ripple wave across the face
- THINKING: an orbital violet wave flows over hair and forehead
- SPEAKING: jaw and lower-lip points follow the real TTS loudness envelope streamed from
  `/api/avatar/speech` (syllable-shaped), with head micro-nods and a voice-energy pulse from the
  mouth; shuts as soon as the level drops to 0

`CyberAvatar.info` (what the cloud was built from, incl. `strands` and `occluded` counts) and `CyberAvatar.live` (current jaw / blink /
voice / listen / think values) are read-only debugging hooks. `CyberAvatar.replay()` restarts the
assembly; the HUD's replay button (↻, next to Settings) replays the whole intro.

## three.js source

Pinned `three@0.160.0`, vendored in `app/dashboard/static/vendor/three/` (MIT, see its
`LICENSE`): `build/three.module.js`, `examples/jsm/loaders/GLTFLoader.js` and
`examples/jsm/utils/BufferGeometryUtils.js`, copied unchanged from the npm package, so the HUD
works offline. If those files are missing it falls back to `cdn.jsdelivr.net` (allowed in the page CSP).
`GET /api/avatar/3d-assets` reports which files exist.
