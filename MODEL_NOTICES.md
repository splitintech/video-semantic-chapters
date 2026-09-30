# Third-party model and runtime notices

The project does not redistribute weights by default. Pin and verify the exact model revision and review its license before building a distributable image.

| Candidate | Upstream | Terms to preserve |
|---|---|---|
| SigLIP2 Base | google/siglip2-base-patch16-224 on Hugging Face | Apache-2.0 model card |
| Grounding DINO Tiny | IDEA-Research/grounding-dino-tiny | Apache-2.0 model card |
| DINOv2 Small | facebook/dinov2-small | Apache-2.0 model card |
| Places365 ResNet18 | github.com/CSAILVision/places365 | Code MIT; supplied model terms and attribution must be retained; training images have separate rights |

Places365 adapter uses a local verified directory (`repository: local:/opt/models/places365`) containing the original resnet18_places365.pth.tar and a complete reviewed residential-map.json (keys 0–364, unmapped classes explicitly unknown). Include both hashes and the upstream source commit. Do not download or unpickle arbitrary checkpoints. torch.load uses weights_only=True.

FFmpeg licensing depends on build configuration; include the selected build's notices/source obligations in release materials. Third-party code and weights are not relicensed by this package's Apache license. No rights to use uploaded footage for training are assumed.
