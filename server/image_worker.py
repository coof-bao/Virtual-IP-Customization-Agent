"""Image generation worker — I2I/T2I + manifest."""
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config as C, image_gen, manifest, upload_service


def generate_board(
    sid: str,
    prompt: str,
    out_path: Path,
    *,
    case: str,
    ref_from_uploads: bool = False,
    revise_count: int = 0,
) -> Dict[str, Any]:
    refs: Optional[List[Path]] = None
    if ref_from_uploads:
        refs = upload_service.ref_paths(sid)

    t0 = time.time()
    result = image_gen.generate(prompt, out_path, ref_paths=refs, size=C.IMAGE_SIZE)
    elapsed = round(time.time() - t0, 1)

    entry = {
        "task_id": f"{sid}_{int(time.time())}",
        "prompt_preview": prompt[:240],
        "output_path": str(out_path),
        "output_name": out_path.name,
        "bytes": result.get("bytes"),
        "live": result.get("live", True),
        "model": C.IMAGE_INTERNAL_MODEL,
        "mode": "I2I" if refs else "T2I",
        "elapsed_sec": elapsed,
        "revise_count": revise_count,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    manifest.append_generation(sid, entry)
    return {**result, **entry}
