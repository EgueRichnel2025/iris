# Accessory models

## baseball-cap-black.glb

- **Source:** [Mint — Black Baseball Cap](https://mint.gg/fr/modeles-3d-gratuits/casquette-de-baseball-noire)
- **Download:** single binary glTF 2.0 (.glb)
- **License:** CC0 1.0 Universal (public domain dedication, commercial use and modification permitted without attribution)
- **File size:** 1,178,996 bytes
- **SHA-256:** 963bb7b65c0c3beed792b1b0084e90316a788f01ae11a09b87082d50d6594f23
- **Geometry:** 12,696 position vertices; 19,438 triangles; one node; one mesh; one material
- **Textures:** three JPEG images embedded in the GLB
- **Rigging / animation:** none (static mesh; no skins or animation clips)

### Coordinate inspection

The source asset reports its bounding box in glTF coordinates with Y up:

- X: -0.6090 to +0.6092
- Y: -0.5295 to +0.5332
- Z: -0.9526 to +0.9503

The mesh geometry and section distribution indicate that the curved visor extends along local **+Z**. This is the model's front direction; local **Y** is vertical and **X** spans the cap width.

The published bounds are the extent of the delivered model, not a measured real-world headwear size. Do not use them as physical dimensions directly. The cap must be uniformly scaled and positioned against a tracked head before release.

The GLB loads successfully through IRIS's Qt Quick 3D RuntimeLoader. The local +Z side is the visor/front; a side-by-side Qt render confirmed that rotating the asset 180 degrees exposes the rear adjustment opening instead. The current binding therefore applies the head rotation with no extra yaw correction.
