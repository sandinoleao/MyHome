"""Partes comuns dos aparelhos de nuvem (LG ThinQ e SmartThings).

Cada aparelho tem uma lista de propriedades ("specs") no mesmo formato:
{id, name, type (enum, boolean, range, number, duration, string), readable, writable, unit, options, labels,
 min, max, step}. O hub usa estas funções para validar comandos e mostrar os valores.
"""
from __future__ import annotations

import re


def humanize(key: str) -> str:
    """camelCase/SNAKE_CASE -> "Texto legível"."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(key)).replace("_", " ").strip().lower()
    return text[:1].upper() + text[1:]


def is_numeric(spec: dict, value) -> bool:
    return spec["type"] in ("range", "number", "duration") and not spec.get("clock") \
        and isinstance(value, (int, float)) and not isinstance(value, bool)


def check_value(spec: dict, value):
    """Valida e converte um valor para mandar ao aparelho. Devolve o valor ou levanta ValueError."""
    if not spec.get("writable"):
        raise ValueError("propriedade só de leitura")
    t = spec["type"]
    if t == "boolean":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "on", "sim"):
            return True
        if str(value).lower() in ("false", "0", "off", "nao", "não"):
            return False
        raise ValueError("valor deve ser verdadeiro ou falso")
    if t == "enum":
        opts = spec.get("options") or []
        if value in opts:
            return value
        for o in opts:
            if str(o) == str(value):
                return o
        raise ValueError("valor fora das opções")
    if t in ("range", "number"):
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError("valor numérico inválido") from None
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("valor numérico inválido")
        if t == "range":
            lo, hi, step = spec.get("min"), spec.get("max"), spec.get("step") or 1
            if lo is not None and v < lo or hi is not None and v > hi:
                raise ValueError(f"valor fora da faixa ({lo} a {hi})")
            if lo is not None and abs(((v - lo) / step) - round((v - lo) / step)) > 1e-6:
                raise ValueError(f"valor deve andar de {step} em {step}")
        return int(v) if v == int(v) else v
    if t == "string":
        text = str(value).strip()
        if not text or len(text) > 200:
            raise ValueError("texto vazio ou longo demais")
        return text
    raise ValueError("tipo de propriedade não suportado")


def format_value(spec: dict, value, label=humanize) -> str:
    """Texto para a tela: "35 min", "23°C", "Refrigerar". label() traduz valores sem rótulo no spec."""
    if value is None:
        return "—"
    if spec["type"] == "duration" and isinstance(value, (int, float)):
        h, m = divmod(int(value), 60)
        if spec.get("clock"):
            return f"{h % 24:02d}:{m:02d}"
        return f"{h} h {m:02d} min" if h else f"{m} min"
    labels = spec.get("labels") or {}
    if str(value) in labels and not isinstance(value, bool):
        return labels[str(value)]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        text = f"{value:g}".replace(".", ",")
        unit = spec.get("unit") or ""
        return f"{text}{unit}" if unit in ("°C", "°F", "%") else f"{text} {unit}".strip()
    if isinstance(value, bool):
        return labels.get(str(value).lower()) or ("Sim" if value else "Não")
    return label(value)


def sensor_icon(spec: dict) -> str:
    if spec.get("icon"):
        return spec["icon"]
    if spec["type"] == "duration":
        return "timer"
    if spec.get("unit") in ("°C", "°F"):
        return "thermometer"
    if "umid" in spec["name"].lower():
        return "water"
    return "gauge"
