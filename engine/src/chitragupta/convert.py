"""Convert a Hugging Face transformers Whisper checkpoint (e.g. Hinglish Apex) into an mlx_whisper model folder.
Pure MLX: no PyTorch needed."""
import json
import re
from pathlib import Path

import mlx.core as mx
from huggingface_hub import snapshot_download

# Ordered (pattern, replacement) pairs mapping transformers names to mlx_whisper names.
RENAMES = [
    (r"^model\.", ""),
    (r"^encoder\.layer_norm\.", "encoder.ln_post."),
    (r"^decoder\.layer_norm\.", "decoder.ln."),
    (r"^decoder\.embed_tokens\.", "decoder.token_embedding."),
    (r"^decoder\.embed_positions\.weight$", "decoder.positional_embedding"),
    (r"\.layers\.", ".blocks."),
    (r"\.self_attn_layer_norm\.", ".attn_ln."),
    (r"\.encoder_attn_layer_norm\.", ".cross_attn_ln."),
    (r"\.final_layer_norm\.", ".mlp_ln."),
    (r"\.self_attn\.", ".attn."),
    (r"\.encoder_attn\.", ".cross_attn."),
    (r"\.q_proj\.", ".query."),
    (r"\.k_proj\.", ".key."),
    (r"\.v_proj\.", ".value."),
    (r"\.out_proj\.", ".out."),
    (r"\.fc1\.", ".mlp1."),
    (r"\.fc2\.", ".mlp2."),
]
# The encoder's positional embedding is recomputed as sinusoids, and proj_out is tied to token_embedding.
SKIP = ("model.encoder.embed_positions.weight", "proj_out.weight")


def rename(name: str) -> str:
    for pattern, replacement in RENAMES:
        name = re.sub(pattern, replacement, name)
    return name


def convert_whisper(repo: str, out_dir: Path) -> None:
    src = Path(snapshot_download(repo, allow_patterns=["*.json", "*.safetensors"]))
    hf = json.loads((src / "config.json").read_text())

    weights: dict[str, mx.array] = {}
    for shard in sorted(src.glob("*.safetensors")):
        for name, tensor in mx.load(str(shard)).items():
            if name in SKIP:
                continue
            if name.endswith(("conv1.weight", "conv2.weight")):
                tensor = mx.swapaxes(tensor, 1, 2)  # (out, in, k) -> (out, k, in)
            weights[rename(name)] = tensor.astype(mx.float16)

    config = {
        "n_mels": hf["num_mel_bins"],
        "n_audio_ctx": hf["max_source_positions"],
        "n_audio_state": hf["d_model"],
        "n_audio_head": hf["encoder_attention_heads"],
        "n_audio_layer": hf["encoder_layers"],
        "n_vocab": hf["vocab_size"],
        "n_text_ctx": hf["max_target_positions"],
        "n_text_state": hf["d_model"],
        "n_text_head": hf["decoder_attention_heads"],
        "n_text_layer": hf["decoder_layers"],
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.json").write_text(json.dumps(config, indent=1))
    mx.save_safetensors(str(out / "weights.safetensors"), weights)
