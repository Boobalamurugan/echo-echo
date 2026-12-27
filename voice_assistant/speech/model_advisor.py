"""VRAM-aware Whisper model advisor.

Detects GPU capabilities and recommends models that will fit safely,
warning about OOM risks for larger models.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class RiskLevel(Enum):
    """How risky a model is for the detected GPU."""

    SAFE = "SAFE :)"
    TIGHT = "TIGHT :|"
    OOM_RISK = "OOM RISK :("
    CPU_ONLY = "CPU ONLY :O"


@dataclass(frozen=True)
class ModelInfo:
    """Static information about a Whisper model variant.

    Attributes:
        name: Whisper model name passed to ``whisper.load_model()``.
        parameters: Human-readable parameter count (e.g. "39 M").
        vram_fp32_gb: Estimated VRAM usage at fp32 in gigabytes.
        vram_fp16_gb: Estimated VRAM usage at fp16 in gigabytes.
        relative_speed: Qualitative speed label.
    """

    name: str
    parameters: str
    vram_fp32_gb: float
    vram_fp16_gb: float
    relative_speed: str


@dataclass(frozen=True)
class GPUInfo:
    """Detected GPU hardware information.

    Attributes:
        name: GPU product name (e.g. "NVIDIA GeForce RTX 3060").
        total_vram_gb: Total VRAM in gigabytes.
        free_vram_gb: Currently free VRAM in gigabytes.
        cuda_capability: CUDA compute capability string (e.g. "8.6").
    """

    name: str
    total_vram_gb: float
    free_vram_gb: float
    cuda_capability: str


@dataclass(frozen=True)
class ModelSuggestion:
    """A model paired with its risk assessment for the current GPU.

    Attributes:
        model: The Whisper model variant.
        risk: Risk level for the current hardware.
        estimated_vram_gb: Estimated VRAM the model will consume.
        headroom_gb: How much free VRAM remains after loading.
    """

    model: ModelInfo
    risk: RiskLevel
    estimated_vram_gb: float
    headroom_gb: float


# ── Whisper model catalogue ───────────────────────────────────

WHISPER_MODELS: list[ModelInfo] = [
    ModelInfo("tiny",     "39 M",    1.0,  0.5,  "fastest"),
    ModelInfo("base",     "74 M",    1.5,  0.8,  "fast"),
    ModelInfo("small",    "244 M",   2.5,  1.5,  "moderate"),
    ModelInfo("medium",   "769 M",   5.0,  3.0,  "moderate"),
    ModelInfo("large-v3", "1550 M", 10.0,  5.0,  "slow"),
    ModelInfo("turbo",    "809 M",   6.0,  3.0,  "fast"),
]


def select_installed_model(installed, hardware, device='auto', gpu=False) -> str:
    """Choose the highest-quality locally installed model with memory headroom.

    OpenAI Whisper on CUDA uses FP32 for GTX 16xx compatibility.
    Auto is capped at small to keep dictation latency practical.
    """
    models = {model.name: model for model in WHISPER_MODELS if model.name in installed}
    if not models:
        raise RuntimeError('No model installed for this engine. Download one in Models; no automatic download was attempted.')
    if gpu and device != 'cpu':
        budget = hardware.vram_free_gb * .8 if hardware.vram_free_gb is not None else 1.5
        # Auto keeps GPU defaults modest; larger checkpoints remain available by explicit selection.
        fits = [model for model in models.values() if model.vram_fp32_gb <= min(2.5, budget)]
    else:
        budget = hardware.ram_available_gb / 3 if hardware.ram_available_gb is not None else 2.5
        fits = [model for model in models.values() if model.vram_fp32_gb <= min(2.5, budget)]
    if not fits:
        raise RuntimeError('No installed model fits available memory. Choose another model in Models.')
    return max(fits, key=lambda model: model.vram_fp32_gb).name


class ModelAdvisor:
    """Analyses GPU resources and suggests suitable Whisper models."""

    # ── GPU detection ─────────────────────────────────────────

    @staticmethod
    def get_gpu_info() -> Optional[GPUInfo]:
        """Detect the primary CUDA GPU.

        Returns:
            A :class:`GPUInfo` instance, or ``None`` if no GPU is available.
        """
        try:
            from voice_assistant.core.gpu_runtime import detect_nvidia
            gpu = detect_nvidia()
            if gpu is None:
                return None
            return GPUInfo(gpu.name, gpu.total_gb, gpu.free_gb, str(gpu.capability))
        except Exception as exc:
            logger.warning("GPU detection failed: %s", exc)
            return None

    # ── Model suggestions ─────────────────────────────────────

    @classmethod
    def suggest_models(cls, dtype: str = "fp32") -> list[ModelSuggestion]:
        """Return all Whisper models annotated with risk level.

        Args:
            dtype: ``"fp32"`` or ``"fp16"``.

        Returns:
            A list of :class:`ModelSuggestion`, ordered small → large.
        """
        gpu = cls.get_gpu_info()
        use_fp16 = dtype.lower() == "fp16"
        suggestions: list[ModelSuggestion] = []

        for model in WHISPER_MODELS:
            vram = model.vram_fp16_gb if use_fp16 else model.vram_fp32_gb

            if gpu is None:
                suggestions.append(
                    ModelSuggestion(model, RiskLevel.CPU_ONLY, vram, 0.0)
                )
                continue

            headroom = gpu.free_vram_gb - vram
            usage_ratio = vram / gpu.free_vram_gb if gpu.free_vram_gb > 0 else 999

            if usage_ratio < 0.70:
                risk = RiskLevel.SAFE
            elif usage_ratio < 0.90:
                risk = RiskLevel.TIGHT
            else:
                risk = RiskLevel.OOM_RISK

            suggestions.append(
                ModelSuggestion(model, risk, vram, round(headroom, 2))
            )

        return suggestions

    # ── Human-readable report ─────────────────────────────────

    @classmethod
    def format_report(cls, dtype: str = "fp32") -> str:
        """Generate a human-readable VRAM and model suggestion report.

        Args:
            dtype: ``"fp32"`` or ``"fp16"``.

        Returns:
            Multi-line string suitable for logging or display.
        """
        gpu = cls.get_gpu_info()
        lines: list[str] = ["", "═" * 60, "  GPU & Model Report", "═" * 60]

        if gpu is None:
            lines.append("  No CUDA GPU detected — running on CPU.")
            lines.append("  All models will use system RAM instead.")
        else:
            lines.extend([
                f"  GPU            : {gpu.name}",
                f"  CUDA Capability: {gpu.cuda_capability}",
                f"  Total VRAM     : {gpu.total_vram_gb:.2f} GB",
                f"  Free  VRAM     : {gpu.free_vram_gb:.2f} GB",
            ])

        lines.append("")
        lines.append(f"  dtype: {dtype}")
        lines.append("")
        lines.append(
            f"  {'Model':<10} {'Params':<8} {'VRAM':<8} {'Risk':<16} {'Headroom':<10} {'Speed'}"
        )
        lines.append("  " + "─" * 56)

        for s in cls.suggest_models(dtype):
            lines.append(
                f"  {s.model.name:<10} {s.model.parameters:<8} "
                f"{s.estimated_vram_gb:<8.1f} {s.risk.value:<16} "
                f"{s.headroom_gb:>+7.1f} GB  {s.model.relative_speed}"
            )

        lines.append("═" * 60)
        lines.append("")
        return "\n".join(lines)
