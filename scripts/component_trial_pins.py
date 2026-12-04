"""Read small public model manifests only; never download model weights locally."""

import hashlib
import json
from urllib.request import urlopen

for name in ("qwen3.5:4b", "qwen3.5:9b", "qwen2.5-coder:7b"):
    family, tag = name.split(":")
    with urlopen(
        f"https://registry.ollama.ai/v2/library/{family}/manifests/{tag}", timeout=30
    ) as response:
        data = response.read(65537)
    if len(data) > 65536:
        raise ValueError("manifest_too_large")
    manifest = json.loads(data)
    print(
        json.dumps(
            {
                "model": name,
                "digest": hashlib.sha256(data).hexdigest(),
                "download_bytes": sum(layer["size"] for layer in manifest["layers"]),
                "manifest": manifest,
            }
        )
    )
