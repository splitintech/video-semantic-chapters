"""Lazy local inference adapters. Model artifacts are pinned and checksum verified."""
from __future__ import annotations
from pathlib import Path
from .contracts import Area, LABELS, ModelSpec, Recipe
from .media import checksum, AnalysisError


def snapshot(spec: ModelSpec) -> Path:
    from huggingface_hub import snapshot_download
    root = (Path(spec.repository.removeprefix('local:')).resolve() if spec.repository.startswith('local:') else
            Path(snapshot_download(spec.repository, revision=spec.revision, allow_patterns=list(spec.files))))
    # A shared HF cache may already contain files outside this manifest. Never
    # allow a loader to silently choose an unverified alternate weight/config.
    runtime_suffixes={".json", ".safetensors", ".bin", ".model", ".txt", ".tar"}
    unexpected={str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p.suffix in runtime_suffixes}-set(spec.files)
    if unexpected: raise AnalysisError("unmanifested_model_files")
    for name, digest in spec.files.items():
        path = root / name
        if not path.is_file() or checksum(path) != digest:
            raise AnalysisError("model_checksum_mismatch")
    return root


class SiglipClassifier:
    def __init__(self, spec: ModelSpec, device: str = "cpu"):
        from transformers import AutoModel, AutoProcessor
        root = snapshot(spec)
        self.device = device
        self.model = AutoModel.from_pretrained(root, local_files_only=True, trust_remote_code=False).to(device).eval()
        self.processor = AutoProcessor.from_pretrained(root, local_files_only=True, trust_remote_code=False, use_fast=True)
        self.areas = list(Area)
        self.prompts = [f"This is a photo of a residential {LABELS[a].lower()}." if a != Area.UNKNOWN
                        else "This is a blurry or obstructed view with no recognizable room." for a in self.areas]

    def predict(self, image):
        import torch
        inputs = self.processor(text=self.prompts, images=image, padding="max_length", max_length=64,
                                truncation=True, return_tensors="pt").to(self.device)
        with torch.inference_mode():
            output = self.model(**inputs)
        scores = output.logits_per_image[0].sigmoid().cpu().tolist()
        embedding = output.image_embeds[0].float().cpu().tolist()
        return dict(zip(self.areas, scores)), embedding


class PlacesClassifier:
    def __init__(self, spec: ModelSpec, device: str = "cpu"):
        import torch
        import torchvision
        import json
        root = snapshot(spec)
        self.device = device
        self.model = torchvision.models.resnet18(num_classes=365)
        weights = torch.load(root / "resnet18_places365.pth.tar", map_location="cpu", weights_only=True)
        self.model.load_state_dict({k.removeprefix("module."): v for k, v in weights["state_dict"].items()})
        self.model.to(device).eval()
        # Explicit versioned class map must be part of the checksum manifest.
        self.mapping = json.loads((root / "residential-map.json").read_text())
        if set(self.mapping) != {str(i) for i in range(365)}:
            raise AnalysisError('places_class_mapping_incomplete')
        for area in self.mapping.values(): Area(area)
        self.transform = torchvision.transforms.Compose([
            torchvision.transforms.Resize((224, 224)), torchvision.transforms.ToTensor(),
            torchvision.transforms.Normalize([.485, .456, .406], [.229, .224, .225])])

    def predict(self, image):
        import torch
        with torch.inference_mode():
            probabilities = self.model(self.transform(image).unsqueeze(0).to(self.device))[0].softmax(-1).cpu().tolist()
        scores = {a: 0.0 for a in Area}
        for index, probability in enumerate(probabilities):
            scores[Area(self.mapping.get(str(index), "unknown"))] += probability
        return scores, []


OBJECT_AREAS = {"stove": Area.KITCHEN, "oven": Area.KITCHEN, "refrigerator": Area.KITCHEN,
                "toilet": Area.BATHROOM, "bathtub": Area.BATHROOM, "shower": Area.BATHROOM,
                "bed": Area.BEDROOM, "sofa": Area.LIVING, "washing machine": Area.LAUNDRY,
                "desk": Area.OFFICE, "dining table": Area.DINING}


class EvidenceAdapter:
    def __init__(self, recipe: Recipe, device: str = "cpu"):
        import torch
        from transformers import AutoModel, AutoModelForZeroShotObjectDetection, AutoProcessor
        self.recipe, self.device, self.torch = recipe, device, torch
        classifiers = [s for s in recipe.models if s.kind in {"siglip2", "places365"}]
        if len(classifiers) != 1:
            raise AnalysisError("one_classifier_required")
        spec = classifiers[0]
        self.classifier = (SiglipClassifier if spec.kind == "siglip2" else PlacesClassifier)(spec, device)
        self.detector = self.embedding = None
        for spec in recipe.models:
            if spec.kind not in {"grounding_dino", "dinov2"}:
                continue
            root = snapshot(spec)
            processor = AutoProcessor.from_pretrained(root, local_files_only=True, trust_remote_code=False, use_fast=True)
            model_class = AutoModelForZeroShotObjectDetection if spec.kind == "grounding_dino" else AutoModel
            model = model_class.from_pretrained(root, local_files_only=True, trust_remote_code=False).to(device).eval()
            if spec.kind == "grounding_dino": self.detector = (processor, model)
            else: self.embedding = (processor, model)

    def predict(self, image):
        scores, embedding = self.classifier.predict(image)
        if self.detector:
            processor, model = self.detector
            inputs = processor(images=image, text=". ".join(OBJECT_AREAS)+".", return_tensors="pt").to(self.device)
            with self.torch.inference_mode(): output = model(**inputs)
            detected = processor.post_process_grounded_object_detection(output, inputs.input_ids,
                threshold=0.35, text_threshold=0.3, target_sizes=[(image.height, image.width)])[0]
            evidence = {}
            for label, confidence in zip(detected.get("text_labels", []), detected["scores"].tolist()):
                area = OBJECT_AREAS.get(label.strip().lower())
                if area: evidence[area] = max(evidence.get(area, 0), confidence)
            for area, value in evidence.items():
                scores[area] = min(1.0, scores.get(area, 0) + self.recipe.object_weight * value)
        if self.embedding:
            processor, model = self.embedding
            inputs = processor(images=image, return_tensors="pt").to(self.device)
            with self.torch.inference_mode(): output = model(**inputs)
            embedding = output.last_hidden_state[0, 0].float().cpu().tolist()
        return scores, embedding
